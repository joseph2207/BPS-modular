"""The Token input -> access token: an offline token is exchanged for one, and MAAP Coding's access token is
used as it is. Tokens never go into messages or reprs."""
import base64
import json
import os
import time

import requests

IAM_URL = "https://iam.maap.eo.esa.int/realms/esa-maap/protocol/openid-connect/token"
# ESA's public client value, published on its knowledge-base page "Using the long
# lasting token to access and download data" (portal.maap.eo.esa.int). Not a user secret.
CLIENT_SECRET = "p1eL7uonXs6MDxtGbgKdPVRAmnGxHpVE"
RETRIES = 3
RETRY_DELAY = 2.0  # seconds; tests set 0
MARGIN = 60  # refresh when fewer seconds than this remain

HINT = "Get a new token at https://portal.maap.eo.esa.int (offline tokens expire after 90 days)."


class AuthError(Exception):
    pass


def _claims(token):
    """What a JWT says about itself, unverified (MAAP verifies it); {} for anything else."""
    try:
        return dict(json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "===")))
    except (IndexError, ValueError, TypeError):
        return {}


class Token:
    def __init__(self, given, url=None, clock=time.monotonic):
        self._given = given
        claims = _claims(given)
        # set only for an access token ($MAAP_CATALOGUE_ACCESS_TOKEN): when it ends, in epoch seconds
        self._ends = claims.get("exp", float("inf")) if claims.get("typ") == "Bearer" else None
        self._url = url or os.environ.get("BPSRUN_IAM_URL") or IAM_URL
        self._clock = clock
        self._access = None
        self._expires = 0.0

    def __repr__(self):
        return "Token(<hidden>)"

    def invalidate(self):
        self._access = None

    def bearer(self):
        if self._ends is not None:
            if self._ends - time.time() < MARGIN:
                raise AuthError("Your MAAP access token has expired (it lasts 12 hours). Start a new MAAP Coding "
                                "session for a new one, or use your offline token.")
            return self._given
        if self._access is None or self._expires - self._clock() < MARGIN:
            self._exchange()
        return self._access

    def _exchange(self):
        data = {
            "grant_type": "refresh_token",
            "client_id": "offline-token",
            "client_secret": CLIENT_SECRET,
            "scope": "offline_access openid",
            "refresh_token": self._given,
        }
        for attempt in range(RETRIES):
            if attempt:
                time.sleep(RETRY_DELAY)
            try:
                r = requests.post(self._url, data=data, timeout=30)
            except requests.RequestException:
                last = "MAAP IAM could not be reached. Check your internet connection."
                continue
            if r.status_code >= 500:
                last = f"MAAP IAM returned HTTP {r.status_code}. Try again later."
                continue
            break
        else:
            raise AuthError(last) from None
        if r.status_code != 200:
            raise AuthError(f"Your MAAP token is invalid or expired (HTTP {r.status_code}). {HINT}") from None
        try:
            body = r.json()
            self._access, expires_in = body["access_token"], float(body["expires_in"])
        except (ValueError, KeyError, TypeError):
            raise AuthError("MAAP IAM sent an unexpected reply.") from None
        self._expires = self._clock() + expires_in
