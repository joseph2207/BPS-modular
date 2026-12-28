"""The service inputs (ID=VALUE lines written by ESA MAAP Processing). Errors never repeat a value
that was not validated: a token pasted into the wrong field must not reach the job log."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from bpsrun.catalogue import parse_id

KEYS = ("RAW_0S", "BPS_version", "Token", "Mission_phase", "Global_coverage_id", "Baseline")
PHASES = {"TOMOGRAPHIC": "T", "INTERFEROMETRIC": "I"}
FILES = ("FSTEP-WPS-INPUT.properties", "WPS-INPUT.properties")


class InputError(Exception):
    """Message is shown to the user as is."""


@dataclass(frozen=True)
class Config:
    raw_0s: str
    raw: dict  # parse_id of raw_0s
    bps_version: str
    token: str = field(repr=False)
    mission_phase: str
    global_coverage_id: int
    baseline: str

    def public(self) -> dict:
        return {"RAW_0S": self.raw_0s, "BPS_version": self.bps_version, "Mission_phase": self.mission_phase,
                "Global_coverage_id": self.global_coverage_id, "Baseline": self.baseline}


def _read(work: Path) -> dict[str, str]:
    path = next((work / n for n in FILES if (work / n).is_file()), None)
    if path is None:
        raise InputError(f"No input file found: {' or '.join(FILES)} in {work}.")
    out = {}
    for line in path.read_text(encoding="utf-8-sig", errors="replace").splitlines():
        key, sep, val = line.strip().partition("=")
        if sep and not key.startswith(("#", "!")):
            val = val.strip()
            if len(val) > 1 and val[0] == val[-1] and val[0] in "\"'":
                val = val[1:-1]
            out[key.strip().lower()] = val
    return out


def load_config(work: Path, installed: list[str]) -> Config:
    values = _read(work)
    if missing := [k for k in KEYS if not values.get(k.lower())]:
        raise InputError(f"Missing input(s): {', '.join(missing)}. Fill them in the service form.")
    pid, version, token, phase, coverage, baseline = (values[k.lower()] for k in KEYS)

    try:
        raw = parse_id(pid)
    except ValueError:
        raw = None
    if raw is None or raw["ptype"] != "RAW__0S":
        raise InputError("RAW_0S must be the ID of a Biomass Level 0 product of type S1_RAW__0S, S2_RAW__0S "
                         "or S3_RAW__0S, such as BIO_S1_RAW__0S_20261216T004802_20261216T004918_T_G01_M06_C07_"
                         "T001_F013_01_E2IC78.")
    if version not in installed:
        raise InputError(f"BPS_version is not installed. Choose one of: {', '.join(installed)}.")
    phase = phase.upper()
    if phase not in PHASES:
        raise InputError("Mission_phase must be TOMOGRAPHIC or INTERFEROMETRIC.")
    if PHASES[phase] != raw["phase"]:
        real = next(k for k, v in PHASES.items() if v == raw["phase"])
        raise InputError(f"Mission_phase is {phase}, but {pid} is a {real} product.")
    if not coverage.isdigit() or int(coverage) != raw["gc"]:
        raise InputError(f"Global_coverage_id does not match {pid}, which belongs to global coverage {raw['gc']}.")
    if not (baseline.isdigit() and 0 < int(baseline) < 100):
        raise InputError("Baseline must be a number from 1 to 99, such as 02.")
    return Config(pid, raw, version, token, phase, int(coverage), f"{int(baseline):02d}")
