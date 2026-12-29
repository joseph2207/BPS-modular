import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


@pytest.fixture
def manifest() -> dict:
    """The image's installed BPS versions; tests that need real BPS run only there."""
    from bpsrun.runner import load_manifest
    try:
        return load_manifest()
    except FileNotFoundError:
        pytest.skip("no BPS manifest (set BPSRUN_MANIFEST)")
