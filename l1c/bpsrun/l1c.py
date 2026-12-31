"""L1C service: one SCS__1S (a catalogue input) plus the other repeat cycles of its frame -> one stack
(STA__1S per date and one STA__1M). The JobOrder, AUX_PPS choice and success checks are those of BPS-L0-to-L2B."""
from __future__ import annotations

import logging
import math
import zipfile
from pathlib import Path

from bpscommon import auth, download
from bpsrun import auxread, catalogue, preflight, runner
from bpsrun.config import Config

log = logging.getLogger(__name__)
L1A = "BiomassLevel1a"
MIN_DATES = 3
SAME = ("swath", "ptype", "phase", "gc", "mc", "track", "frame", "baseline")  # what one stack shares
PHASES = {"T": "TOMOGRAPHIC", "I": "INTERFEROMETRIC"}
NO_FNF = "Could not retrieve any FNF mask"  # BPS goes on without the mask after this warning


class RunError(Exception):
    """Message is shown to the user as is."""


def select(cfg: Config) -> list[dict]:
    """The catalogue products to stack with cfg.scs: one per other repeat cycle, the newest (the last 6
    characters of the id) of each."""
    p = cfg.product
    cql = (f"product:type='{p['swath']}_SCS__1S' and eofeos:global_coverage_id={p['gc']} and "
           f"eofeos:major_cycle_id={p['mc']} and track={p['track']} and frame={p['frame']}")
    best = {}
    for it in catalogue.search(L1A, cql):
        try:
            m = catalogue.parse_id(it["id"])
        except ValueError:
            log.debug("Ignoring an L1A with an unrecognised id: %s", it["id"])
            continue
        # cycle 0 is a drift product; the selected cycle is the user's own product
        if any(m[k] != p[k] for k in SAME) or m["cycle"] in (0, p["cycle"]):
            continue
        key = (m["gen"], it["id"])
        if m["cycle"] not in best or key > best[m["cycle"]][0]:
            best[m["cycle"]] = key, it
    return [catalogue._product(it, L1A) for _, (_, it) in sorted(best.items())]


def stack_needs(n: int, duration_s: float, azf: bool, azf32: bool, skp: bool, skp32: bool) -> tuple[int, int]:
    """(RAM MB, disk MB) the stack processor asks for n dates of duration_s: the formulas of BPS's
    bps/stack_processor/utils/memorycheck.py, which buildcheck compares with each version's own."""
    def ram(per_date, base):
        return 1500 + (per_date * n + base) * duration_s / 29.0

    loads = [ram(2599.2857, 2747.8571), ram(437.5, 7923.9286), ram(2719.6429, 5381.7857)]  # preproc, coreg, export
    if azf:
        loads.append(ram(2423.5714, 10229.2857) if azf32 else ram(3192.0, 13468.0))
    if skp:
        loads.append(ram(4895.0, 6267.8571) if skp32 else ram(7325.0, 8570.0))
    disk = (5142.8571 * n + 250  # working dir
            + (1234.3334 + 100) * n  # L1A
            + (1233.3334 + 100) * n  # L1C
            ) * duration_s / 29.0
    return math.ceil(max(loads)), math.ceil(disk)


def choose_pps(cfg: Config, dates: list, dest: Path, token, python: Path, skipped: list) -> tuple[dict, dict]:
    """The best AUX_PPS that this BPS version can read, and what its reader says about it."""
    for p in catalogue.rank_aux(catalogue.aux_items("AUX_PPS___"), cfg.baseline, dates):
        download.fetch(p, dest, token)
        r = auxread.read_aux(python, "AUX_PPS___", dest / p["id"])
        if r.pop("ok"):
            return p, r
        skipped.append({"id": p["id"], "reason": r.get("error")})
    raise RunError(f"BPS {cfg.bps_version} cannot read any AUX_PPS file in the catalogue (reasons: skipped_aux in "
                   "run_report.json). Choose another BPS_version.")


def _notes(cfg: Config, p: dict, dates: list) -> list[str]:
    notes = []
    if p["baseline"] != int(cfg.baseline):
        notes.append(f"baseline {p['baseline']:02d}: no file of baseline {cfg.baseline} that BPS "
                     f"{cfg.bps_version} can read")
    if not all(catalogue._utc(p["start"]) <= t <= catalogue._utc(p["end"]) for t in dates):
        notes.append("not valid on every acquisition date, still the best there is")
    return notes


def run(cfg: Config, installed: dict, work: Path, report: dict, made: list[Path]) -> None:
    """Fill report and made as the job goes, so a failure still leaves what was chosen and produced."""
    out_dir = work / "outDir"
    scratch = work / "work"  # only products and report are saved by the platform
    l1a_dir, aux_dir, bin_dir = scratch / "L1A", scratch / "AUX", Path(installed["bin"])
    python = bin_dir / "python"
    if not (fnf := preflight.fnf(work)):
        raise RunError(f"FNF folder not found in {work}: it holds the forest mask that stacking needs.")
    if not auxread.read_aux(python, "FNF", fnf)["ok"]:
        raise RunError(f"BPS {cfg.bps_version} finds no FNF product in {fnf}.")
    token = auth.Token(cfg.token)
    token.bearer()  # a bad token stops the job here, not after the search

    log.info("Searching the MAAP catalogue for the other repeat cycles of %s", cfg.scs)
    others = select(cfg)
    ids = sorted([cfg.scs, *(p["id"] for p in others)], key=lambda i: catalogue.parse_id(i)["start"])
    parts = [catalogue.parse_id(i) for i in ids]
    if len(ids) < MIN_DATES:
        cycles = ", ".join(f"C{c:02d}" for c in sorted(m["cycle"] for m in parts))
        p = cfg.product
        raise RunError(f"The MAAP catalogue has {len(ids)} L1A product(s) of this stack (cycle(s) {cycles}), and a "
                       f"stack needs at least {MIN_DATES}: {p['swath']}, major cycle M{p['mc']:02d}, track "
                       f"T{p['track']:03d}, frame F{p['frame']:03d}, baseline {cfg.baseline}.")
    start, stop = parts[0]["start"], max(m["stop"] for m in parts)
    report["period"] = f"{start:%Y%m%dT%H%M%S}_{stop:%Y%m%dT%H%M%S}"

    try:
        dates = [m["start"] for m in parts]
        pps, flags = choose_pps(cfg, dates, aux_dir, token, python, report["skipped_aux"])
        notes = _notes(cfg, pps, dates)
        report["warnings"] += [f"{pps['id']}: {n}." for n in notes]
        report["inputs_used"] = {"SX_SCS": cfg.scs, "L1A": ids, "AUX_PPS": pps["id"]}
        log.info("Selected products (%d dates):\n%s\n  AUX_PPS %s", len(ids), "\n".join(f"  L1A     {i}" for i in ids),
                 pps["id"] + (f" ({'; '.join(notes)})" if notes else ""))

        # fail on anything missing before the large downloads
        gb = preflight.memory_gb()
        ram_mb = int(gb * 1024 * runner.RAM_SHARE)
        duration = sum((m["stop"] - m["start"]).total_seconds() for m in parts) / len(parts)
        need_ram, need_disk = stack_needs(len(ids), duration, **flags)
        if need_ram > ram_mb:
            raise RunError(f"Stacking {len(ids)} dates needs more memory than the job's {gb:.0f} GB. Give it at least "
                           f"{math.ceil(need_ram / runner.RAM_SHARE / 1024)} GB of Memory in the service's Descriptor "
                           "tab.")
        need_disk += math.ceil(1334.3334 * len(ids) * duration / 29.0)  # BPS counts the L1A it has on disk again
        if (free := preflight.free_mb(work)) < need_disk:
            raise RunError(f"Stacking {len(ids)} dates needs about {math.ceil(need_disk / 1024)} GB of free storage, "
                           f"the job has {free // 1024} GB. Raise Storage in the service's Descriptor tab.")

        try:
            download.extract(cfg.scs_zip, l1a_dir / cfg.scs)
        except zipfile.BadZipFile:
            raise RunError(f"The zip of {cfg.scs} that Intellect downloaded is damaged: run the job again.") from None
        log.info("Downloading %d L1A products", len(others))
        for p in others:
            download.fetch(p, l1a_dir, token)
    except download.DownloadError as e:
        raise RunError(f"Download failed: {e}") from None

    sw, out = cfg.product["swath"], scratch / "L1C"
    out.mkdir(parents=True, exist_ok=True)
    log.info("Stacking %d dates", len(ids))
    err = runner.run({"VERSION": installed["tag"], "CPU_CORES": str(preflight.cpus()), "RAM_MB": str(ram_mb),
                      "DISK_MB": str(preflight.free_mb(work)), "BASELINE": cfg.baseline, "OUTPUT_DIR": str(out),
                      "MISSION_PHASE": PHASES[cfg.product["phase"]], "SWATH": sw, "PATH_FNF": str(fnf),
                      "TYPE_SCS1S": f"{sw}_SCS__1S", "LIST_OF_SCS_FILES": [str(l1a_dir / i) for i in ids],
                      "PATH_AUX_PPS": str(aux_dir / pps["id"]), "TYPE_STA__1S": f"{sw}_STA__1S",
                      "TYPE_STA__1M": f"{sw}_STA__1M"}, bin_dir, out_dir, scratch)
    stacked, masks = sorted(out.glob(f"BIO_{sw}_STA__1S_*")), sorted(out.glob(f"BIO_{sw}_STA__1M_*"))
    if not err and len(stacked) != len(ids):
        err = f"BPS wrote {len(stacked)} {sw}_STA__1S for {len(ids)} dates."
    if not err and not masks:
        err = f"BPS finished without {sw}_STA__1M."
    if not err and NO_FNF in (out_dir / "logs" / "STA.log").read_text(errors="replace"):
        err = "BPS stacked without the FNF mask (see logs/STA.log in the report)."
    if err:
        raise RunError(f"Stacking failed. {err}")
    made += stacked + masks
