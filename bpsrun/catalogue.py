"""MAAP STAC catalogue: search, product ids, and which RAW_0M and AUX files belong to a RAW_0S.
Copied from BPS-L0-to-L2B (catalogue.py, l0plan.py); the matching follows ESA's JOBuilder."""
import logging
import os
import re
import time as _time
from datetime import datetime, time, timedelta, timezone

import requests

DEFAULT_URL = "https://catalog.maap.eo.esa.int/catalogue"
log = logging.getLogger(__name__)
BACKOFF = 1  # seconds; attempt n waits BACKOFF * 2**n; tests set 0
RETRIES = 5
ID = re.compile(r"^BIO_(S[123])_([A-Z0-9_]{7})_(\d{8}T\d{6})_(\d{8}T\d{6})_([TI])_G(\d\d)_M(\d\d)_C(\d\d|DR)"
                r"_T(\d{3})_F(\d{3}|___)_(\d\d)_([0-9A-Z]{6})$")
AUX_TAIL = re.compile(r"_(\d{8}T\d{6})_(\d{8}T\d{6})_(\d\d)_([0-9A-Z]{6})$")
AUX_COLLECTIONS = ["BiomassAux", "BiomassAuxIOC", "BiomassAuxRest"]
RAW0M_MARGIN_S = 20
AUX_MARGIN_S = 10
MIDNIGHT, LAST_SECOND = time(0, 0, 0), time(23, 59, 59)


class CatalogueError(Exception):
    pass


def _stamp(s):
    return datetime.strptime(s, "%Y%m%dT%H%M%S").replace(tzinfo=timezone.utc)


def parse_id(pid: str) -> dict:
    """The parts of a level product's id. Orbit drift products ("CDR") count as cycle 0."""
    m = ID.match(pid)
    if not m:
        raise ValueError(f"unrecognised product id: {pid}")
    sw, pt, a, b, ph, gc, mc, cy, tr, fr, bl, gen = m.groups()
    return {"id": pid, "swath": sw, "ptype": pt, "start": _stamp(a), "stop": _stamp(b), "phase": ph,
            "gc": int(gc), "mc": int(mc), "cycle": 0 if cy == "DR" else int(cy), "track": int(tr),
            "frame": None if fr == "___" else int(fr), "baseline": bl, "gen": int(gen, 36)}


def _get(url, params=None):
    last = "no attempt"
    for n in range(RETRIES + 1):
        if n:
            _time.sleep(BACKOFF * 2 ** (n - 1))
        try:
            r = requests.get(url, params=params, timeout=20)
        except requests.RequestException as e:
            last = type(e).__name__
            continue
        if r.status_code == 429 or r.status_code >= 500:
            last = f"HTTP {r.status_code}"
            continue
        if r.status_code != 200:
            why = " ".join(r.text.split())[:300]
            raise CatalogueError(f"catalogue answered HTTP {r.status_code} for {_query(url, params)}: {why}")
        return r.json()
    raise CatalogueError(f"catalogue unreachable after {RETRIES + 1} attempts ({last}): {_query(url, params)}")


def _query(url, params):
    """The request as a readable URL (catalogue searches carry no credentials)."""
    return url + ("?" + "&".join(f"{k}={v}" for k, v in params.items()) if params else "")


def stac_range(start: datetime, end: datetime) -> str:
    """A closed STAC datetime range in UTC ending in Z, as ESA's scripts send it (MAAP's catalogue answered
    HTTP 400 to a range written with "+00:00" and an open end)."""
    return "/".join(t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") for t in (start, end))


def search(collection, cql, datetime=None, url=None):
    base = (url or os.environ.get("BPSRUN_STAC_URL") or DEFAULT_URL).rstrip("/")
    if not isinstance(collection, str):
        collection = ",".join(collection)
    params = {"collections": collection, "limit": 100, "filter": cql, "filter-lang": "cql2-text"}
    if datetime:
        params["datetime"] = datetime
    items, page, nxt = [], _get(base + "/search", params), True
    while nxt:
        items += page.get("features", [])
        nxt = next((l["href"] for l in page.get("links", []) if l.get("rel") == "next"), None)
        if nxt:
            page = _get(nxt)
    return items


def _product(item, collection):
    p = item["properties"]
    return {"id": item["id"], "href": item["assets"]["product"]["href"],
            "size": item["assets"]["product"].get("file:size"),
            "collection": collection, "start": p.get("start_datetime") or p.get("datetime"),
            "end": p.get("end_datetime")}


def _utc(s):
    d = datetime.fromisoformat(s)
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def aux_items(product_type, collections=AUX_COLLECTIONS, search=search, datetime=None,
              newest_only: bool = True) -> list[dict]:
    """One entry per id, sorted by id; with newest_only, one per (type, start, stop, baseline): the newest creation."""
    kw = {"datetime": datetime} if datetime else {}
    out = {}
    for it in search(collections[0] if len(collections) == 1 else collections, f"product:type='{product_type}'", **kw):
        m = AUX_TAIL.search(it["id"])
        if not m:
            log.warning("dropping item with unrecognised id: %s", it.get("id"))
            continue
        p = _product(it, it.get("collection") or collections[0])
        p["start"] = p["start"] or _stamp(m[1]).isoformat()
        p["end"] = p["end"] or _stamp(m[2]).isoformat()
        p["baseline"], p["created"] = int(m[3]), int(m[4], 36)
        out[it["id"]] = p
    if newest_only:
        best = {}
        for p in out.values():
            k = p["id"][:-7]
            if k not in best or p["created"] > best[k]["created"]:
                best[k] = p
        out = {p["id"]: p for p in best.values()}
    return sorted(out.values(), key=lambda p: p["id"])


def rank_aux(items, baseline, times) -> list[dict]:
    times = [_utc(t.isoformat()) for t in times]

    def covers(p):
        return all(_utc(p["start"]) <= t <= _utc(p["end"]) for t in times)
    # stable: ties stay in id order
    return sorted(sorted(items, key=lambda p: p["id"]),
                  key=lambda p: (p["baseline"] == int(baseline), covers(p), p["created"]), reverse=True)


def _order(f, baseline, *closest):
    """ESA's JOBuilder order of AUX files: the chosen baseline, higher baselines, [closest], newest creation, id."""
    return (f["baseline"] != int(baseline), -f["baseline"], *closest, -f["created"], f["id"])


def _t(v) -> datetime:
    """parse_id dicts hold datetimes, catalogue products ISO strings."""
    return v if isinstance(v, datetime) else _utc(v)


def match_raw0m(raw: dict, raw0ms: list[dict]) -> dict | None:
    """The RAW_0M of the RAW_0S's cycle and baseline that contains it, allowing 20 s past its stop (ESA's JOBuilder);
    the newest generation, then id. raw and raw0ms are parse_id dicts with their "id"."""
    late = timedelta(seconds=RAW0M_MARGIN_S)
    ok = [m for m in raw0ms if (m["cycle"], m["baseline"]) == (raw["cycle"], raw["baseline"])
          and _t(m["start"]) <= _t(raw["start"]) and _t(raw["stop"]) <= _t(m["stop"]) + late]
    return min(ok, key=lambda m: (-m["gen"], m["id"]), default=None)


def _span(f) -> tuple[datetime, datetime]:
    """An AUX file's start and stop from its id, as ESA's JOBuilder does: the catalogue's times may differ by a ms."""
    m = AUX_TAIL.search(f["id"])
    return _stamp(m[1]), _stamp(m[2])


def match_covering(raw: dict, files: list[dict], baseline: str) -> dict | None:
    """The AUX_ORB or AUX_ATT file (aux_items products) that contains the RAW_0S, with ESA's JOBuilder margins:
    10 s, except at a 00:00:00 start and a 23:59:59 stop. By _order, the start closest to the RAW_0S's first."""
    start, stop, margin = _t(raw["start"]), _t(raw["stop"]), timedelta(seconds=AUX_MARGIN_S)

    def covers(f):
        a, b = _span(f)
        return ((a if a.time() == MIDNIGHT else a - margin) <= start
                and stop <= (b if b.time() == LAST_SECOND else b + margin))
    return min((f for f in files if covers(f)), key=lambda f: _order(f, baseline, abs(_span(f)[0] - start)),
               default=None)


def match_tec(raw: dict, files: list[dict], baseline: str) -> list[dict]:
    """Every daily AUX_TEC file that overlaps the RAW_0S, the first per day by _order, at most 2, by start."""
    start, stop = _t(raw["start"]), _t(raw["stop"])
    days = {}
    for f in sorted(files, key=lambda f: (_span(f)[0], _order(f, baseline))):
        a, b = _span(f)
        if a.time() == MIDNIGHT and b.time() == LAST_SECOND and a <= stop and start <= b:
            days.setdefault(a.date(), f)
    return list(days.values())[:2]
