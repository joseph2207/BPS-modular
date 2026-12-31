import json
import os
from pathlib import Path

import pytest


@pytest.fixture
def manifest() -> dict:
    """The image's installed BPS versions; tests that need real BPS run only there."""
    path = Path(os.environ.get("BPSRUN_MANIFEST") or "/opt/bps/versions.json")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        pytest.skip("no BPS manifest (set BPSRUN_MANIFEST)")
