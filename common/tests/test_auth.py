import base64
import json
import time

import pytest

from bpscommon import auth


def jwt(**claims):
    part = lambda d: base64.urlsafe_b64encode(json.dumps(d).encode()).decode().rstrip("=")
    return f"{part({'alg': 'none'})}.{part(claims)}.signature"


def test_access_token_is_used_as_it_is(monkeypatch):
    monkeypatch.setattr(auth.requests, "post", lambda *a, **k: pytest.fail("an access token is not exchanged"))
    access = jwt(typ="Bearer", exp=time.time() + 3600)
    token = auth.Token(access)
    assert token.bearer() == access
    token.invalidate()  # the downloader does this after a 401
    assert token.bearer() == access


def test_expired_access_token_says_so():
    with pytest.raises(auth.AuthError, match="access token has expired"):
        auth.Token(jwt(typ="Bearer", exp=time.time() - 1)).bearer()


def test_offline_token_is_still_exchanged(monkeypatch):
    sent = {}

    class Reply:
        status_code = 200

        def json(self):
            return {"access_token": "new", "expires_in": 300}

    monkeypatch.setattr(auth.requests, "post", lambda url, data, timeout: sent.update(data) or Reply())
    offline = jwt(typ="Offline")
    assert auth.Token(offline).bearer() == "new"
    assert sent["refresh_token"] == offline
