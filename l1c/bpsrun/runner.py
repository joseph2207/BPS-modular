"""The installed BPS versions, the stack JobOrder and how the stack processor is run (from BPS-L0-to-L2B)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree
from xml.sax.saxutils import escape

PROCESSOR = "bps_stack_processor"
PARSER = "bps.stack_processor.interface.external.parsing:parse_stack_job_order"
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
    """The STA_P JobOrder; values["LIST_OF_SCS_FILES"] is the list of SCS__1S folders."""
    text = (Path(__file__).parent / "templates" / "sta.xml").read_text(encoding="utf-8")
    files = "".join(f"<File_Name>{escape(p)}</File_Name>" for p in values["LIST_OF_SCS_FILES"])
    xml = re.sub(r"{{(\w+)}}", lambda m: files if m[1] == "LIST_OF_SCS_FILES" else escape(str(values[m[1]])), text)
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
    """Run the stack processor on its JobOrder, logging to out_dir/logs. None when it succeeded, else why not."""
    jo, log = out_dir / "joborders" / "STA.xml", out_dir / "logs" / "STA.log"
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


def sample_values(tag: str) -> dict:
    """A value for every placeholder, for buildcheck's parser check: a full tomographic stack."""
    scs = []
    for c in range(1, 8):
        start = datetime(2026, 9, 15, 22, 13, 22) + timedelta(days=3 * c)
        scs.append(f"/in/BIO_S1_SCS__1S_{start:%Y%m%dT%H%M%S}_{start + timedelta(seconds=20):%Y%m%dT%H%M%S}"
                   f"_T_G01_M05_C0{c}_T029_F001_01_E2RNT{c}")
    return {"VERSION": tag, "CPU_CORES": "4", "RAM_MB": "56320", "DISK_MB": "56320", "BASELINE": "02",
            "OUTPUT_DIR": "/out", "MISSION_PHASE": "TOMOGRAPHIC", "SWATH": "S1", "PATH_FNF": "/in/fnf",
            "PATH_AUX_PPS": "/in/BIO_AUX_PPS", "TYPE_SCS1S": "S1_SCS__1S", "TYPE_STA__1S": "S1_STA__1S",
            "TYPE_STA__1M": "S1_STA__1M", "LIST_OF_SCS_FILES": scs}
