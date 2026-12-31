"""Frame files written by BPS framing (copied from BPS-L0-to-L2B)."""
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

STATUS_RANK = {"NOMINAL": 0, "MERGED": 1, "PARTIAL": 2, "INCOMPLETE": 3}
_FMT = "%Y-%m-%dT%H:%M:%S.%f"


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


def read_eof(path: Path) -> dict | None:
    """The frame in a CPF_L1VFRA .EOF file written by BPS's framing; None when it is not a usable frame."""
    try:
        d = ET.parse(path).getroot().find("{*}Data_Block")
        t = lambda tag: d.findtext(f"{{*}}{tag}").strip()
        rec = {"frame": int(t("frame_id")), "status": t("frame_status"),
               "start": t("frame_start_time").removeprefix("UTC="), "stop": t("frame_stop_time").removeprefix("UTC="),
               "ops_start": float(t("ops_angle_start")), "file": Path(path).name}
        _utc(rec["start"]), _utc(rec["stop"])
    except (ET.ParseError, OSError, AttributeError, ValueError):
        return None
    return rec if rec["status"] in STATUS_RANK else None


def one_record_per_frame(records: list[dict]) -> dict[tuple[str, int, int], dict]:
    """Per (swath, frame, cycle) the best record: lowest status rank, then longest, then file name."""
    dur = lambda r: (_utc(r["stop"]) - _utc(r["start"])).total_seconds()
    best = {}
    for r in records:
        k = (r["swath"], r["frame"], r["cycle"])
        key = (STATUS_RANK[r["status"]], -dur(r), r["file"])
        if k not in best or key < best[k][0]:
            best[k] = (key, r)
    return {k: v[1] for k, v in best.items()}


def read_valid_time(raw0s: Path) -> tuple[str, str]:
    """The validity of a RAW_0S product (ESA's JOBuilder uses it as the framing time of interest)."""
    for f in sorted(Path(raw0s).glob("*.xml")):
        p = ET.parse(f).getroot().find(".//{*}validTime/{*}TimePeriod")
        if p is not None:
            try:
                return tuple(datetime.fromisoformat(p.findtext(f"{{*}}{k}Position", "").strip()).strftime(_FMT)
                             for k in ("begin", "end"))
            except ValueError as x:
                raise ValueError(f"bad validTime in {f}: {x}") from x
    raise ValueError(f"no validTime in {raw0s}")
