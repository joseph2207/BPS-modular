"""MAAP STAC catalogue: search, product ids and the AUX files. The same as the L1C service's catalogue.py."""
import logging
import os
import re
import time as _time
from datetime import datetime, timezone

import requests

DEFAULT_URL = "https://catalog.maap.eo.esa.int/catalogue"
log = logging.getLogger(__name__)
BACKOFF = 1  # seconds; attempt n waits BACKOFF * 2**n; tests set 0
RETRIES = 5
ID = re.compile(r"^BIO_(S[123])_([A-Z0-9_]{7})_(\d{8}T\d{6})_(\d{8}T\d{6})_([TI])_G(\d\d)_M(\d\d)_C(\d\d|DR)"
                r"_T(\d{3})_F(\d{3}|___)_(\d\d)_([0-9A-Z]{6})$")
AUX_TAIL = re.compile(r"_(\d{8}T\d{6})_(\d{8}T\d{6})_(\d\d)_([0-9A-Z]{6})$")
AUX_COLLECTIONS = ["BiomassAux", "BiomassAuxIOC", "BiomassAuxRest"]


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


def search(collection, cql, url=None):
    base = (url or os.environ.get("BPSRUN_STAC_URL") or DEFAULT_URL).rstrip("/")
    if not isinstance(collection, str):
        collection = ",".join(collection)
    params = {"collections": collection, "limit": 100, "filter": cql, "filter-lang": "cql2-text"}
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


def aux_items(product_type) -> list[dict]:
    """Every AUX file of the type, with the baseline and creation time its id names."""
    out = {}
    for it in search(AUX_COLLECTIONS, f"product:type='{product_type}'"):
        m = AUX_TAIL.search(it["id"])
        if not m:
            log.debug("dropping item with unrecognised id: %s", it.get("id"))
            continue
        p = _product(it, it.get("collection") or AUX_COLLECTIONS[0])
        p["start"] = p["start"] or _stamp(m[1]).isoformat()
        p["end"] = p["end"] or _stamp(m[2]).isoformat()
        p["baseline"], p["created"] = int(m[3]), int(m[4], 36)
        out[it["id"]] = p
    return sorted(out.values(), key=lambda p: p["id"])


def rank_aux(items, baseline, times) -> list[dict]:
    times = [_utc(t.isoformat()) for t in times]

    def covers(p):
        return all(_utc(p["start"]) <= t <= _utc(p["end"]) for t in times)
    # stable: ties stay in id order
    return sorted(sorted(items, key=lambda p: p["id"]),
                  key=lambda p: (p["baseline"] == int(baseline), covers(p), p["created"]), reverse=True)
