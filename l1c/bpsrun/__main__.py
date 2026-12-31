"""python -m bpsrun l1c | versions. A job ends with exit code 0 also when it fails, because ESA MAAP Processing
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
from bpsrun import catalogue, config, intellect, l1c, preflight, runner

log = logging.getLogger("bpsrun")
EXPECTED = (config.InputError, preflight.PreflightError, l1c.RunError, auth.AuthError, catalogue.CatalogueError)


def _save(report: dict, made: list[Path], out: Path) -> None:
    """The two outputs: products zip, then the report, which includes what happened to the products."""
    name = f"BPS_L1C_products_{report.get('period') or time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    try:
        intellect.export_products(made, out, name, report["error"] or "")
    except Exception as e:  # a full disk, for example
        log.exception("Could not zip the products")
        report["error"], made = f"Could not zip the products: {e}", []
        with contextlib.suppress(Exception):  # the report matters more
            intellect.export_products(made, out, name, report["error"])
    report["status"] = "success" if made and not report["error"] else "failed"
    (out / "run_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    log.info("Result: %s", report["status"].upper())
    intellect.export_report(out, report["status"])


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv not in (["l1c"], ["versions"]):
        print("usage: python -m bpsrun l1c | versions", file=sys.stderr)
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
    report = {"warnings": [], "skipped_aux": [], "error": None}
    made: list[Path] = []  # the stack's product folders, once it is good
    try:
        manifest = runner.load_manifest()
        report["image"] = manifest.get("image")
        cfg = config.load_config(work, sorted(manifest["versions"]))
        report["inputs"] = cfg.public()
        installed = manifest["versions"][cfg.bps_version]
        report["bps_fixes"] = installed.get("fixes", [])
        log.info("Image %s, BPS %s", (manifest.get("image") or {}).get("tag", "unknown"), cfg.bps_version)
        l1c.run(cfg, installed, work, report, made)
    except EXPECTED as e:
        report["error"] = str(e)
        log.error("%s", e)
    except Exception as e:  # anything else: still save the report
        report["error"] = f"{type(e).__name__}: {e}"
        log.exception("The job failed")

    try:
        _save(report, made, out)
    except Exception:
        log.exception("Could not save the outputs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
