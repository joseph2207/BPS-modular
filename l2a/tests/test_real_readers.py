"""The real BPS finds the forest mask, reads our JobOrder and names the primary image as we read it (runs in the
image)."""
import subprocess
from pathlib import Path

from bpsrun import auxread, l2a, runner

# the function of the L2A processor that looks for the primary image in every input
BPS_READS = ("import sys; from pathlib import Path; "
             "from bps.l2a_processor.commands import fast_read_mission_phase_id as phase; "
             "print(phase((Path(sys.argv[1]),)))")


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


def test_every_bps_version_reads_a_job_order_of_any_stack_size(manifest):
    for version, info in manifest["versions"].items():
        python = Path(info["bin"]) / "python"
        for n in (2, 3, 7):
            assert runner.bps_parse(python, runner.render(runner.sample_values(info["tag"], n))) is None, (version, n)


def test_every_bps_version_reads_the_primary_image_where_we_do(manifest, tmp_path):
    product = tmp_path / "BIO_S1_STA__1S_20260426T231610_20260426T231630_T_G01_M03_C02_T015_F022_02_DS6ZVP"
    annot = product / "annotation_coregistered" / f"{product.name[:-10].lower()}_annot.xml"
    annot.parent.mkdir(parents=True)
    annot.write_text("<mainAnnotation><acquisitionInformation><missionPhaseID>TOM</missionPhaseID>"
                     "</acquisitionInformation><staCoregistrationParameters><primaryImage>P</primaryImage>"
                     "<secondaryImage>P</secondaryImage></staCoregistrationParameters></mainAnnotation>")
    assert l2a.primary_image(product) == "P"
    for version, info in manifest["versions"].items():
        python = Path(info["bin"]) / "python"
        r = subprocess.run([str(python), "-I", "-c", BPS_READS, str(product)], capture_output=True, text=True,
                           env=runner.bps_env(python.parent.parent))
        assert r.stdout.split()[-1:] == ["TOM"], (version, r.stderr[-300:])
