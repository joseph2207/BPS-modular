"""The installed BPS versions, the L2A JobOrder and how the L2A processor is run (from BPS-L0-to-L2B)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections import deque
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import escape

PROCESSOR = "bps_l2a_processor"
PARSER = "bps.l2a_processor.core.parsing:parse_l2a_job_order"
RAM_SHARE = 0.9  # RAM given to BPS = container memory x this
FRAMING_LIBS = Path("lib") / "bps-l1-framing-processor-libs"


def tag_for(version: str) -> str:
    """4.4.5 -> 04.45 (vM.m.p -> 0M.mp)."""
    major, minor, patch = version.split(".")
    return f"0{major}.{minor}{patch}"


def load_manifest(path: Path | None = None) -> dict:
    path = Path(path or os.environ.get("BPSRUN_MANIFEST") or "/opt/bps/versions.json")
    return json.loads(path.read_text(encoding="utf-8"))


def bps_env(prefix: Path, base: dict[str, str] | None = None) -> dict[str, str]:
    """Environment for a process of the BPS env at prefix: what `conda activate` would set.
    Without PROJ_DATA, PROJ cannot open its database and BPS writes no GeoTIFF.
    base is the environment it extends (default: os.environ); the names it sets do not depend on it."""
    p = Path(prefix)
    base = os.environ if base is None else base
    ld = os.pathsep.join([str(p / FRAMING_LIBS)] + ([base["LD_LIBRARY_PATH"]] if base.get("LD_LIBRARY_PATH") else []))
    return {**base, "LD_LIBRARY_PATH": ld, "CONDA_PREFIX": str(p),
            "PATH": os.pathsep.join([str(p / "bin"), base.get("PATH", "")]),
            "PROJ_DATA": str(p / "share" / "proj"), "PROJ_NETWORK": "OFF",
            "GDAL_DATA": str(p / "share" / "gdal"), "GDAL_DRIVER_PATH": str(p / "lib" / "gdalplugins"),
            "GEOTIFF_CSV": str(p / "share" / "epsg_csv"), "CPL_ZIP_ENCODING": "UTF-8"}


def render(values: dict) -> str:
    """The L2A_P JobOrder; values["LIST_OF_STA_FILES"] is the list of STA__1S folders."""
    text = (Path(__file__).parent / "templates" / "l2a.xml").read_text(encoding="utf-8")
    files = "".join(f"<File_Name>{escape(p)}</File_Name>" for p in values["LIST_OF_STA_FILES"])
    xml = re.sub(r"{{(\w+)}}", lambda m: files if m[1] == "LIST_OF_STA_FILES" else escape(str(values[m[1]])), text)
    ElementTree.fromstring(xml)
    return xml


_SNIPPET = ("import sys, importlib\n"
            "m, f = sys.argv[1].split(':')\n"
            "getattr(importlib.import_module(m), f)(sys.stdin.read())\n")


def bps_parse(python: Path, xml: str) -> str | None:
    r = subprocess.run([str(python), "-I", "-c", _SNIPPET, PARSER],
                       input=xml, capture_output=True, text=True)
    if r.returncode == 0:
        return None
    lines = r.stderr.strip().splitlines()
    return lines[-1] if lines else f"exit {r.returncode}"


def explain(code: int, log_path: Path) -> str:
    if code in (137, -9):  # what the out-of-memory killer sends
        return "BPS ran out of memory: raise Memory in the service's Descriptor tab."
    errors, last = deque(maxlen=5), deque(maxlen=5)  # BPS's error lines, or else the last lines
    with open(log_path, errors="replace") as f:
        for line in filter(str.strip, f):
            last.append(line.rstrip())
            if "]: [E] " in line:
                errors.append(line.split("]: [E] ", 1)[1].rstrip())
    return "\n".join([f"BPS exited with code {code} (log: {log_path.name})", *(errors or last)])


def run(values: dict, bin_dir: Path, out_dir: Path, scratch: Path) -> str | None:
    """Run the L2A processor on its JobOrder, logging to out_dir/logs. None when it succeeded, else why not."""
    jo, log = out_dir / "joborders" / "L2A.xml", out_dir / "logs" / "L2A.log"
    work = scratch / "tmp"  # BPS's working folder: on the job's storage, not in the container's /tmp
    for d in (jo.parent, log.parent):
        d.mkdir(parents=True, exist_ok=True)
    jo.write_text(render(values), encoding="utf-8")
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    exe = Path(bin_dir) / PROCESSOR
    try:
        with open(log, "wb") as f:
            code = subprocess.run([str(exe), "--working-dir", str(work), str(jo)], stdin=subprocess.DEVNULL,
                                  stdout=f, stderr=subprocess.STDOUT, env=bps_env(exe.parent.parent)).returncode
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return explain(code, log) if code else None


def sample_values(tag: str, products: int = 7) -> dict:
    """A value for every placeholder, for the parser checks."""
    sta = [f"/in/BIO_S1_STA__1S_202604{20 + c:02d}T231610_202604{20 + c:02d}T231630_T_G01_M03_C0{c}_T015_F022_02_"
           f"DS6ZV{c}" for c in range(1, products + 1)]
    return {"VERSION": tag, "CPU_CORES": "4", "RAM_MB": "30720", "BASELINE": "02", "OUTPUT_DIR": "/out",
            "PATH_FNF": "/in/fnf", "PATH_AUX_PP2_2A": "/in/BIO_AUX_PP2_2A", "TYPE_STA1S": "S1_STA__1S",
            "LIST_OF_STA_FILES": sta}
