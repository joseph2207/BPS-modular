"""The real BPS reads the L1 JobOrder, with and without DGM (runs in the image, where BPS is installed)."""
import subprocess
from pathlib import Path

from bpsrun import runner

CHECK = ("import sys\n"
         "from bps.l1_processor.core.parsing import parse_l1_job_order\n"
         "print(parse_l1_job_order(sys.stdin.read()).io_products.output.dgm_standard_required)\n")


def test_every_bps_version_skips_dgm_when_the_job_order_leaves_it_out(manifest):
    for version, info in manifest["versions"].items():
        for dgm, expected in (("S3_DGM__1S", "True"), (None, "False")):
            xml = runner.render("L1", runner.sample_values("L1", info["tag"]) | {"TYPE_DGM__1S": dgm})
            r = subprocess.run([str(Path(info["bin"]) / "python"), "-I", "-c", CHECK], input=xml,
                               capture_output=True, text=True)
            assert r.stdout.split()[-1:] == [expected], (version, r.stderr[-800:])
