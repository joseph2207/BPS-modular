"""The installed BPS versions, their JobOrders and how a processor is run (from BPS-L0-to-L2B)."""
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

PROCESSORS = {"L1F": "bps_l1_framing_processor", "L1": "bps_l1_processor"}
PARSERS = {"L1F": "bps.l1_framing_processor.core.parsing:parse_l1_job_order",
           "L1": "bps.l1_processor.core.parsing:parse_l1_job_order"}
L1_TYPES = ("SCS__1S", "SCS__1M", "DGM__1S")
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


def cfg_files_block(paths: dict[str, str | None]) -> str:
    """One <Cfg_File> per config file that has a path (None = this run does not need it)."""
    return "".join(f"<Cfg_File><Cfg_ID>{escape(i)}</Cfg_ID><Cfg_File_Name>{escape(p)}</Cfg_File_Name></Cfg_File>"
                   for i, p in paths.items() if p is not None)


def aux_tec_block(paths: list[str]) -> str:
    if not paths:
        return ""
    return ("<Input><Input_ID>AUX_TEC___</Input_ID><Alternative_ID>0001</Alternative_ID>"
            "<List_of_Selected_Inputs><Selected_Input><File_Type>AUX_TEC___</File_Type>"
            "<List_of_File_Names>" + "".join(f"<File_Name>{escape(p)}</File_Name>" for p in paths)
            + "</List_of_File_Names></Selected_Input></List_of_Selected_Inputs></Input>")


def render(kind: str, values: dict) -> str:
    text = (Path(__file__).parent / "templates" / f"{kind.lower()}.xml").read_text(encoding="utf-8")
    if kind == "L1" and not values["TYPE_DGM__1S"]:  # an output that is not listed is not computed by BPS
        text = re.sub(r"\s*<Output>\s*<File_Type>\{\{TYPE_DGM__1S\}\}.*?</Output>", "", text, flags=re.S)
    # the two blocks are XML already; everything else is text
    xml = re.sub(r"{{(\w+)}}", lambda m: values[m[1]] if m[1] in ("CFG_FILES", "AUX_TEC_INPUT")
                 else escape(str(values[m[1]])), text)
    ElementTree.fromstring(xml)
    return xml


_SNIPPET = ("import sys, importlib\n"
            "m, f = sys.argv[1].split(':')\n"
            "getattr(importlib.import_module(m), f)(sys.stdin.read())\n")


def bps_parse(python: Path, kind: str, xml: str) -> str | None:
    r = subprocess.run([str(python), "-I", "-c", _SNIPPET, PARSERS[kind]],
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


def run(kind: str, name: str, values: dict, bin_dir: Path, out_dir: Path, scratch: Path) -> str | None:
    """Run one processor on its JobOrder, logging to out_dir/logs. None when it succeeded, else why not."""
    jo, log = out_dir / "joborders" / f"{name}.xml", out_dir / "logs" / f"{name}.log"
    work = scratch / "tmp" / name  # BPS's working folder: on the job's storage, not in the container's /tmp
    for d in (jo.parent, log.parent):
        d.mkdir(parents=True, exist_ok=True)
    jo.write_text(render(kind, values), encoding="utf-8")
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    exe = Path(bin_dir) / PROCESSORS[kind]
    try:
        with open(log, "wb") as f:
            code = subprocess.run([str(exe), "--working-dir", str(work), str(jo)], stdin=subprocess.DEVNULL,
                                  stdout=f, stderr=subprocess.STDOUT, env=bps_env(exe.parent.parent)).returncode
    finally:
        shutil.rmtree(work, ignore_errors=True)
    return explain(code, log) if code else None


def sample_values(kind: str, tag: str) -> dict:
    """A value for every placeholder of kind, for buildcheck's parser check."""
    raw = "/in/BIO_S3_RAW__0{}_20261027T235642_20261027T235836_I_G01_M01_C01_T001_F001_01_AAAAAA"
    v = {"VERSION": tag, "CPU_CORES": "4", "RAM_MB": "30720", "BASELINE": "02", "OUTPUT_DIR": "/out",
         "START_TIME": "2026-10-27T23:56:42.000000", "STOP_TIME": "2026-10-27T23:58:36.000000",
         "TYPE_RAW0S": "S3_RAW__0S", "TYPE_RAW0M": "S3_RAW__0M", "PATH_RAW0S": raw.format("S"),
         "PATH_RAW0M": raw.format("M"), "PATH_AUX_ORB": "/in/BIO_AUX_ORB"}
    if kind == "L1":
        v |= {"FRAME_ID": "016", "FRAME_STATUS": "NOMINAL", "PATH_AUX_ATT": "/in/BIO_AUX_ATT",
              "PATH_AUX_INS": "/in/BIO_AUX_INS", "PATH_AUX_PP1": "/in/BIO_AUX_PP1",
              "CFG_FILES": cfg_files_block({n: f"/res/{n.lower()}" for n in ("DEM", "GMF", "IRI")}),
              "AUX_TEC_INPUT": aux_tec_block(["/in/BIO_AUX_TEC_1", "/in/BIO_AUX_TEC_2"]),
              **{f"TYPE_{t}": f"S3_{t}" for t in L1_TYPES}}
    return v
