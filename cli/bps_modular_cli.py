"""bps_l1_modular, bps_l1c, bps_l2a_modular: start a job of this repository's services in ESA MAAP
Processing from a Coding terminal. The service finds everything else itself. The token is never printed."""
import argparse
import base64
import json
import os
import re
import sys
import time

import requests

PROCESSING = "https://biomass.pal.maap.eo.esa.int"
API = PROCESSING + "/secure/api/v2.0"
CATALOGUE = "https://catalog.maap.eo.esa.int/catalogue/search"
KEY_VAR = "INSULA_APIAUTH_TOKEN"  # Processing's API key in MAAP Coding; ESA's CLI reads the same one
VERSIONS = ("4.4.2", "4.4.3", "4.4.4", "4.4.5", "4.5.0")
OUTPUTS = ("SCS_1S", "DGM_1S", "SCS_1M")
# level: (service ID in Processing, ID of its product input, product type, catalogue collection)
LEVELS = {
    "L1": (207, "RAW_0S", "RAW__0S", "BiomassLevel0"),
    "L1C": (209, "SX_SCS", "SCS__1S", "BiomassLevel1a"),
    "L2A": (210, "SX_STA__1S", "STA__1S", "BiomassLevel1c"),
}


# The checks below raise ArgumentTypeError and never repeat the value: it may be the token in the wrong place.

def _product(product_type):
    def check(text):
        if not re.fullmatch(rf"BIO_S[123]_{product_type}_\w+", text):
            raise argparse.ArgumentTypeError(f"not the ID of an S1, S2 or S3 {product_type} product")
        return text
    return check


def _version(text):
    if text not in VERSIONS:
        raise argparse.ArgumentTypeError(f"choose one of {', '.join(VERSIONS)}")
    return text


def _claims(token):
    """What the token says about itself; ValueError or TypeError when it is not a token."""
    header, payload, signature = token.split(".")
    return dict(json.loads(base64.urlsafe_b64decode(payload + "===")))


def _token(text):
    try:
        claims = _claims(text)
    except (ValueError, TypeError):
        raise argparse.ArgumentTypeError("not a MAAP token. Is the variable that holds it set?") from None
    if claims.get("typ") == "Bearer":
        if claims.get("exp", float("inf")) < time.time() + 60:
            raise argparse.ArgumentTypeError(
                "this access token has expired (it lasts 12 hours). Start a new MAAP Coding session for a new one")
    elif claims.get("azp") == "pal-impersonate-client":  # the services cannot exchange it
        raise argparse.ArgumentTypeError("this is the refresh token. Pass $MAAP_CATALOGUE_ACCESS_TOKEN instead")
    return text


def _output(text):
    name = re.sub(r"_+", "_", text.upper())
    if name not in OUTPUTS:
        raise argparse.ArgumentTypeError(f"the desired outputs are {', '.join(OUTPUTS)}")
    return name


def _frames(text):
    for part in filter(None, re.split(r"[,;\s]+", re.sub(r"\s*-\s*", "-", text))):
        m = re.fullmatch(r"F?(\d{1,3})(?:-F?(\d{1,3}))?", part, flags=re.IGNORECASE)
        if not m or not 0 < int(m[1]) <= int(m[2] or m[1]):
            raise argparse.ArgumentTypeError("give frame numbers or ranges, such as 056,057 or 056-058")
    return text


def _find_link(product_id, collection):
    """The link Processing's own catalogue selection passes to a job."""
    reply = requests.get(CATALOGUE, params={"collections": f"{collection},{collection}IOC", "ids": product_id},
                         timeout=60)
    reply.raise_for_status()
    found = reply.json()["features"]
    if not found:
        sys.exit(f"{product_id} is not in the MAAP catalogue ({collection}).")
    found.sort(key=lambda item: item["collection"] != collection)  # operational before IOC
    return found[0]["assets"]["product"]["href"]


def _post(url, key, body=None):
    """The id in Processing's reply."""
    reply = requests.post(url, json=body, headers={"Authorization": f"apikey {key}"}, timeout=60,
                          allow_redirects=False)
    reply.raise_for_status()
    try:
        return reply.json()["id"]
    except (ValueError, KeyError, TypeError):
        raise requests.RequestException(
            f"unexpected answer (HTTP {reply.status_code}). Check {KEY_VAR}.") from None


def _run(level, argv):
    service, input_id, product_type, collection = LEVELS[level]
    parser = argparse.ArgumentParser(description=f"Start a BPS {level} job in ESA MAAP Processing.")
    parser.add_argument("product", type=_product(product_type), help=f"ID of the {product_type} product")
    parser.add_argument("version", type=_version, help=f"BPS version: {', '.join(VERSIONS)}")
    parser.add_argument("token", type=_token, help="$MAAP_CATALOGUE_ACCESS_TOKEN, or your offline token")
    if level == "L1":
        parser.add_argument("outputs", nargs="*", type=_output, help=f"{', '.join(OUTPUTS)}; none: all")
        parser.add_argument("--frames", type=_frames, help="such as 056,057 or 056-058; default: all")
    args = parser.parse_intermixed_args(argv)
    key = os.environ.get(KEY_VAR, "").strip()
    if not key:
        sys.exit(f"{KEY_VAR} is not set. Run this in a terminal of ESA MAAP Coding.")

    step = "The MAAP catalogue"
    try:
        inputs = {input_id: [_find_link(args.product, collection)], "BPS_version": [args.version],
                  "Token": [args.token]}
        if level == "L1":
            if args.outputs:
                inputs["desired_output"] = list(dict.fromkeys(args.outputs))
            if args.frames:
                inputs["Frames"] = [args.frames]
        step = "Processing"
        config = _post(f"{API}/jobConfigs/", key, {"service": f"{API}/services/{service}", "inputs": inputs})
        step = "Launching (check Monitor before you retry, the job may have started)"
        job = _post(f"{API}/jobConfigs/{config}/launch", key)
    except requests.RequestException as e:
        why = f"{e}\n{e.response.text}" if e.response is not None else str(e)
        why = why.replace(args.token, "<token>").replace(key, "<API key>")  # hide first, then cut
        sys.exit(f"{step} failed: {why[:600]}")

    print(f"BPS {level} {args.version} (Processing service {service})")
    for name, values in inputs.items():
        if name not in ("BPS_version", "Token"):
            print(f"  {name}: {args.product if name == input_id else ', '.join(values)}")
    print(f"Launched. Monitor it at: {PROCESSING}/intellect/monitor/jobs/{job}")
    claims = _claims(args.token)
    if claims.get("typ") == "Bearer" and "exp" in claims:
        ends = time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(claims["exp"]))
        print(f"Your access token ends {ends}: a job that has not downloaded its inputs by then fails.")
    print("Processing shows a failed job as successful too: the name of the report zip says how it went.")


def l1(argv=None):
    _run("L1", argv)


def l1c(argv=None):
    _run("L1C", argv)


def l2a(argv=None):
    _run("L2A", argv)
