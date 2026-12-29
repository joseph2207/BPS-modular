"""python -m bpsrun l1 | versions. Exit code 0 when at least one frame was processed, else 1."""
from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path

from bpsrun import auth, catalogue, config, intellect, l1, preflight, runner

log = logging.getLogger("bpsrun")
EXPECTED = (config.InputError, preflight.PreflightError, l1.RunError, auth.AuthError, catalogue.CatalogueError)


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv not in (["l1"], ["versions"]):
        print("usage: python -m bpsrun l1 | versions", file=sys.stderr)
        return 2
    manifest = runner.load_manifest()
    if argv == ["versions"]:
        for v, info in sorted(manifest["versions"].items()):
            print(v, info["tag"])
        return 0

    work = Path(os.environ.get("WORK_DIR") or "/home/worker/workDir")
    out = work / "outDir"
    out.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", force=True,
                        handlers=[logging.StreamHandler(sys.stdout), logging.FileHandler(out / "run.log")])
    report = {"image": manifest.get("image"), "warnings": [], "frames": [], "error": None}
    try:
        cfg = config.load_config(work, sorted(manifest["versions"]))
        report["inputs"] = cfg.public()
        installed = manifest["versions"][cfg.bps_version]
        report["bps_fixes"] = installed.get("fixes", [])
        log.info("Image %s, BPS %s", (manifest.get("image") or {}).get("tag", "unknown"), cfg.bps_version)
        l1.run(cfg, installed, work, report)
    except EXPECTED as e:
        report["error"] = str(e)
        log.error("%s", e)
    except Exception as e:  # anything else: still save the report and the products already made
        report["error"] = f"{type(e).__name__}: {e}"
        log.exception("The job failed")

    done = sum(f["status"] == "done" for f in report["frames"])
    complete = done == len(report["frames"]) and not report["error"]
    report["status"] = ("done" if complete else "partial") if done else "failed"
    (out / "run_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    log.info("Result: %s, %d of %d frame(s) processed", report["status"], done, len(report["frames"]))
    intellect.export_report(out)
    return 0 if done else 1


if __name__ == "__main__":
    sys.exit(main())
