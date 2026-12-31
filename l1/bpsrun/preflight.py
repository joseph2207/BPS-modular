"""Memory, CPUs and the resource folders of the job (from BPS-L0-to-L2B)."""
import math
import os
from pathlib import Path

RESOURCES = ("DEM", "GMF", "IRI")  # not catalogue products: they must already be in the work folder
MIN_GB = 20


class PreflightError(Exception):
    pass


def resources(work: Path) -> dict[str, Path]:
    """DEM, GMF and IRI in the work folder, in upper or lower case."""
    return {p.name.upper(): p for p in work.iterdir() if p.is_dir() and p.name.upper() in RESOURCES}


def check_memory(gb: float) -> None:
    if gb < MIN_GB * 0.95:  # a container sees a little less than it is given
        raise PreflightError(f"The job has only {gb:.1f} GB of memory; BPS needs at least {MIN_GB} GB. "
                             "Raise Memory in the service's Descriptor tab.")


def _read(path):
    try:
        return Path(path).read_text().strip()
    except OSError:
        return None


def memory_gb(root=Path("/")):
    root = Path(root)
    total = None
    meminfo = _read(root / "proc/meminfo")
    for line in (meminfo or "").splitlines():
        if line.startswith("MemTotal:"):
            total = int(line.split()[1]) * 1024
    limits = [total] if total else []
    for f in ("sys/fs/cgroup/memory.max", "sys/fs/cgroup/memory/memory.limit_in_bytes"):
        v = _read(root / f)
        if v and v.isdigit():
            n = int(v)
            # v1 reports a huge number when unlimited
            if total is None or n <= total:
                limits.append(n)
    if not limits:
        raise PreflightError("Cannot determine available memory")
    return min(limits) / 2**30


def cpus(root=Path("/")):
    n = len(os.sched_getaffinity(0))
    v = _read(Path(root) / "sys/fs/cgroup/cpu.max")
    if v:
        quota, period = v.split()[:2]
        if quota != "max":
            n = min(n, math.ceil(int(quota) / int(period)))
    return max(1, n)
