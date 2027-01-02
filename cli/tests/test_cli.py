import base64
import json
from pathlib import Path

import pytest
import requests

import bps_modular_cli as cli

RAW = "BIO_S1_RAW__0S_20261216T004627_20261216T004824_T_G01_M06_C07_T001_F012_01_E2ICDD"
SCS = "BIO_S1_SCS__1S_20261214T221854_20261214T221914_T_G01_M06_C07_T029_F003_02_E2GVZJ"
STA = "BIO_S1_STA__1S_20260426T231610_20260426T231630_T_G01_M03_C02_T015_F022_02_DS6ZVP"
API = "https://biomass.pal.maap.eo.esa.int/secure/api/v2.0"


def jwt(**claims):
    part = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{part({'alg': 'none'})}.{part(claims)}.signature"


OFFLINE = jwt(typ="Offline")
ACCESS = jwt(typ="Bearer", exp=4102444800, azp="pal-impersonate-client")  # ends in 2100
EXPIRED = jwt(typ="Bearer", exp=1)
REFRESH = jwt(typ="Refresh", exp=4102444800, azp="pal-impersonate-client")


class Reply:
    def __init__(self, body, status=200):
        self.body, self.status_code = body, status
        self.text = body if isinstance(body, str) else json.dumps(body)

    def json(self):
        return json.loads(self.text)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} Error", response=self)


class Maap:
    """The catalogue and Processing, as far as the CLI talks to them."""

    def __init__(self):
        self.queries, self.posts = [], []
        self.collections = None  # None: the product is in the first collection asked for
        self.replies = [Reply({"id": 11}, 201), Reply({"id": 22})]

    def get(self, url, params, timeout):
        self.queries.append(params)
        pid = params["ids"]
        found = self.collections if self.collections is not None else [params["collections"].split(",")[0]]
        return Reply({"features": [{"collection": c, "assets": {"product": {"href": f"https://zip/{c}/{pid}"}}}
                                   for c in found]})

    def post(self, url, headers, timeout, allow_redirects, json=None):
        self.posts.append((url, headers, json))
        return self.replies[len(self.posts) - 1]


@pytest.fixture
def maap(monkeypatch):
    fake = Maap()
    monkeypatch.setattr(requests, "get", fake.get)
    monkeypatch.setattr(requests, "post", fake.post)
    monkeypatch.setenv("INSULA_APIAUTH_TOKEN", "the-api-key")
    return fake


def fails(command, args, capsys):
    """The message of a command that must stop."""
    with pytest.raises(SystemExit) as stop:
        command(args)
    assert stop.value.code not in (0, None)
    out = capsys.readouterr()
    return out.out + out.err + str(stop.value.code)


def test_l1_creates_and_launches_the_job(maap, capsys):
    cli.l1([RAW, "4.4.4", OFFLINE, "SCS_1S"])
    (create, headers, body), (launch, launch_headers, launch_body) = maap.posts
    assert create == f"{API}/jobConfigs/"
    assert headers == launch_headers == {"Authorization": "apikey the-api-key"}
    assert body == {"service": f"{API}/services/207", "inputs": {
        "RAW_0S": [f"https://zip/BiomassLevel0/{RAW}"], "BPS_version": ["4.4.4"], "Token": [OFFLINE],
        "desired_output": ["SCS_1S"]}}
    assert (launch, launch_body) == (f"{API}/jobConfigs/11/launch", None)
    out = capsys.readouterr().out
    assert "https://biomass.pal.maap.eo.esa.int/intellect/monitor/jobs/22" in out
    assert OFFLINE not in out and "the-api-key" not in out


def test_the_coding_access_token_is_passed_on(maap, capsys):
    cli.l1([RAW, "4.4.4", ACCESS, "SCS_1S"])
    assert maap.posts[0][2]["inputs"]["Token"] == [ACCESS]
    out = capsys.readouterr().out
    assert "access token ends 2100-01-01 00:00 UTC" in out and ACCESS not in out


def test_l1_frames_and_several_outputs(maap):
    cli.l1([RAW, "4.5.0", OFFLINE, "--frames", "056-058,060", "scs__1s", "DGM_1S", "SCS_1S"])
    inputs = maap.posts[0][2]["inputs"]
    assert inputs["Frames"] == ["056-058,060"]
    assert inputs["desired_output"] == ["SCS_1S", "DGM_1S"]


@pytest.mark.parametrize("command, pid, service, key, collection", [
    (cli.l1c, SCS, 209, "SX_SCS", "BiomassLevel1a"),
    (cli.l2a, STA, 210, "SX_STA__1S", "BiomassLevel1c"),
])
def test_l1c_and_l2a(maap, command, pid, service, key, collection):
    command([pid, "4.4.2", OFFLINE])
    assert maap.queries == [{"collections": f"{collection},{collection}IOC", "ids": pid}]
    assert maap.posts[0][2] == {"service": f"{API}/services/{service}", "inputs": {
        key: [f"https://zip/{collection}/{pid}"], "BPS_version": ["4.4.2"], "Token": [OFFLINE]}}


def test_operational_collection_before_ioc(maap):
    maap.collections = ["BiomassLevel1cIOC", "BiomassLevel1c"]
    cli.l2a([STA, "4.4.4", OFFLINE])
    assert maap.posts[0][2]["inputs"]["SX_STA__1S"] == [f"https://zip/BiomassLevel1c/{STA}"]


@pytest.mark.parametrize("args, why", [
    ([RAW, "4.4.4", EXPIRED], "expired"),
    ([RAW, "4.4.4", REFRESH], "MAAP_CATALOGUE_ACCESS_TOKEN"),
    ([RAW, "4.4.4", "SCS_1S"], "not a MAAP token"),  # the token variable was empty
    ([SCS, "4.4.4", OFFLINE], "RAW__0S"),
    ([RAW, "4.3.1", OFFLINE], "4.4.2"),
    ([RAW, "4.4.4", OFFLINE, "AGB"], "SCS_1M"),
    ([RAW, "4.4.4", OFFLINE, "--frames", "58-56"], "frame"),
    ([OFFLINE, "4.4.4", RAW], "RAW__0S"),  # wrong order
])
def test_bad_arguments_stop_before_any_request(maap, capsys, args, why):
    message = fails(cli.l1, args, capsys)
    assert why in message
    assert not any(token in message for token in (EXPIRED, REFRESH, OFFLINE))
    assert maap.queries == maap.posts == []


def test_no_api_key(maap, capsys, monkeypatch):
    monkeypatch.delenv("INSULA_APIAUTH_TOKEN")
    assert "INSULA_APIAUTH_TOKEN" in fails(cli.l1c, [SCS, "4.4.4", OFFLINE], capsys)
    assert maap.queries == maap.posts == []


def test_product_not_in_the_catalogue(maap, capsys):
    maap.collections = []
    assert "not in the MAAP catalogue" in fails(cli.l1c, [SCS, "4.4.4", OFFLINE], capsys)
    assert maap.posts == []


def test_refused_job_shows_why_without_the_token(maap, capsys):
    maap.replies = [Reply({"message": f"bad input Token={OFFLINE} key the-api-key"}, 400)]
    message = fails(cli.l1c, [SCS, "4.4.4", OFFLINE], capsys)
    assert "400" in message and "bad input" in message
    assert OFFLINE not in message and "the-api-key" not in message
    assert len(maap.posts) == 1


def test_login_page_instead_of_json(maap, capsys):
    maap.replies = [Reply("<html>log in</html>", 302)]
    assert "INSULA_APIAUTH_TOKEN" in fails(cli.l1c, [SCS, "4.4.4", OFFLINE], capsys)


def test_lost_connection_while_launching_warns_before_a_retry(maap, capsys, monkeypatch):
    def post(url, **kwargs):
        if url.endswith("/launch"):
            raise requests.ConnectionError("lost")
        return Reply({"id": 11}, 201)

    monkeypatch.setattr(requests, "post", post)
    assert "Monitor" in fails(cli.l1c, [SCS, "4.4.4", OFFLINE], capsys)


def test_versions_are_the_ones_the_images_install():
    locks = Path(__file__).resolve().parents[2] / "common" / "locks"
    assert list(cli.VERSIONS) == sorted(p.name.split("-")[1] for p in locks.glob("bps-*.lock"))


def test_a_long_reply_cannot_show_part_of_the_token(maap, capsys):
    maap.replies = [Reply("x" * 480 + OFFLINE, 500)]  # the cut at 500 characters falls inside the token
    assert OFFLINE[:12] not in fails(cli.l1c, [SCS, "4.4.4", OFFLINE], capsys)


def test_odd_reply_to_the_launch_warns_before_a_retry(maap, capsys):
    maap.replies = [Reply({"id": 11}, 201), Reply("<html></html>")]
    assert "Monitor" in fails(cli.l1c, [SCS, "4.4.4", OFFLINE], capsys)


def test_newline_around_the_api_key_is_dropped(maap, monkeypatch):
    monkeypatch.setenv("INSULA_APIAUTH_TOKEN", "the-api-key\n")
    cli.l1c([SCS, "4.4.4", OFFLINE])
    assert maap.posts[0][1] == {"Authorization": "apikey the-api-key"}
