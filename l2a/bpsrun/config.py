"""The service inputs. SX_STA__1S is a catalogue product: ESA MAAP Processing puts its zip in inDir/<input ID>/.
The others are ID=VALUE lines. Errors never repeat such a value unless it was validated: a token pasted
into the wrong field must not reach the job log."""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from bpsrun.catalogue import parse_id

KEYS = ("BPS_version", "Token")
FILES = ("FSTEP-WPS-INPUT.properties", "WPS-INPUT.properties")


class InputError(Exception):
    """Message is shown to the user as is."""


@dataclass(frozen=True)
class Config:
    sta: str
    product: dict  # parse_id of sta
    sta_zip: Path
    bps_version: str
    token: str = field(repr=False)

    @property
    def baseline(self) -> str:
        return self.product["baseline"]

    def public(self) -> dict:
        p = self.product
        return {"SX_STA__1S": self.sta, "BPS_version": self.bps_version, "Baseline": self.baseline,
                "Global_coverage_id": p["gc"], "Major_cycle": p["mc"], "Track": p["track"], "Frame": p["frame"]}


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


def _find_sta(work: Path) -> tuple[str, dict, Path]:
    """Id, its parts and the zip of the one product in inDir."""
    found = sorted(p for p in (work / "inDir").glob("*/*") if p.is_file() and p.name.upper().startswith("BIO_"))
    if not found:
        raise InputError("No product found in inDir. SX_STA__1S must be an input of type Catalogue product: select "
                         "one L1C product from the catalogue.")
    if len(found) > 1:
        raise InputError(f"Select one SX_STA__1S product, not {len(found)}: {', '.join(p.name for p in found)}.")
    pid = re.sub(r"\.zip$", "", found[0].name, flags=re.IGNORECASE)
    try:
        product = parse_id(pid)
    except ValueError:
        product = None
    if product is None or product["ptype"] != "STA__1S":
        raise InputError("SX_STA__1S must be a Biomass L1C product of type S1_STA__1S, S2_STA__1S or S3_STA__1S, "
                         f"not {found[0].name}.")
    if product["cycle"] == 0:
        raise InputError(f"{pid} is a drift (CDR) product, which is not processed: select a product of a repeat cycle.")
    if product["frame"] is None:
        raise InputError(f"{pid} has no frame number, so no stack can be built around it.")
    return pid, product, found[0]


def load_config(work: Path, installed: list[str]) -> Config:
    values = _read(work)
    if missing := [k for k in KEYS if not values.get(k.lower())]:
        raise InputError(f"Missing input(s): {', '.join(missing)}. Fill them in the service form.")
    version, token = (values[k.lower()] for k in KEYS)
    if version not in installed:
        raise InputError(f"BPS_version is not installed. Choose one of: {', '.join(installed)}.")
    pid, product, archive = _find_sta(work)
    return Config(pid, product, archive, version, token)
