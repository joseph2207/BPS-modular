"""The L1C job against a fake MAAP (token, catalogue, downloads) and a stand-in stack processor."""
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

from bpsrun import __main__, preflight

SECRET = "offline-secret-token"


def scs(cycle, day, gen, phase="T", gc="01", baseline="02"):
    return (f"BIO_S1_SCS__1S_2026{day}T004732_2026{day}T004752_{phase}_G{gc}_M06_{cycle}"
            f"_T001_F059_{baseline}_{gen}")


SELECTED = scs("C07", "1216", "E2IY8U")
# as the MAAP catalogue has them (checked 2026-12-30): no C04
OTHERS = [scs("C01", "1128", "E1LMFE"), scs("C02", "1201", "E1R6RZ"), scs("C03", "1204", "E1WRQU"),
          scs("C05", "1210", "E27VS9"), scs("C06", "1213", "E2DFI2")]
OLDER_C05 = scs("C05", "1210", "E00000")
NOISE = [scs("C07", "1216", "E9ZZZZ"),  # newer than the selected product: the selected one is still used
         scs("C04", "1207", "E1AAAA", baseline="01"), scs("C04", "1207", "E1BBBB", phase="I"),
         scs("C04", "1207", "E1CCCC", gc="02"), scs("CDR", "1207", "E1DDDD"), "BIO_something_else"]
PPS_OLD = "BIO_AUX_PPS____20250522T000000_20361231T235959_02_DQ9IXD"
PPS_NEW = "BIO_AUX_PPS____20250522T000000_20361231T235959_02_E1DPMG"
CATALOGUE = {"S1_SCS__1S": [SELECTED, OLDER_C05, *OTHERS, *NOISE], "AUX_PPS___": [PPS_OLD, PPS_NEW]}

# the stand-in BPS env: `python` answers for auxread, the stack processor writes BPS-named outputs
PYTHON = """import json, os, sys
kind, product = sys.argv[3], sys.argv[4]
if os.environ.get("STUB_UNREADABLE", "no-such-id") in (product.rsplit("/", 1)[-1], kind):
    print(json.dumps({"ok": False, "error": "bad schema"}))
else:
    print(json.dumps({"ok": True, "azf": True, "azf32": False, "skp": True, "skp32": False}))
"""
STA = """import os, sys, xml.etree.ElementTree as ET
from pathlib import Path
jo = ET.parse(sys.argv[-1])
if os.environ.get("STUB_FAIL"):
    print("x [1]: [E] boom in stacking")
    sys.exit(128)
if os.environ.get("STUB_NO_FNF"):
    print("x [1]: [W] Could not retrieve any FNF mask from somewhere")
names = [Path(e.text).name for e in jo.iter("File_Name") if "_SCS__1S_" in e.text]
stacked = [n.replace("_SCS__1S_", "_STA__1S_") for n in names]
if os.environ.get("STUB_SHORT"):
    stacked = stacked[1:]
if not os.environ.get("STUB_NO_MASK"):
    stacked.append(names[0].replace("_SCS__1S_", "_STA__1M_"))
out = Path(jo.findtext(".//Output/File_Dir"))
for n in stacked:
    (out / n).mkdir()
    (out / n / "data").write_text("x")
"""


def zipped(pid):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"{pid}/annotation/a.xml", "<a/>")
    return buf.getvalue()


class Fake(BaseHTTPRequestHandler):
    catalogue, downloads, queries, broken = {}, [], [], set()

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
            return self.send(zipped(pid), "application/zip")
        q = parse_qs(url.query)
        cql = q["filter"][0]
        self.queries.append((q["collections"][0], cql))
        base = f"http://{self.headers['Host']}"
        # like the MAAP catalogue for L1A: no file:size
        items = [{"id": i, "properties": {}, "assets": {"product": {"href": f"{base}/dl/{i}"}}}
                 for i in self.catalogue.get(cql.split("'")[1], [])]
        self.send(json.dumps({"features": items}).encode())


@pytest.fixture
def job(tmp_path, monkeypatch):
    """A work folder as Intellect fills it; job(**properties) runs it and returns (exit code, report)."""
    Fake.catalogue, Fake.downloads, Fake.queries, Fake.broken = dict(CATALOGUE), [], [], set()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    bin_dir, work = tmp_path / "env" / "bin", tmp_path / "work"
    bin_dir.mkdir(parents=True)
    for name, code in (("python", PYTHON), ("bps_stack_processor", STA)):
        (bin_dir / name).write_text(f"#!{sys.executable}\n{code}")
        (bin_dir / name).chmod(0o755)
    for d in ("fnf", "inDir/SX_SCS"):
        (work / d).mkdir(parents=True)
    (work / "inDir" / "SX_SCS" / f"{SELECTED}.ZIP").write_bytes(zipped(SELECTED))
    manifest = tmp_path / "versions.json"
    manifest.write_text(json.dumps({"versions": {"4.5.0": {"tag": "04.50", "bin": str(bin_dir)}}}))
    for k, v in (("BPSRUN_STAC_URL", url), ("BPSRUN_IAM_URL", url), ("BPSRUN_MANIFEST", manifest), ("WORK_DIR", work)):
        monkeypatch.setenv(k, str(v))
    monkeypatch.setattr(preflight, "memory_gb", lambda: 64.0)
    monkeypatch.setattr(preflight, "free_mb", lambda path: 200_000)

    def run(**over):
        inputs = {"BPS_version": "4.5.0", "Token": SECRET} | over
        (work / "FSTEP-WPS-INPUT.properties").write_text("".join(f'{k}="{v}"\n' for k, v in inputs.items()))
        code = __main__.main(["l1c"])
        return code, json.loads((work / "outDir" / "run_report.json").read_text())

    run.work, run.out = work, work / "outDir"
    yield run
    server.shutdown()


def outputs(job):
    """The one zip of each output folder."""
    [products], [report] = (job.out / "products").iterdir(), (job.out / "report").iterdir()
    return zipfile.ZipFile(products), zipfile.ZipFile(report)


def folders(archive):
    return sorted({n.split("/")[0] for n in archive.namelist()})


def stacked(job):
    """The SCS__1S ids in the JobOrder, in order."""
    files = ET.parse(job.out / "joborders" / "STA.xml").iter("File_Name")
    return [Path(e.text).name for e in files if "_SCS__1S_" in e.text]


def failed(job, code, report, says):
    """A failed job still ends with code 0 and both outputs, and both say why."""
    assert (code, report["status"]) == (0, "failed"), report
    products, packed = outputs(job)
    assert folders(products) == ["NO_PRODUCTS.txt"] and says in products.read("NO_PRODUCTS.txt").decode(), report["error"]
    assert "_FAILED_" in packed.filename


def test_the_selected_l1a_is_stacked_with_the_newest_of_every_other_cycle(job):
    code, report = job()
    assert (code, report["status"], report["error"]) == (0, "success", None)
    assert sorted(Fake.downloads) == sorted([*OTHERS, PPS_NEW])  # not the selected one: Intellect delivered it
    in_date_order = sorted([SELECTED, *OTHERS], key=lambda i: i.split("_")[5])
    assert stacked(job) == in_date_order
    products, packed = outputs(job)
    assert Path(products.filename).name == "BPS_L1C_products_20261128T004732_20261216T004752.zip"
    assert folders(products) == sorted([i.replace("_SCS__1S_", "_STA__1S_") for i in in_date_order]
                                       + [in_date_order[0].replace("_SCS__1S_", "_STA__1M_")])
    assert Path(packed.filename).name.startswith("BPS_L1C_report_SUCCESS_")
    assert any(n.endswith("/run.log") for n in packed.namelist())
    assert all(SECRET.encode() not in packed.read(n) for n in packed.namelist())
    assert report["inputs_used"]["L1A"] == in_date_order and report["inputs_used"]["AUX_PPS"] == PPS_NEW
    assert Fake.queries[0] == ("BiomassLevel1a", "product:type='S1_SCS__1S' and eofeos:global_coverage_id=1 "
                               "and eofeos:major_cycle_id=6 and track=1 and frame=59")
    jo = (job.out / "joborders" / "STA.xml").read_text()
    assert all(s in jo for s in ("<Value>TOMOGRAPHIC</Value>", "<Value>S1</Value>", PPS_NEW,
                                 str(job.work / "fnf"), "<Baseline>02</Baseline>", "BIO_S1_STA__1M_*"))


def test_three_dates_are_enough(job):
    Fake.catalogue["S1_SCS__1S"] = OTHERS[:2]
    code, report = job()
    assert (report["status"], len(stacked(job))) == ("success", 3)


def test_fewer_than_three_dates_fails_before_any_download(job):
    Fake.catalogue["S1_SCS__1S"] = [SELECTED, OTHERS[0], *NOISE]  # nothing in NOISE belongs to this stack
    failed(job, *job(), "2 L1A product(s) of this stack (cycle(s) C01, C07), and a stack needs at least 3")
    assert Fake.downloads == []


@pytest.mark.parametrize("names, says", [
    ([], "Catalogue product"),
    ([SELECTED.replace("SCS__1S", "SCS__1M")], "must be a Biomass L1A product"),
    ([SELECTED, OTHERS[0]], "Select one SX_SCS product, not 2"),
    ([SELECTED.replace("_C07_", "_CDR_")], "drift"),
    ([SELECTED.replace("_F059_", "_F____")], "no frame number"),
])
def test_a_wrong_catalogue_product_is_explained(job, names, says):
    (job.work / "inDir" / "SX_SCS" / f"{SELECTED}.ZIP").unlink()
    for n in names:
        (job.work / "inDir" / "SX_SCS" / f"{n}.ZIP").write_bytes(b"")
    failed(job, *job(), says)


@pytest.mark.parametrize("over, says", [
    ({"BPS_version": ""}, "Missing input(s): BPS_version"),
    ({"BPS_version": SECRET}, "Choose one of: 4.5.0"),
])
def test_wrong_inputs_are_explained_without_echoing_them(job, over, says):
    code, report = job(**over)
    failed(job, code, report, says)
    assert SECRET not in report["error"]


def test_a_missing_fnf_folder_is_named(job):
    (job.work / "fnf").rmdir()
    failed(job, *job(), "FNF folder not found")


def test_an_fnf_folder_without_a_mask_fails_before_the_search(job, monkeypatch):
    monkeypatch.setenv("STUB_UNREADABLE", "FNF")
    failed(job, *job(), "finds no FNF product")
    assert Fake.queries == []


def test_too_little_memory_fails_before_the_l1a_downloads_and_says_how_much_to_give(job, monkeypatch):
    monkeypatch.setattr(preflight, "memory_gb", lambda: 32.0)
    failed(job, *job(), "Give it at least 41 GB of Memory")
    assert Fake.downloads == [PPS_NEW]


def test_too_little_storage_fails_before_the_l1a_downloads(job, monkeypatch):
    monkeypatch.setattr(preflight, "free_mb", lambda path: 10_000)
    failed(job, *job(), "of free storage")
    assert Fake.downloads == [PPS_NEW]


def test_an_aux_pps_that_the_version_cannot_read_is_passed_over(job, monkeypatch):
    monkeypatch.setenv("STUB_UNREADABLE", PPS_NEW)
    code, report = job()
    assert report["status"] == "success" and report["inputs_used"]["AUX_PPS"] == PPS_OLD
    assert report["skipped_aux"] == [{"id": PPS_NEW, "reason": "bad schema"}]


def test_no_readable_aux_pps_fails(job, monkeypatch):
    monkeypatch.setenv("STUB_UNREADABLE", "AUX_PPS___")
    failed(job, *job(), "cannot read any AUX_PPS")


def test_a_failed_download_fails_the_job_instead_of_stacking_fewer(job, monkeypatch):
    monkeypatch.setattr("bpscommon.download.BACKOFF", 0)
    Fake.broken = {OTHERS[2]}
    failed(job, *job(), "Download failed")
    assert not (job.out / "joborders").exists()


@pytest.mark.parametrize("stub, says", [
    ("STUB_FAIL", "boom in stacking"),
    ("STUB_SHORT", "BPS wrote 5 S1_STA__1S for 6 dates."),
    ("STUB_NO_MASK", "BPS finished without S1_STA__1M."),
    ("STUB_NO_FNF", "without the FNF mask"),
])
def test_a_bad_stack_is_not_delivered(job, monkeypatch, stub, says):
    monkeypatch.setenv(stub, "1")
    failed(job, *job(), says)


def test_a_damaged_input_zip_is_explained(job):
    (job.work / "inDir" / "SX_SCS" / f"{SELECTED}.ZIP").write_bytes(b"half a download")
    failed(job, *job(), "is damaged")
    assert Fake.downloads == [PPS_NEW]  # found before the large downloads


def test_an_unexpected_crash_still_saves_both_outputs(job, monkeypatch):
    monkeypatch.setenv("BPSRUN_MANIFEST", str(job.work / "nowhere.json"))
    failed(job, *job(), "FileNotFoundError")
