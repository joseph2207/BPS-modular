"""The real BPS finds the forest mask and reads a full interferometric stack's JobOrder (runs in the image)."""
from pathlib import Path

from bpsrun import auxread, runner


def test_every_bps_version_finds_an_fnf_product_and_no_mask_in_an_empty_folder(manifest, tmp_path):
    empty, full = tmp_path / "empty", tmp_path / "full"
    mask = full / "BIO_AUX_FNF_20200101T000000_20301231T000000_01_ABCDEF" / "data" / "fnf.tif"
    mask.parent.mkdir(parents=True)
    mask.write_bytes(b"x")
    empty.mkdir()
    for version, info in manifest["versions"].items():
        python = Path(info["bin"]) / "python"
        assert auxread.read_aux(python, "FNF", full)["ok"], version
        assert not auxread.read_aux(python, "FNF", empty)["ok"], version


def test_every_bps_version_reads_an_interferometric_job_order(manifest):
    for version, info in manifest["versions"].items():
        values = runner.sample_values(info["tag"])
        values |= {"MISSION_PHASE": "INTERFEROMETRIC", "LIST_OF_SCS_FILES": values["LIST_OF_SCS_FILES"][:3]}
        assert runner.bps_parse(Path(info["bin"]) / "python", runner.render(values)) is None, version
