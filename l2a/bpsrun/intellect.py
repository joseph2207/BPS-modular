"""ESA MAAP Processing saves only the folders of outDir named after an output ID. Each gets one zip:
products (the L2A products) and report (the report, the logs and the JobOrder)."""
from __future__ import annotations

import time
import zipfile
from pathlib import Path


def _zip(dest: Path, method: int, files, texts=()) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    try:
        with zipfile.ZipFile(tmp, "w", method) as z:
            for f, name in files:
                z.write(f, name)
            for name, text in texts:
                z.writestr(name, text)
    except BaseException:
        tmp.unlink(missing_ok=True)  # never leave a broken zip where Intellect would save it
        raise
    tmp.replace(dest)
    return dest


def export_products(products: list[Path], out_dir: Path, name: str, why: str) -> Path:
    """One folder per product. Without any, the zip says why, so a job always has both outputs."""
    files = ((f, f.relative_to(p.parent).as_posix()) for p in products for f in sorted(p.rglob("*")) if f.is_file())
    texts = [] if products else [("NO_PRODUCTS.txt", f"No product was made.\n{why}\n")]
    # stored, not compressed: the rasters are compressed already
    return _zip(out_dir / "products" / f"{name}.zip", zipfile.ZIP_STORED, files, texts)


def export_report(out_dir: Path, status: str) -> Path:
    files = [f for f in (out_dir / "run_report.json", out_dir / "run.log", *sorted(out_dir.glob("logs/*.log")),
                         *sorted(out_dir.glob("joborders/*.xml"))) if f.is_file()]
    stem = f"BPS_L2A_report_{status.upper()}_{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    return _zip(out_dir / "report" / f"{stem}.zip", zipfile.ZIP_DEFLATED,
                ((f, f"{stem}/{f.relative_to(out_dir).as_posix()}") for f in files))
