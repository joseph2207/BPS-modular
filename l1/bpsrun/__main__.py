"""python -m bpsrun l1 | versions. A job ends with exit code 0 also when it fails, because ESA MAAP Processing
saves the outputs only then. The name of the report zip says how it went."""
from __future__ import annotations

import contextlib
import json
import logging
import os
import sys
import time
from pathlib import Path

from bpscommon import auth
from bpsrun import catalogue, config, intellect, l1, preflight, runner

log = logging.getLogger("bpsrun")
EXPECTED = (config.InputError, preflight.PreflightError, l1.RunError, auth.AuthError, catalogue.CatalogueError)


def _save(report: dict, made: list[Path], out: Path, times: str) -> None:
    """The two outputs: products zip, then the report, which includes what happened to the products."""
    name = f"BPS_L1_products_{times}"
    why = report["error"] or "\n".join(f"Frame {f['frame']:03d}: {f['message']}"
                                       for f in report["frames"] if f["message"])
    try:
        intellect.export_products(made, out, name, why)
    except Exception as e:  # a full disk, for example
        log.exception("Could not zip the products")
        report["error"], made = f"Could not zip the products: {e}", []
        with contextlib.suppress(Exception):  # the report matters more
            intellect.export_products(made, out, name, report["error"])

    done = sum(f["status"] == "done" for f in report["frames"])
    complete = done == len(report["frames"]) and not report["error"]
    report["status"] = "failed" if not made else "success" if complete else "partial"
    (out / "run_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    log.info("Result: %s, %d of %d frame(s) processed", report["status"].upper(), done, len(report["frames"]))
    intellect.export_report(out, report["status"])


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv not in (["l1"], ["versions"]):
        print("usage: python -m bpsrun l1 | versions", file=sys.stderr)
        return 2
    if argv == ["versions"]:
        for v, info in sorted(runner.load_manifest()["versions"].items()):
            print(v, info["tag"])
        return 0

    work = Path(os.environ.get("WORK_DIR") or "/home/worker/workDir")
    out = work / "outDir"
    out.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True,
                        handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(out / "run.log")])
    report = {"warnings": [], "skipped_aux": [], "frames": [], "error": None}
    made: list[Path] = []  # product folders of the frames that worked
    times = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())  # replaced by the acquisition times once known
    try:
        manifest = runner.load_manifest()
        report["image"] = manifest.get("image")
        cfg = config.load_config(work, sorted(manifest["versions"]))
        times = f"{cfg.raw['start']:%Y%m%dT%H%M%S}_{cfg.raw['stop']:%Y%m%dT%H%M%S}"
        report["inputs"] = cfg.public()
        installed = manifest["versions"][cfg.bps_version]
        report["bps_fixes"] = installed.get("fixes", [])
        log.info("Image %s, BPS %s", (manifest.get("image") or {}).get("tag", "unknown"), cfg.bps_version)
        l1.run(cfg, installed, work, report, made)
    except EXPECTED as e:
        report["error"] = str(e)
        log.error("%s", e)
    except Exception as e:  # anything else: still save the report and the products already made
        report["error"] = f"{type(e).__name__}: {e}"
        log.exception("The job failed")

    try:
        _save(report, made, out, times)
    except Exception:
        log.exception("Could not save the outputs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
