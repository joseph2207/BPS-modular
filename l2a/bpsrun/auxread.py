"""Read AUX_PP2_2A and the FNF folder with a BPS version's own code.
Two sides in one file: the orchestrator imports read_aux, which runs this file as a script with that
version's python (-I: only the standard library and `bps` are importable there)."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path


def read_aux(python: Path, kind: str, product: Path) -> dict:
    """Run this file under python (a BPS env's) and return its JSON answer."""
    from bpsrun import runner  # orchestrator side only
    p = subprocess.run([str(python), "-I", str(Path(__file__).resolve()), kind, str(product)], capture_output=True,
                       text=True, stdin=subprocess.DEVNULL, env=runner.bps_env(Path(python).parent.parent))
    try:
        return json.loads(p.stdout.strip().splitlines()[-1])
    except (IndexError, ValueError):
        err = [ln for ln in p.stderr.strip().splitlines() if ln.strip()]
        return {"ok": False, "error": err[-1] if err else f"exit {p.returncode} without output"}


def _read_pp2(product: Path) -> dict:
    # the calls the L2A processor makes
    from bps.common.common import retrieve_aux_product_data_single_content
    from bps.l2a_processor.core.parsing import parse_aux_pp2_2a
    from bps.l2a_processor.processor_interface.xsd_validation import validate_aux_pp2_2a
    f = retrieve_aux_product_data_single_content(product)
    validate_aux_pp2_2a(f)
    parse_aux_pp2_2a(f.read_text())
    return {"ok": True}


def _read_fnf(folder: Path) -> dict:
    from bps.common.fnf_utils import retrieve_fnf_content
    fnf = retrieve_fnf_content(folder)
    return {"ok": True} if fnf else {"ok": False, "error": f"BPS finds no FNF product in {folder}"}


def main(argv: list[str]) -> None:
    kind, product = argv[0], Path(argv[1])
    try:
        out = _read_fnf(product) if kind == "FNF" else _read_pp2(product)
    except ImportError as e:  # this version has no such reader
        out = {"ok": False, "import_error": f"{type(e).__name__}: {e}"}
    except Exception as e:  # BPS refuses the file: say why, never crash
        out = {"ok": False, "error": f"{type(e).__name__}: {e}"}
    print(json.dumps(out))


if __name__ == "__main__":
    main(sys.argv[1:])
