"""ESA MAAP Processing saves only the folders of outDir named after an output ID: products (one zip per
L1 product) and report (one zip with the report, the JobOrders and the logs). From BPS-L0-to-L2B."""
from __future__ import annotations

import shutil
import time
import zipfile
from pathlib import Path


def _zip(entries, dest: Path, method: int) -> None:
    tmp = dest.with_name(dest.name + ".part")
    try:
        with zipfile.ZipFile(tmp, "w", method) as z:
            for f, name in entries:
                z.write(f, name)
    except BaseException:
        tmp.unlink(missing_ok=True)  # never leave a broken zip where Intellect would save it
        raise
    tmp.replace(dest)


def _zip_folder(folder: Path, dest: Path) -> None:
    # stored, not compressed: the rasters are compressed already
    files = sorted(p for p in folder.rglob("*") if p.is_file())
    _zip(((f, f"{folder.name}/{f.relative_to(folder).as_posix()}") for f in files), dest, zipfile.ZIP_STORED)


def export_product(product: Path, out_dir: Path) -> Path:
    """Zip one product into out_dir/products/<name>.zip, then delete its folder."""
    products = Path(out_dir) / "products"
    products.mkdir(parents=True, exist_ok=True)
    dest = products / f"{product.name}.zip"
    _zip_folder(product, dest)
    shutil.rmtree(product)
    return dest


def export_report(out_dir: Path) -> Path:
    files = [f for f in (out_dir / "run_report.json", out_dir / "run.log", *sorted(out_dir.glob("logs/*.log")),
                         *sorted(out_dir.glob("joborders/*.xml"))) if f.is_file()]
    (out_dir / "report").mkdir(exist_ok=True)
    stem = time.strftime("BPS_report_%Y%m%dT%H%M%SZ", time.gmtime())
    dest = out_dir / "report" / f"{stem}.zip"
    _zip(((f, f"{stem}/{f.relative_to(out_dir).as_posix()}") for f in files), dest, zipfile.ZIP_DEFLATED)
    return dest
