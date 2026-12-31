"""L1 service: one RAW_0S (a catalogue input) -> L1A (SCS__1S, SCS__1M) and L1B (DGM__1S) of every frame in it.
The input selection, AUX choice, JobOrders and success checks are those of BPS-L0-to-L2B."""
from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
import zipfile
from datetime import timedelta
from pathlib import Path

from bpscommon import auth, download
from bpsrun import auxread, catalogue, frames, preflight, runner
from bpsrun.config import Config

log = logging.getLogger(__name__)
L0 = "BiomassLevel0"
WGS84 = "Height model set to 'WGS84'"  # BPS's warning when it falls back from the DEM to the ellipsoid


class RunError(Exception):
    """Message is shown to the user as is."""


def select(cfg: Config) -> dict:
    """The catalogue products needed for cfg.raw_0s; "aux" holds AUX_INS and AUX_PP1 candidates, best first."""
    raw, sw = cfg.raw, cfg.raw["swath"]
    span = catalogue.stac_range(raw["start"], raw["stop"])
    raw0ms = []
    for it in catalogue.search(L0, f"product:type='{sw}_RAW__0M'", datetime=span):
        try:
            m = catalogue.parse_id(it["id"])
        except ValueError:
            log.debug("Ignoring a RAW_0M with an unrecognised id: %s", it["id"])
            continue
        if m["phase"] == raw["phase"]:
            raw0ms.append(m | {"item": it})
    raw0m = catalogue.match_raw0m(raw, raw0ms)
    day = timedelta(days=1)
    around = catalogue.stac_range(raw["start"] - day, raw["stop"] + day)
    orbs, atts, tecs = (catalogue.aux_items(t, datetime=around)
                        for t in ("AUX_ORB___", "AUX_ATT___", "AUX_TEC___"))
    orb = catalogue.match_covering(raw, orbs, raw["baseline"])
    att = catalogue.match_covering(raw, atts, raw["baseline"])
    if missing := [n for n, x in (("RAW_0M", raw0m), ("AUX_ORB", orb), ("AUX_ATT", att)) if not x]:
        raise RunError(f"The MAAP catalogue has no {', '.join(missing)} for {cfg.raw_0s}, so it cannot be processed.")
    aux = {}
    for kind in ("AUX_INS___", "AUX_PP1___"):
        if not (items := catalogue.aux_items(kind, newest_only=False)):
            raise RunError(f"No {kind} file found in the MAAP catalogue.")
        aux[kind] = catalogue.rank_aux(items, cfg.baseline, [raw["start"], raw["stop"]])
    return {"raw0m": catalogue._product(raw0m["item"], L0),
            "orb": orb, "att": att, "tec": catalogue.match_tec(raw, tecs, raw["baseline"]), "aux": aux}


def choose_aux(cfg, kind, candidates, dest, token, python, dem, skipped) -> tuple[dict, dict]:
    """The first candidate that this BPS version can read, and what its reader says about it. The others
    are only recorded: the job log names the selected products."""
    for p in candidates:
        download.fetch(p, dest, token)
        r = auxread.read_aux(python, kind, dest / p["id"], cfg.bps_version, dem)
        if r["ok"]:
            return p, r
        skipped.append({"id": p["id"], "reason": r.get("error")})
    raise RunError(f"BPS {cfg.bps_version} cannot read any {kind} file in the catalogue (reasons: skipped_aux in "
                   "run_report.json). Choose another BPS_version.")


def _notes(cfg: Config, p: dict) -> list[str]:
    """What the user should know about a selected AUX file."""
    notes = []
    if p["baseline"] != int(cfg.baseline):
        notes.append(f"baseline {p['baseline']:02d}: no file of baseline {cfg.baseline} that BPS "
                     f"{cfg.bps_version} can read")
    if not all(catalogue._utc(p["start"]) <= t <= catalogue._utc(p["end"]) for t in (cfg.raw["start"], cfg.raw["stop"])):
        notes.append("not valid on the acquisition date, still the best there is")
    return notes


def _numbers(frame_ids) -> str:
    return ", ".join(f"{f:03d}" for f in frame_ids)


def run(cfg: Config, installed: dict, work: Path, report: dict, made: list[Path]) -> None:
    """Fill report and made as the job goes, so a failure still leaves what was chosen and produced."""
    out_dir = work / "outDir"
    scratch = work / "work"  # only products and report are saved by the platform
    sw, l0, aux_dir = cfg.raw["swath"], scratch / "L0", scratch / "AUX"
    bin_dir, res = Path(installed["bin"]), preflight.resources(work)
    gb = preflight.memory_gb()
    preflight.check_memory(gb)
    token = auth.Token(cfg.token)
    token.bearer()  # a bad token stops the job here, not after the search

    log.info("Searching the MAAP catalogue for the inputs of %s", cfg.raw_0s)
    s = select(cfg)
    try:
        chosen = {}
        for kind, candidates in s["aux"].items():
            chosen[kind] = choose_aux(cfg, kind, candidates, aux_dir, token, bin_dir / "python",
                                      res.get("DEM"), report["skipped_aux"])
        (ins, _), (pp1, verdict) = chosen["AUX_INS___"], chosen["AUX_PP1___"]
        used = {"RAW_0S": cfg.raw_0s, "RAW_0M": s["raw0m"]["id"], "AUX_ORB": s["orb"]["id"],
                "AUX_ATT": s["att"]["id"], "AUX_TEC": ", ".join(t["id"] for t in s["tec"]) or "none"}
        for name, p in (("AUX_INS", ins), ("AUX_PP1", pp1)):
            notes = _notes(cfg, p)
            report["warnings"] += [f"{p['id']}: {n}." for n in notes]
            used[name] = p["id"] + (f" ({'; '.join(notes)})" if notes else "")
        report["inputs_used"] = used
        log.info("Selected products:\n%s", "\n".join(f"  {k:<8} {v}" for k, v in used.items()))

        # fail on anything missing before the large downloads
        if verdict["dem_missing"]:
            where = verdict["dem_missing"].replace("<resources>", str(work))
            raise RunError(f"DEM folder not found: {where} (asked for by {pp1['id']}).")
        if verdict["iono"]:
            if absent := [n for n in ("GMF", "IRI") if n not in res]:
                raise RunError(f"{' and '.join(absent)} folder not found in {work} ({pp1['id']} needs it).")
            if not s["tec"]:
                raise RunError(f"The catalogue has no AUX_TEC for this date, which {pp1['id']} needs.")

        log.info("Downloading RAW_0M and AUX files")
        try:
            download.fetch(s["raw0m"], l0, token)
        except download.Refused as e:
            raise RunError(f"MAAP refused the Level 0 download ({e}). Ask ESA MAAP support for L0 access.") from None
        for p in (s["orb"], s["att"], *s["tec"]):
            download.fetch(p, l0, token)
    except download.DownloadError as e:
        raise RunError(f"Download failed: {e}") from None

    log.info("Unzipping RAW_0S")
    try:
        raw0s = download.extract(cfg.raw_zip, l0 / cfg.raw_0s)
    except zipfile.BadZipFile:
        raise RunError(f"The zip of {cfg.raw_0s} that Intellect downloaded is damaged: run the job again.") from None

    values = {"VERSION": installed["tag"], "CPU_CORES": str(preflight.cpus()),
              "RAM_MB": str(int(gb * 1024 * runner.RAM_SHARE)), "BASELINE": cfg.baseline,
              "TYPE_RAW0S": f"{sw}_RAW__0S", "PATH_RAW0S": str(raw0s),
              "TYPE_RAW0M": f"{sw}_RAW__0M", "PATH_RAW0M": str(l0 / s["raw0m"]["id"]),
              "PATH_AUX_ORB": str(l0 / s["orb"]["id"])}

    log.info("Framing")
    framing = scratch / "framing"
    framing.mkdir(parents=True, exist_ok=True)
    try:
        start, stop = frames.read_valid_time(raw0s)  # ESA's JOBuilder frames the RAW_0S validity
    except (ET.ParseError, ValueError) as e:
        raise RunError(f"Could not read the validity time of {cfg.raw_0s}: {e}") from None
    if err := runner.run("L1F", "L1F", values | {"START_TIME": start, "STOP_TIME": stop, "OUTPUT_DIR": str(framing)},
                      bin_dir, out_dir, scratch):
        raise RunError(f"Framing failed. {err}")
    records = [r | {"swath": sw, "cycle": cfg.raw["cycle"]} for f in sorted(framing.glob("*.EOF"))
               if (r := frames.read_eof(f))]
    if not records:
        raise RunError("BPS framing found no frame in this RAW_0S.")
    todo = [r for _, r in sorted(frames.one_record_per_frame(records).items())]
    report["frames_in_product"] = in_product = [r["frame"] for r in todo]
    if unknown := [f for f in cfg.frames if f not in in_product]:
        raise RunError(f"Frame(s) {_numbers(unknown)} not in this RAW_0S. It has: {_numbers(in_product)}.")
    todo = [r for r in todo if not cfg.frames or r["frame"] in cfg.frames]
    log.info("Frames in this product: %s. Processing: %s. Delivering: %s.", _numbers(in_product),
             _numbers(r["frame"] for r in todo), ", ".join(t.replace("__", "_") for t in cfg.outputs))
    report["frames"] = [{"frame": r["frame"], "status": "not run", "products": [], "message": ""} for r in todo]

    values |= {
        # BPS takes the DEM database root and finds the folder AUX_PP1 names under it
        "CFG_FILES": runner.cfg_files_block({"DEM": str(res["DEM"]) if verdict["dem"] else None,
                                          **{n: str(res[n]) if verdict["iono"] else None for n in ("GMF", "IRI")}}),
        "PATH_AUX_ATT": str(l0 / s["att"]["id"]),
        "AUX_TEC_INPUT": runner.aux_tec_block([str(l0 / t["id"]) for t in s["tec"]]),
        "PATH_AUX_INS": str(aux_dir / ins["id"]), "PATH_AUX_PP1": str(aux_dir / pp1["id"]),
        # BPS requires both SCS outputs in every run; DGM is left out of the JobOrder when not asked for
        **{f"TYPE_{t}": f"{sw}_{t}" if t != "DGM__1S" or t in cfg.outputs else None for t in runner.L1_TYPES}}
    for n, (r, row) in enumerate(zip(todo, report["frames"]), 1):
        name = f"L1_F{r['frame']:03d}"
        log.info("Processing frame %03d (%d of %d)", r["frame"], n, len(todo))
        out = scratch / name
        out.mkdir(parents=True, exist_ok=True)
        err = runner.run("L1", name, values | {"OUTPUT_DIR": str(out), "START_TIME": r["start"], "STOP_TIME": r["stop"],
                                            "FRAME_ID": f"{r['frame']:03d}", "FRAME_STATUS": r["status"]},
                      bin_dir, out_dir, scratch)
        if not err and not any(out.glob(f"BIO_{sw}_SCS__1S_*")):
            err = f"BPS finished without {sw}_SCS__1S."
        if not err and WGS84 in (out_dir / "logs" / f"{name}.log").read_text(errors="replace"):
            err = "BPS processed this frame on the WGS84 ellipsoid instead of the DEM."
        if not err:
            found = {t: sorted(out.glob(f"BIO_{sw}_{t}_*")) for t in cfg.outputs}
            products = [p for paths in found.values() for p in paths]
            made += products
            row["products"] = [p.name for p in products]
            if missing := [t for t, paths in found.items() if not paths]:
                err = f"BPS made no {', '.join(missing)}."
        if err:
            row.update(status="failed", message=err)
            log.error("Frame %03d failed: %s", r["frame"], err)
        else:
            row["status"] = "done"
