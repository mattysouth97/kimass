"""Probe data.go.kr BidPublicInfoService with several common URL/param variants.

The first call to data.go.kr returned 403 with the URL/key/params we expected
to be correct. This script tries multiple variants of those expectations to
triangulate which dimension is actually wrong.

Each variant changes ONE thing relative to the baseline. The status code and
the first ~150 chars of the body are printed for each. The first variant that
returns 200 + JSON-shaped data tells us which dimension was the issue.

Run from project root:
    .\.venv\Scripts\python.exe scripts\probe_g2b.py

The API key is read from .env and is NEVER printed to stdout. URLs in error
output have the key redacted by the same sanitization path the bot uses.
"""

import os
import sys
import json

# UTF-8 stdout so Korean error bodies don't crash cp949 consoles.
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

import requests

API_KEY = os.environ.get("DATA_GO_KR_API_KEY", "")
assert API_KEY, "DATA_GO_KR_API_KEY missing from .env"


def redact(text: str) -> str:
    """Strip the API key from any string before printing it."""
    return text.replace(API_KEY, "<KEY>")


def probe(label: str, url: str, params: dict, *, use_params=True) -> None:
    """Make one request, print status + body preview (key always redacted)."""
    print(f"\n--- {label} ---")
    print(f"  url:    {url}")
    print(f"  params: {{ {', '.join(k + '=' + ('<KEY>' if k == 'serviceKey' else str(v)) for k, v in params.items())} }}")
    try:
        if use_params:
            r = requests.get(url, params=params, timeout=20)
        else:
            # Manual URL assembly — pass key without requests' URL-encoding pass.
            full = url + "?" + "&".join(f"{k}={v}" for k, v in params.items())
            r = requests.get(full, timeout=20)
        ctype = r.headers.get("Content-Type", "?")
        snippet = redact(r.text)[:200].replace("\n", " ")
        print(f"  status: {r.status_code}  content-type: {ctype}")
        print(f"  body:   {snippet}")
    except requests.RequestException as e:
        print(f"  EXCEPTION: {type(e).__name__}: {redact(str(e))}")


BASE_HTTPS = "https://apis.data.go.kr/1230000/ad/BidPublicInfoService"
BASE_HTTP  = "http://apis.data.go.kr/1230000/ad/BidPublicInfoService"

MINIMAL_PARAMS = {
    "serviceKey": API_KEY,
    "pageNo": 1,
    "numOfRows": 10,
    "inqryDiv": 1,
    "inqryBgnDt": "202605110000",
    "inqryEndDt": "202605121021",
}


print(f"=== probe with key length: {len(API_KEY)} (special chars: {'+' in API_KEY or '/' in API_KEY or '=' in API_KEY}) ===")

# Variant 1: HTTPS, type=json, no version suffix — exact match to current code
probe(
    "V1: HTTPS + type=json + operation 'getBidPblancListInfoServc'",
    f"{BASE_HTTPS}/getBidPblancListInfoServc",
    {**MINIMAL_PARAMS, "type": "json"},
)

# Variant 2: HTTPS, _type=json (underscore prefix variant some APIs require)
probe(
    "V2: HTTPS + _type=json (underscore prefix)",
    f"{BASE_HTTPS}/getBidPblancListInfoServc",
    {**MINIMAL_PARAMS, "_type": "json"},
)

# Variant 3: HTTPS, no type param (let it default to XML, see what comes back)
probe(
    "V3: HTTPS + no response-format param (XML default)",
    f"{BASE_HTTPS}/getBidPblancListInfoServc",
    {**MINIMAL_PARAMS},
)

# Variant 4: Versioned operation name
probe(
    "V4: HTTPS + operation 'getBidPblancListInfoServc01' (version suffix)",
    f"{BASE_HTTPS}/getBidPblancListInfoServc01",
    {**MINIMAL_PARAMS, "type": "json"},
)

# Variant 5: HTTP (not HTTPS)
probe(
    "V5: HTTP + type=json",
    f"{BASE_HTTP}/getBidPblancListInfoServc",
    {**MINIMAL_PARAMS, "type": "json"},
)

# Variant 6: Key embedded in URL directly (no requests re-encoding)
probe(
    "V6: HTTPS + key in URL string (no requests encoding pass)",
    f"{BASE_HTTPS}/getBidPblancListInfoServc",
    {**MINIMAL_PARAMS, "type": "json"},
    use_params=False,
)

print("\n=== probe done ===")
print("Look for the variant that returns status 200 with a JSON-shaped body.")
print("If ALL variants 403: registration may not include this operation, OR the key is for a different service.")
