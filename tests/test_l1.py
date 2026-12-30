"""The L1 job against a fake MAAP (token, catalogue, downloads) and stand-in BPS processors."""
import io
import json
import sys
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from bpsrun import __main__, config, intellect, preflight

SPAN = "20261216T004802_20261216T004918"
RAW = f"BIO_S1_RAW__0S_{SPAN}_T_G01_M06_C07_T001_F013_01_E2IC78"
RAW0M = "BIO_S1_RAW__0M_20261216T004700_20261216T005000_T_G01_M06_C07_T001_F____01_E2IC70"
DAY = "20261216T000000_20261216T235959"
ORB, ATT, TEC = (f"BIO_AUX_{t}_{DAY}_01_E00001" for t in ("ORB___", "ATT___", "TEC___"))
FOREVER = "20260101T000000_20361231T235959"
INS01, INS02 = f"BIO_AUX_INS____{FOREVER}_01_F00000", f"BIO_AUX_INS____{FOREVER}_02_E00000"
PP1 = f"BIO_AUX_PP1____{FOREVER}_02_E00000"
CATALOGUE = {"S1_RAW__0M": [RAW0M], "AUX_ORB___": [ORB], "AUX_ATT___": [ATT],
             "AUX_TEC___": [TEC], "AUX_INS___": [INS01, INS02], "AUX_PP1___": [PP1]}
SECRET = "offline-secret-token"

# the stand-in BPS env: `python` answers for auxread, the two processors write BPS-named outputs
PYTHON = """import json, os, sys
kind, product = sys.argv[3], sys.argv[4]
if os.environ.get("STUB_UNREADABLE", "no-such-id") in product:
    print(json.dumps({"ok": False, "error": "bad schema"}))
else:
    print(json.dumps({"ok": True, "iono": True, "dem": "x", "dem_missing": os.environ.get("STUB_DEM_MISSING")}))
"""
FRAMING = """import sys, xml.etree.ElementTree as ET
from pathlib import Path
out = Path(ET.parse(sys.argv[-1]).findtext(".//Output/File_Dir"))
for i, frame in enumerate((61, 62)):
    (out / f"f{i}.EOF").write_text(f'''<Earth_Explorer_File><Data_Block><frame_id>{frame}</frame_id>
<frame_status>NOMINAL</frame_status><frame_start_time>UTC=2026-12-16T00:48:{10 + 20 * i}.000000</frame_start_time>
<frame_stop_time>UTC=2026-12-16T00:48:{31 + 20 * i}.000000</frame_stop_time>
<ops_angle_start>10</ops_angle_start></Data_Block></Earth_Explorer_File>''')
"""
L1 = """import os, sys, xml.etree.ElementTree as ET
from pathlib import Path
jo = ET.parse(sys.argv[-1])
frame = next(p.findtext("Value") for p in jo.iter("Proc_Parameter") if p.findtext("Name") == "frame_id")
if frame == os.environ.get("STUB_FAIL_FRAME"):
    print("x [1]: [E] boom in frame", frame)
    sys.exit(128)
if os.environ.get("STUB_WGS84"):
    print("Height model set to 'WGS84'")
for o in jo.iter("Output"):
    if o.findtext("File_Type").endswith(os.environ.get("STUB_NO_TYPE", "no-such-type")):
        continue
    d = Path(o.findtext("File_Dir")) / f"BIO_{o.findtext('File_Type')}_F{frame}_{o.findtext('Baseline')}_AAAAAA"
    d.mkdir()
    (d / "data").write_text("x")
"""


def zipped(pid):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"{pid}/{pid.lower()}.xml",
                   '<p xmlns:g="urn:g"><g:validTime><g:TimePeriod><g:beginPosition>2026-12-16T00:48:02</g:beginPosition>'
                   "<g:endPosition>2026-12-16T00:49:18</g:endPosition></g:TimePeriod></g:validTime></p>")
    return buf.getvalue()


class Fake(BaseHTTPRequestHandler):
    catalogue, downloads = {}, []

    def log_message(self, *a):
        pass

    def send(self, body, kind="application/json"):
        self.send_response(200)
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
            self.downloads.append(url.path[4:])
            return self.send(zipped(url.path[4:]), "application/zip")
        cql = parse_qs(url.query)["filter"][0]
        base = f"http://{self.headers['Host']}"
        items = [{"id": i, "properties": {}, "assets": {"product": {"href": f"{base}/dl/{i}"}}}
                 for i in self.catalogue.get(cql.split("'")[1], [])]
        self.send(json.dumps({"features": items}).encode())


@pytest.fixture
def job(tmp_path, monkeypatch):
    """A work folder as Intellect fills it; job(**properties) runs it and returns (exit code, report)."""
    Fake.catalogue, Fake.downloads = dict(CATALOGUE), []
    server = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}"
    bin_dir, work = tmp_path / "env" / "bin", tmp_path / "work"
    bin_dir.mkdir(parents=True)
    for name, code in (("python", PYTHON), ("bps_l1_framing_processor", FRAMING), ("bps_l1_processor", L1)):
        (bin_dir / name).write_text(f"#!{sys.executable}\n{code}")
        (bin_dir / name).chmod(0o755)
    for d in ("dem", "GMF", "iri", "inDir/RAW_0S"):
        (work / d).mkdir(parents=True)
    (work / "inDir" / "RAW_0S" / f"{RAW}.ZIP").write_bytes(zipped(RAW))
    manifest = tmp_path / "versions.json"
    manifest.write_text(json.dumps({"versions": {"4.5.0": {"tag": "04.50", "bin": str(bin_dir)}}}))
    for k, v in (("BPSRUN_STAC_URL", url), ("BPSRUN_IAM_URL", url), ("BPSRUN_MANIFEST", manifest), ("WORK_DIR", work)):
        monkeypatch.setenv(k, str(v))
    monkeypatch.setattr(preflight, "memory_gb", lambda: 32.0)

    def run(**over):
        inputs = {"BPS_version": "4.5.0", "Token": SECRET} | over
        (work / "FSTEP-WPS-INPUT.properties").write_text("".join(f'{k}="{v}"\n' for k, v in inputs.items()))
        code = __main__.main(["l1"])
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


def made(*frames):
    return sorted(f"BIO_S1_{t}_F{f}_01_AAAAAA" for f in frames for t in ("SCS__1S", "SCS__1M", "DGM__1S"))


def test_one_products_zip_and_one_report_zip_with_the_raw_0s_baseline(job):
    code, report = job()
    assert (code, report["status"], report["error"]) == (0, "success", None)
    products, packed = outputs(job)
    assert Path(products.filename).name == f"BPS_L1_products_{SPAN}.zip"
    assert folders(products) == made("061", "062")
    assert Path(packed.filename).name.startswith("BPS_L1_report_SUCCESS_")
    assert any(n.endswith("/run.log") for n in packed.namelist())
    assert all(SECRET.encode() not in packed.read(n) for n in packed.namelist())
    assert (report["inputs"]["Baseline"], report["inputs"]["Global_coverage_id"]) == ("01", 1)
    jo = (job.out / "joborders" / "L1_F061.xml").read_text()
    assert all(s in jo for s in (str(job.work / "work" / "L0" / RAW), ORB, ATT, TEC, INS01, PP1,
                                 "<Cfg_ID>DEM</Cfg_ID>", "<Cfg_ID>GMF</Cfg_ID>"))
    assert RAW not in Fake.downloads


def test_the_log_names_the_selected_products_and_no_other(job, monkeypatch):
    monkeypatch.setenv("STUB_UNREADABLE", INS01)
    _, report = job()
    text = (job.out / "run.log").read_text()
    assert all(pid in text for pid in (RAW, RAW0M, ORB, ATT, TEC, INS02, PP1))
    assert INS01 not in text and "WARNING" not in text
    assert "no file of baseline 01 that BPS 4.5.0 can read" in text
    assert report["skipped_aux"] == [{"id": INS01, "reason": "bad schema"}]


def test_a_failed_frame_keeps_the_others(job, monkeypatch):
    monkeypatch.setenv("STUB_FAIL_FRAME", "062")
    code, report = job()
    assert (code, report["status"]) == (0, "partial")
    products, packed = outputs(job)
    assert folders(products) == made("061") and "_PARTIAL_" in packed.filename
    assert "boom in frame" in report["frames"][1]["message"]


def failed(job, code, report, says):
    """A failed job still ends with code 0 and both outputs, and both say why."""
    assert (code, report["status"]) == (0, "failed")
    products, packed = outputs(job)
    assert folders(products) == ["NO_PRODUCTS.txt"] and says in products.read("NO_PRODUCTS.txt").decode()
    assert "_FAILED_" in packed.filename


def test_a_frame_made_on_the_ellipsoid_is_not_delivered(job, monkeypatch):
    monkeypatch.setenv("STUB_WGS84", "1")
    failed(job, *job(), "WGS84")


@pytest.mark.parametrize("gone, says", [("S1_RAW__0M", "RAW_0M"), ("AUX_ORB___", "AUX_ORB"),
                                        ("AUX_PP1___", "AUX_PP1"), ("AUX_TEC___", "no AUX_TEC")])
def test_a_missing_input_fails_the_job_before_the_large_downloads(job, gone, says):
    del Fake.catalogue[gone]
    failed(job, *job(), says)
    assert RAW0M not in Fake.downloads


def test_a_missing_dem_names_the_folder(job, monkeypatch):
    monkeypatch.setenv("STUB_DEM_MISSING", "<resources>/dem/copernicus")
    failed(job, *job(), "work/dem/copernicus")


@pytest.mark.parametrize("over, says", [
    ({"BPS_version": ""}, "Missing input(s): BPS_version"),
    ({"BPS_version": SECRET}, "Choose one of: 4.5.0"),
])
def test_wrong_inputs_are_explained_without_echoing_them(job, over, says):
    code, report = job(**over)
    failed(job, code, report, says)
    assert SECRET not in report["error"]


@pytest.mark.parametrize("names, says", [
    ([], "Catalogue product"),
    ([f"{RAW0M}.ZIP"], "must be a Biomass Level 0 product"),
    ([f"{RAW}.ZIP", f"{RAW0M}.ZIP"], "Select one RAW_0S product, not 2"),
])
def test_a_wrong_catalogue_product_is_explained(job, names, says):
    (job.work / "inDir" / "RAW_0S" / f"{RAW}.ZIP").unlink()
    for n in names:
        (job.work / "inDir" / "RAW_0S" / n).write_bytes(b"")
    failed(job, *job(), says)


def test_a_damaged_raw_0s_zip_is_explained(job):
    (job.work / "inDir" / "RAW_0S" / f"{RAW}.ZIP").write_bytes(b"half a download")
    failed(job, *job(), "is damaged")


def test_an_unexpected_crash_still_saves_both_outputs(job, monkeypatch):
    monkeypatch.setenv("BPSRUN_MANIFEST", str(job.work / "nowhere.json"))
    failed(job, *job(), "FileNotFoundError")


def test_products_that_cannot_be_zipped_leave_a_report(job, monkeypatch):
    real = intellect.export_products

    def full_disk(products, *a):
        if products:
            raise OSError("No space left on device")
        return real(products, *a)

    monkeypatch.setattr(intellect, "export_products", full_disk)
    failed(job, *job(), "No space left")


def test_any_input_id_and_key_case_work(job):
    (job.work / "inDir" / "RAW_0S").rename(job.work / "inDir" / "product")
    (job.work / "WPS-INPUT.properties").write_text(
        f"bps_version=4.5.0\ntoken='{SECRET}'\nproduct=\"https://x/{RAW}\"\n")
    cfg = config.load_config(job.work, ["4.5.0"])
    assert (cfg.raw_0s, cfg.baseline) == (RAW, "01") and SECRET not in repr(cfg)


def test_the_report_is_saved_even_when_no_products_zip_can_be_written(job, monkeypatch):
    def full_disk(*a):
        raise OSError("No space left on device")

    monkeypatch.setattr(intellect, "export_products", full_disk)
    code, report = job()
    [packed] = (job.out / "report").iterdir()
    assert (code, report["status"]) == (0, "failed") and "_FAILED_" in packed.name


# as Intellect writes them: a blank optional input, and several choices of an enum as one comma list
def test_blank_frames_means_all_and_only_the_selected_types_are_delivered(job):
    (job.work / "FSTEP-WPS-INPUT.properties").write_text(
        f'Frames=\nBPS_version="4.5.0"\nToken="{SECRET}"\n'
        'desired_output="SCS_1M,SCS_1S"\n')
    assert __main__.main(["l1"]) == 0
    products, _ = outputs(job)
    assert folders(products) == [n for n in made("061", "062") if "_SCS__1" in n]
    assert "DGM__1S" not in (job.out / "joborders" / "L1_F061.xml").read_text()


@pytest.mark.parametrize("choice, types", [("SCS_1S", ["SCS__1S"]), ("DGM_1S", ["DGM__1S"]),
                                           ("scs__1m", ["SCS__1M"]), ("", ["DGM__1S", "SCS__1M", "SCS__1S"])])
def test_desired_output(job, choice, types):
    code, report = job(desired_output=choice)
    assert (code, report["status"]) == (0, "success")
    products, _ = outputs(job)
    assert sorted({n.split("_", 2)[2].rsplit("_F", 1)[0] for n in folders(products)}) == types
    jo = (job.out / "joborders" / "L1_F061.xml").read_text()
    assert ("S1_DGM__1S" in jo) == ("DGM__1S" in types) and "S1_SCS__1S" in jo and "S1_SCS__1M" in jo


def test_a_selected_product_that_bps_did_not_make_is_reported(job, monkeypatch):
    monkeypatch.setenv("STUB_NO_TYPE", "DGM__1S")
    code, report = job()
    assert (code, report["status"]) == (0, "partial")
    assert report["frames"][0]["message"] == "BPS made no DGM__1S."
    products, _ = outputs(job)
    assert folders(products) == [n for n in made("061", "062") if "DGM" not in n]


def test_only_the_selected_frame_is_processed(job):
    code, report = job(Frames="062")
    assert (code, report["status"], report["frames_in_product"]) == (0, "success", [61, 62])
    products, _ = outputs(job)
    assert folders(products) == made("062") and [f["frame"] for f in report["frames"]] == [62]
    assert not (job.out / "joborders" / "L1_F061.xml").exists()


def test_a_frame_that_is_not_in_the_product_fails_and_lists_the_frames(job):
    failed(job, *job(Frames="061-063"), "Frame(s) 063 not in this RAW_0S. It has: 061, 062.")
    assert not (job.out / "joborders" / "L1_F061.xml").exists()


@pytest.mark.parametrize("text, frames", [("056-058, F060", (56, 57, 58, 60)), (" 056 - 057 ", (56, 57)),
                                          ("62 61;61", (61, 62)), ("", ())])
def test_frame_lists_and_ranges(text, frames):
    assert config._frames(text) == frames


@pytest.mark.parametrize("over, says", [({"Frames": "abc"}, "Frames must be"), ({"Frames": "058-056"}, "Frames must be"),
                                        ({"Frames": "0"}, "Frames must be"), ({"desired_output": "L1A"}, "can only hold")])
def test_a_badly_typed_choice_fails_before_any_download(job, over, says):
    failed(job, *job(**over), says)
    assert not Fake.downloads


def test_a_leftover_mission_phase_input_is_ignored(job):
    code, report = job(Mission_phase="INTERFEROMETRIC")  # a form that still has it, even a wrong value
    assert (code, report["status"]) == (0, "success") and "Mission_phase" not in report["inputs"]
