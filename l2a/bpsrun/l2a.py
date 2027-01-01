"""L2A service: one STA__1S (a catalogue input) plus the other repeat cycles of its frame -> one L2A run.
The JobOrder is that of BPS-L0-to-L2B, without a previous FD (the owner's choice)."""
from __future__ import annotations

import logging
import zipfile
from pathlib import Path
from xml.etree import ElementTree

from bpscommon import auth, download
from bpsrun import auxread, catalogue, preflight, runner
from bpsrun.config import Config

log = logging.getLogger(__name__)
L1C = ("BiomassLevel1c", "BiomassLevel1cIOC")  # what ESA's get_stack searches
MIN_PRODUCTS = 2
MIN_GB = 20  # BPS-L0-to-L2B's minimum for any BPS processor
SAME = ("swath", "ptype", "phase", "gc", "mc", "track", "frame", "baseline")  # what one stack shares
OUTPUTS = ("FP_FD__L2A", "FP_FH__L2A", "FP_GN__L2A")


class RunError(Exception):
    """Message is shown to the user as is."""


def select(cfg: Config) -> tuple[list[dict], str | None]:
    """The catalogue products to process with cfg.sta: one per other repeat cycle, the newest (the last 6
    characters of the id) of each. Also the id of a newer version of cfg.sta, if there is one."""
    p = cfg.product
    cql = (f"product:type='{p['swath']}_STA__1S' and eofeos:global_coverage_id={p['gc']} and "
           f"eofeos:major_cycle_id={p['mc']} and track={p['track']} and frame={p['frame']}")
    best = {}
    for it in catalogue.search(L1C, cql):
        try:
            m = catalogue.parse_id(it["id"])
        except ValueError:
            log.debug("Ignoring an L1C with an unrecognised id: %s", it["id"])
            continue
        if any(m[k] != p[k] for k in SAME) or m["cycle"] == 0:  # cycle 0 is a drift product
            continue
        key = (m["gen"], it["id"])
        if m["cycle"] not in best or key > best[m["cycle"]][0]:
            best[m["cycle"]] = key, it
    # the selected cycle is the user's own product
    own = best.pop(p["cycle"], None)
    newer = own[1]["id"] if own and own[0] > (p["gen"], cfg.sta) else None
    return [catalogue._product(it, L1C[0]) for _, (_, it) in sorted(best.items())], newer


def primary_image(folder: Path) -> str:
    """The L1A that this L1C was coregistered to, read from the file and element BPS reads it from."""
    annot = folder / "annotation_coregistered" / f"{folder.name[:-10].lower()}_annot.xml"
    try:
        name = ElementTree.parse(annot).findtext(".//staCoregistrationParameters/primaryImage")
    except (OSError, ElementTree.ParseError):
        name = None
    if not name or not name.strip():
        raise RunError(f"{folder.name} does not say which primary image it was coregistered to ({annot.name} is "
                       "missing or incomplete), so it cannot be processed with the others.")
    return name.strip()


def choose_pp2(cfg: Config, dates: list, dest: Path, token, python: Path, skipped: list) -> dict:
    """The best AUX_PP2_2A that this BPS version can read."""
    for p in catalogue.rank_aux(catalogue.aux_items("AUX_PP2_2A"), cfg.baseline, dates):
        download.fetch(p, dest, token)
        r = auxread.read_aux(python, "AUX_PP2_2A", dest / p["id"])
        if r["ok"]:
            return p
        skipped.append({"id": p["id"], "reason": r.get("error") or r.get("import_error")})
    raise RunError(f"There is no AUX_PP2_2A file in the catalogue that BPS {cfg.bps_version} can read (reasons: "
                   "skipped_aux in run_report.json). Choose another BPS_version.")


def _notes(cfg: Config, p: dict, dates: list) -> list[str]:
    notes = []
    if p["baseline"] != int(cfg.baseline):
        notes.append(f"baseline {p['baseline']:02d}: no file of baseline {cfg.baseline} that BPS "
                     f"{cfg.bps_version} can read")
    if not all(catalogue._utc(p["start"]) <= t <= catalogue._utc(p["end"]) for t in dates):
        notes.append("not valid on every acquisition date, still the best there is")
    return notes


def _fetch_stack(cfg: Config, others: list[dict], newer: str | None, dest: Path, token) -> None:
    """Unpack the selected L1C and download the others, stopping at the first with another primary image."""
    try:
        download.extract(cfg.sta_zip, dest / cfg.sta)
    except zipfile.BadZipFile:
        raise RunError(f"The zip of {cfg.sta} that Intellect downloaded is damaged: run the job again.") from None
    primary = primary_image(dest / cfg.sta)
    log.info("Downloading %d L1C products", len(others))
    for p in others:
        download.fetch(p, dest, token)
        if (other := primary_image(dest / p["id"])) != primary:
            hint = f" The catalogue has a newer version of your product: try selecting {newer}." if newer else ""
            raise RunError(f"The L1C products were not coregistered to the same primary image, so they cannot be "
                           f"processed together. {cfg.sta} has {primary}; {p['id']} has {other}.{hint}")


def run(cfg: Config, installed: dict, work: Path, report: dict, made: list[Path]) -> None:
    """Fill report and made as the job goes, so a failure still leaves what was chosen and produced."""
    out_dir = work / "outDir"
    scratch = work / "work"  # only products and report are saved by the platform
    l1c_dir, aux_dir, bin_dir = scratch / "L1C", scratch / "AUX", Path(installed["bin"])
    python = bin_dir / "python"
    if not (fnf := preflight.fnf(work)):
        raise RunError(f"FNF folder not found in {work}: it holds the forest mask that L2A needs.")
    if not auxread.read_aux(python, "FNF", fnf)["ok"]:
        raise RunError(f"BPS {cfg.bps_version} finds no FNF product in {fnf}.")
    if (gb := preflight.memory_gb()) < MIN_GB * 0.95:  # a container sees a little less than it is given
        raise RunError(f"The job has {gb:.0f} GB of memory and BPS needs at least {MIN_GB} GB: raise Memory in the "
                       "service's Descriptor tab.")
    token = auth.Token(cfg.token)
    token.bearer()  # a bad token stops the job here, not after the search

    log.info("Searching the MAAP catalogue for the other repeat cycles of %s", cfg.sta)
    others, newer = select(cfg)
    ids = sorted([cfg.sta, *(p["id"] for p in others)], key=lambda i: catalogue.parse_id(i)["start"])
    parts = [catalogue.parse_id(i) for i in ids]
    if len(ids) < MIN_PRODUCTS:
        p = cfg.product
        raise RunError(f"The MAAP catalogue has {len(ids)} L1C product(s) of this stack (cycle C{p['cycle']:02d}), "
                       f"and L2A needs at least {MIN_PRODUCTS}: {p['swath']}, major cycle M{p['mc']:02d}, track "
                       f"T{p['track']:03d}, frame F{p['frame']:03d}, baseline {cfg.baseline}.")
    start, stop = parts[0]["start"], max(m["stop"] for m in parts)
    report["period"] = f"{start:%Y%m%dT%H%M%S}_{stop:%Y%m%dT%H%M%S}"

    try:
        dates = [m["start"] for m in parts]
        pp2 = choose_pp2(cfg, dates, aux_dir, token, python, report["skipped_aux"])
        notes = _notes(cfg, pp2, dates)
        report["warnings"] += [f"{pp2['id']}: {n}." for n in notes]
        report["inputs_used"] = {"SX_STA__1S": cfg.sta, "L1C": ids, "AUX_PP2_2A": pp2["id"]}
        log.info("Selected products (%d dates):\n%s\n  AUX_PP2_2A %s", len(ids),
                 "\n".join(f"  L1C     {i}" for i in ids), pp2["id"] + (f" ({'; '.join(notes)})" if notes else ""))
        _fetch_stack(cfg, others, newer, l1c_dir, token)
    except download.DownloadError as e:
        raise RunError(f"Download failed: {e}") from None

    out = scratch / "L2A"
    out.mkdir(parents=True, exist_ok=True)
    log.info("L2A processing of %d dates", len(ids))
    err = runner.run({"VERSION": installed["tag"], "CPU_CORES": str(preflight.cpus()),
                      "RAM_MB": str(int(gb * 1024 * runner.RAM_SHARE)), "BASELINE": cfg.baseline,
                      "OUTPUT_DIR": str(out), "PATH_FNF": str(fnf), "PATH_AUX_PP2_2A": str(aux_dir / pp2["id"]),
                      "TYPE_STA1S": f"{cfg.product['swath']}_STA__1S",
                      "LIST_OF_STA_FILES": [str(l1c_dir / i) for i in ids]}, bin_dir, out_dir, scratch)
    if err:
        raise RunError(f"L2A processing failed. {err}")
    found = {t: sorted(out.glob(f"BIO_{t}_*")) for t in OUTPUTS}
    made += [f for folders in found.values() for f in folders]  # what BPS wrote is kept, also if some is missing
    if not made:
        raise RunError("BPS finished without any L2A product: it skips a frame with too little forest in the FNF "
                       "mask (see logs/L2A.log in the report).")
    expected = OUTPUTS if cfg.product["phase"] == "I" else OUTPUTS[1:]  # FD is for interferometric stacks
    if missing := [t for t in expected if not found[t]]:
        raise RunError(f"BPS finished without {', '.join(missing)} (see logs/L2A.log in the report).")
