"""The service inputs. RAW_0S is a catalogue product: ESA MAAP Processing puts its zip in inDir/<input ID>/.
The others are ID=VALUE lines. Errors never repeat such a value unless it was validated: a token pasted
into the wrong field must not reach the job log."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from bpsrun.catalogue import parse_id

KEYS = ("BPS_version", "Token", "Mission_phase")
PHASES = {"TOMOGRAPHIC": "T", "INTERFEROMETRIC": "I"}
FILES = ("FSTEP-WPS-INPUT.properties", "WPS-INPUT.properties")


class InputError(Exception):
    """Message is shown to the user as is."""


@dataclass(frozen=True)
class Config:
    raw_0s: str
    raw: dict  # parse_id of raw_0s
    raw_zip: Path
    bps_version: str
    token: str = field(repr=False)
    mission_phase: str

    @property
    def baseline(self) -> str:
        return self.raw["baseline"]

    def public(self) -> dict:
        return {"RAW_0S": self.raw_0s, "BPS_version": self.bps_version, "Mission_phase": self.mission_phase,
                "Baseline": self.baseline, "Global_coverage_id": self.raw["gc"]}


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


def _find_raw_0s(work: Path) -> tuple[str, dict, Path]:
    """Id, its parts and the zip of the one product in inDir."""
    found = sorted(p for p in (work / "inDir").glob("*/*") if p.is_file() and p.name.upper().startswith("BIO_"))
    if not found:
        raise InputError("No product found in inDir. RAW_0S must be an input of type Catalogue product: select one "
                         "Level 0 product from the catalogue.")
    if len(found) > 1:
        raise InputError(f"Select one RAW_0S product, not {len(found)}: {', '.join(p.name for p in found)}.")
    pid = re.sub(r"\.zip$", "", found[0].name, flags=re.IGNORECASE)
    try:
        raw = parse_id(pid)
    except ValueError:
        raw = None
    if raw is None or raw["ptype"] != "RAW__0S":
        raise InputError("RAW_0S must be a Biomass Level 0 product of type S1_RAW__0S, S2_RAW__0S or S3_RAW__0S, "
                         f"not {found[0].name}.")
    return pid, raw, found[0]


def load_config(work: Path, installed: list[str]) -> Config:
    values = _read(work)
    if missing := [k for k in KEYS if not values.get(k.lower())]:
        raise InputError(f"Missing input(s): {', '.join(missing)}. Fill them in the service form.")
    version, token, phase = (values[k.lower()] for k in KEYS)
    if version not in installed:
        raise InputError(f"BPS_version is not installed. Choose one of: {', '.join(installed)}.")
    phase = phase.upper()
    if phase not in PHASES:
        raise InputError("Mission_phase must be TOMOGRAPHIC or INTERFEROMETRIC.")
    pid, raw, archive = _find_raw_0s(work)
    if PHASES[phase] != raw["phase"]:
        real = next(k for k, v in PHASES.items() if v == raw["phase"])
        raise InputError(f"Mission_phase is {phase}, but {pid} is a {real} product.")
    return Config(pid, raw, archive, version, token, phase)
