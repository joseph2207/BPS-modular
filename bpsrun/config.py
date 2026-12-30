"""The service inputs. RAW_0S is a catalogue product: ESA MAAP Processing puts its zip in inDir/<input ID>/.
The others are ID=VALUE lines. Errors never repeat such a value unless it was validated: a token pasted
into the wrong field must not reach the job log."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from bpsrun.catalogue import parse_id
from bpsrun.runner import L1_TYPES

KEYS = ("BPS_version", "Token", "Mission_phase")
PHASES = {"TOMOGRAPHIC": "T", "INTERFEROMETRIC": "I"}
OUTPUTS = {t.replace("__", "_"): t for t in L1_TYPES}  # the desired_output entries: SCS_1S -> SCS__1S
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
    frames: tuple[int, ...]  # empty: every frame
    outputs: tuple[str, ...]  # product types to deliver

    @property
    def baseline(self) -> str:
        return self.raw["baseline"]

    def public(self) -> dict:
        return {"RAW_0S": self.raw_0s, "BPS_version": self.bps_version, "Mission_phase": self.mission_phase,
                "Baseline": self.baseline, "Global_coverage_id": self.raw["gc"], "Frames": list(self.frames) or "all",
                "desired_output": [name for name, t in OUTPUTS.items() if t in self.outputs]}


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


def _frames(text: str) -> tuple[int, ...]:
    """'056-058, F060' -> (56, 57, 58, 60); blank -> () for every frame."""
    found = set()
    for part in filter(None, re.split(r"[,;\s]+", re.sub(r"\s*-\s*", "-", text))):
        m = re.fullmatch(r"F?(\d{1,3})(?:-F?(\d{1,3}))?", part, flags=re.IGNORECASE)
        first, last = (int(m[1]), int(m[2] or m[1])) if m else (0, 0)
        if not 0 < first <= last:
            raise InputError("Frames must be frame numbers or ranges, such as 056,057 or 056-058. Leave it blank "
                             "for all frames.")
        found.update(range(first, last + 1))
    return tuple(sorted(found))


def _outputs(text: str) -> tuple[str, ...]:
    """The product types selected in desired_output (a comma list); every one when nothing is selected."""
    chosen = {re.sub(r"_+", "_", v.strip().upper()) for v in text.split(",") if v.strip()}
    if chosen - set(OUTPUTS):
        raise InputError(f"desired_output can only hold {', '.join(OUTPUTS)}.")
    return tuple(t for name, t in OUTPUTS.items() if not chosen or name in chosen)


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
    frames, outputs = _frames(values.get("frames", "")), _outputs(values.get("desired_output", ""))
    pid, raw, archive = _find_raw_0s(work)
    if PHASES[phase] != raw["phase"]:
        real = next(k for k, v in PHASES.items() if v == raw["phase"])
        raise InputError(f"Mission_phase is {phase}, but {pid} is a {real} product.")
    return Config(pid, raw, archive, version, token, phase, frames, outputs)
