"""The L2A job against a fake MAAP (token, catalogue, downloads) and a stand-in L2A processor."""
import io
import json
import sys
import threading
import xml.etree.ElementTree as ET
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from bpscommon import download
from bpsrun import __main__, preflight

SECRET = "offline-secret-token"
PRIMARY = "BIO_S1_SCS__1S_20260426T231610_20260426T231630_T_G01_M03_C02_T015_F022_02_AAAAAA"
ALL = "FP_FD__L2A FP_FH__L2A FP_GN__L2A"


def sta(cycle, day, gen, phase="T", gc="01", baseline="02"):
    return f"BIO_S1_STA__1S_2026{day}T231610_2026{day}T231630_{phase}_G{gc}_M03_{cycle}_T015_F022_{baseline}_{gen}"


SELECTED = sta("C02", "0426", "DS6ZVP")  # the owner's example
C01 = sta("C01", "0423", "DS1AAA")
LATER = [sta(f"C0{c}", f"05{c:02d}", f"DSAAA{c}") for c in range(3, 8)]
NEWER_SELECTED = sta("C02", "0426", "DZZZZZ")
OLDER_C05 = sta("C05", "0505", "D00000")
NOISE = [NEWER_SELECTED, sta("C04", "0504", "E1AAAA", baseline="01"), sta("C04", "0504", "E1BBBB", phase="I"),
         sta("C04", "0504", "E1CCCC", gc="02"), sta("CDR", "0504", "E1DDDD"), "BIO_something_else"]
PP2_OLD = "BIO_AUX_PP2_2A_20250522T000000_20361231T235959_02_DQ9IXD"
PP2_NEW = "BIO_AUX_PP2_2A_20250522T000000_20361231T235959_02_E1DPMG"
CATALOGUE = {"S1_STA__1S": [SELECTED, OLDER_C05, C01, *LATER, *NOISE], "AUX_PP2_2A": [PP2_OLD, PP2_NEW]}

# the stand-in BPS env: `python` answers for auxread, the processor writes BPS-named outputs
PYTHON = """import json, os, sys
kind, product = sys.argv[3], sys.argv[4]
if os.environ.get("STUB_UNREADABLE", "no-such-id") in (product.rsplit("/", 1)[-1], kind):
    print(json.dumps({"ok": False, "error": "bad schema"}))
else:
    print(json.dumps({"ok": True}))
"""
L2A = """import os, sys, xml.etree.ElementTree as ET
from pathlib import Path
jo = ET.parse(sys.argv[-1])
if os.environ.get("STUB_FAIL"):
    print("x [1]: [E] boom in L2A")
    sys.exit(128)
out = Path(jo.findtext(".//Output/File_Dir"))
for t in os.environ.get("STUB_TYPES", "FP_FD__L2A FP_FH__L2A FP_GN__L2A").split():
    (out / f"BIO_{t}_x").mkdir()
    (out / f"BIO_{t}_x" / "data").write_text("x")
"""


def zipped(pid, primary=PRIMARY):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"{pid}/measurement/data", "x")
        if primary:
            z.writestr(f"{pid}/annotation_coregistered/{pid[:-10].lower()}_annot.xml",
                       f"<a><staCoregistrationParameters><primaryImage>{primary}</primaryImage>"
                       "</staCoregistrationParameters></a>")
    return buf.getvalue()


class Fake(BaseHTTPRequestHandler):
    catalogue, primary, downloads, queries, broken = {}, {}, [], [], set()

    def log_message(self, *a):
        pass

    def send(self, body, kind="application/json", status=200):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        self.send(b'{"access_token": "a", "expires_in": 3600}')

    def do_GET(self):
        url = urlparse(self.path)
        if url.path.startswith("/dl/"):
            pid = url.path[4:]
            self.downloads.append(pid)
            if pid in self.broken:
                return self.send(b"gone", "text/plain", 404)
            return self.send(zipped(pid, self.primary.get(pid, PRIMARY)), "application/zip")
        q = parse_qs(url.query)
        cql = q["filter"][0]
        self.queries.append((q["collections"][0], cql))
        base = f"http://{self.headers['Host']}"
        items = [{"id": i, "properties": {}, "assets": {"product": {"href": f"{base}/dl/{i}"}}}
                 for i in self.catalogue.get(cql.split("'")[1], [])]
        self.send(json.dumps({"features": items}).encode())


@pytest.fixture
def job(tmp_path, monkeypatch):
    """A work folder as Intellect fills it; job(**properties) runs it and returns the report."""
    Fake.catalogue, Fake.primary, Fake.downloads, Fake.queries, Fake.broken = dict(CATALOGUE), {}, [], [], set()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    bin_dir, work = tmp_path / "env" / "bin", tmp_path / "work"
    bin_dir.mkdir(parents=True)
    for name, code in (("python", PYTHON), ("bps_l2a_processor", L2A)):
        (bin_dir / name).write_text(f"#!{sys.executable}\n{code}")
        (bin_dir / name).chmod(0o755)
    for d in ("fnf", "inDir/SX_STA__1S"):
        (work / d).mkdir(parents=True)
    manifest = tmp_path / "versions.json"
    manifest.write_text(json.dumps({"versions": {"4.5.0": {"tag": "04.50", "bin": str(bin_dir)}}}))
    for k, v in (("BPSRUN_STAC_URL", url), ("BPSRUN_IAM_URL", url), ("BPSRUN_MANIFEST", manifest), ("WORK_DIR", work)):
        monkeypatch.setenv(k, str(v))
    monkeypatch.setattr(preflight, "memory_gb", lambda: 64.0)
    monkeypatch.setattr(download, "BACKOFF", 0)

    def run(selected=SELECTED, **over):
        (work / "inDir" / "SX_STA__1S" / f"{selected}.ZIP").write_bytes(
            zipped(selected, Fake.primary.get(selected, PRIMARY)))
        inputs = {"BPS_version": "4.5.0", "Token": SECRET} | over
        (work / "FSTEP-WPS-INPUT.properties").write_text("".join(f'{k}="{v}"\n' for k, v in inputs.items()))
        assert __main__.main(["l2a"]) == 0  # always: Intellect saves outputs only then
        report = json.loads((work / "outDir" / "run_report.json").read_text())
        [zip_report] = (work / "outDir" / "report").glob("*.zip")
        assert zip_report.name.startswith(f"BPS_L2A_report_{report['status'].upper()}_")
        return report

    run.work, run.out = work, work / "outDir"
    yield run
    server.shutdown()


def products(job):
    """Top-level names in the products zip."""
    [z] = (job.out / "products").glob("BPS_L2A_products_*.zip")
    return sorted({n.split("/")[0] for n in zipfile.ZipFile(z).namelist()})


def test_the_seven_repeat_cycles_give_one_l2a(job):
    report = job()
    assert report["status"] == "success", report["error"]
    used = report["inputs_used"]
    assert used == {"SX_STA__1S": SELECTED, "L1C": [C01, SELECTED, *LATER], "AUX_PP2_2A": PP2_NEW}
    jo = ET.parse(job.out / "joborders" / "L2A.xml")
    assert [Path(e.text).name for e in jo.iter("File_Name") if "BIO_FP" not in e.text] == [*used["L1C"], PP2_NEW]
    assert "FP_FD__L2A" not in [e.text for e in jo.iter("Input_ID")]  # no previous FD
    assert products(job) == [f"BIO_{t}_x" for t in ALL.split()]
    assert Fake.queries[0] == ("BiomassLevel1c,BiomassLevel1cIOC",
                               "product:type='S1_STA__1S' and eofeos:global_coverage_id=1 and "
                               "eofeos:major_cycle_id=3 and track=15 and frame=22")
    assert SECRET not in (job.out / "run.log").read_text() + json.dumps(report)


def test_two_products_are_enough(job):
    Fake.catalogue["S1_STA__1S"] = [SELECTED, C01]
    report = job()
    assert report["status"] == "success", report["error"]
    assert report["inputs_used"]["L1C"] == [C01, SELECTED]


def test_one_product_is_not_enough(job):
    Fake.catalogue["S1_STA__1S"] = [SELECTED, *NOISE]
    report = job()
    assert "1 L1C product(s)" in report["error"] and "C02" in report["error"] and "at least 2" in report["error"]
    assert Fake.downloads == [] and products(job) == ["NO_PRODUCTS.txt"]


def test_different_primary_images_stop_the_job_before_bps(job):
    Fake.primary[LATER[0]] = "OTHER_PRIMARY"
    error = job()["error"]
    for part in (SELECTED, PRIMARY, LATER[0], "OTHER_PRIMARY", NEWER_SELECTED):
        assert part in error
    assert not (job.out / "joborders").exists()
    assert LATER[1] not in Fake.downloads  # nothing more is downloaded once one differs


def test_no_hint_when_the_selected_product_is_the_newest(job):
    Fake.catalogue["S1_STA__1S"] = [SELECTED, C01]
    Fake.primary[C01] = "OTHER_PRIMARY"
    assert "newer version" not in job()["error"]


def test_an_l1c_that_names_no_primary_image_stops_the_job(job):
    Fake.primary[C01] = None
    assert f"{C01} does not say" in job()["error"]


@pytest.mark.parametrize("phase, types, missing", [
    ("T", "FP_FH__L2A FP_GN__L2A", None),  # FD is not expected of a tomographic stack
    ("T", "FP_GN__L2A", "FP_FH__L2A"),
    ("I", "FP_FH__L2A FP_GN__L2A", "FP_FD__L2A"),
])
def test_each_expected_product_must_be_there_and_the_others_are_kept(job, monkeypatch, phase, types, missing):
    selected = sta("C01", "0423", "DS1AAA", phase=phase)
    Fake.catalogue["S1_STA__1S"] = [selected, sta("C02", "0426", "DS2AAA", phase=phase)]
    monkeypatch.setenv("STUB_TYPES", types)
    report = job(selected=selected)
    assert report["status"] == ("failed" if missing else "success")
    assert missing is None or f"without {missing}" in report["error"]
    assert products(job) == [f"BIO_{t}_x" for t in types.split()]


@pytest.mark.parametrize("env, value, message", [
    ("STUB_TYPES", "", "too little forest"),
    ("STUB_FAIL", "1", "boom in L2A"),
])
def test_bps_without_output_is_a_failed_job(job, monkeypatch, env, value, message):
    monkeypatch.setenv(env, value)
    assert message in job()["error"]
    assert products(job) == ["NO_PRODUCTS.txt"]


def test_an_aux_file_this_bps_cannot_read_is_skipped(job, monkeypatch):
    monkeypatch.setenv("STUB_UNREADABLE", PP2_NEW)
    report = job()
    assert report["inputs_used"]["AUX_PP2_2A"] == PP2_OLD
    assert report["skipped_aux"] == [{"id": PP2_NEW, "reason": "bad schema"}]


@pytest.mark.parametrize("env, value, message", [
    ("STUB_UNREADABLE", "AUX_PP2_2A", "no AUX_PP2_2A file in the catalogue that BPS 4.5.0 can read"),
    ("STUB_UNREADABLE", "FNF", "finds no FNF product"),
])
def test_unreadable_resources_stop_the_job(job, monkeypatch, env, value, message):
    monkeypatch.setenv(env, value)
    assert message in job()["error"]


@pytest.mark.parametrize("pid, message", [
    (SELECTED.replace("STA__1S", "SCS__1S"), "S1_STA__1S, S2_STA__1S or S3_STA__1S"),
    (sta("CDR", "0426", "DS6ZVP"), "drift"),
])
def test_wrong_input_product(job, pid, message):
    assert message in job(selected=pid)["error"]


def test_unknown_bps_version(job):
    assert "Choose one of: 4.5.0" in job(BPS_version="9.9.9")["error"]


def test_no_fnf_folder(job):
    (job.work / "fnf").rmdir()
    assert "FNF folder not found" in job()["error"]


def test_too_little_memory_stops_before_any_download(job, monkeypatch):
    monkeypatch.setattr(preflight, "memory_gb", lambda: 16.0)
    assert "at least 20 GB" in job()["error"]
    assert Fake.downloads == []


def test_a_failed_download_fails_the_job(job):
    Fake.broken = {C01}
    assert "Download failed" in job()["error"]
    assert not (job.out / "joborders").exists()


def test_the_forest_mask_is_checked_before_the_memory(job, monkeypatch):
    """The image's start-up run in CI has an empty mask folder and a runner smaller than BPS needs."""
    monkeypatch.setattr(preflight, "memory_gb", lambda: 16.0)
    monkeypatch.setenv("STUB_UNREADABLE", "FNF")
    assert "finds no FNF product" in job()["error"]
