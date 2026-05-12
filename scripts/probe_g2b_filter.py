"""Probe which query param data.go.kr BidPublicInfoService actually filters on.

Background: `bidNtceNm=EMS` is silently ignored — the server returns the full
firehose for any keyword. This script tries the common data.go.kr filter-param
idioms against a DISTINCTIVE keyword that uniquely matches exactly one known
bid (bid R26BK01503597, title contains "키르기스스탄"). If a param filters
correctly, the response drops from ~1500 → ≤10.

Run from project root:
    .\.venv\Scripts\python.exe scripts\probe_g2b_filter.py
"""

import os
import sys

for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

import requests

API_KEY = os.environ.get("DATA_GO_KR_API_KEY", "")
assert API_KEY, "DATA_GO_KR_API_KEY missing"

URL = "https://apis.data.go.kr/1230000/ad/BidPublicInfoService/getBidPblancListInfoServc"
KEYWORD = "키르기스스탄"            # uniquely appears in bid R26BK01503597
NOISE_KEYWORD = "ZZZNOPE_2026"     # should match nothing if filter works

BASE_PARAMS = {
    "serviceKey": API_KEY,
    "pageNo": 1,
    "numOfRows": 10,
    "inqryDiv": 1,
    "inqryBgnDt": "202605060000",   # day the keyword bid was published
    "inqryEndDt": "202605121200",
    "type": "json",
}


def redact(s: str) -> str:
    return s.replace(API_KEY, "<KEY>")


def hit(label: str, extra: dict) -> None:
    params = {**BASE_PARAMS, **extra}
    try:
        r = requests.get(URL, params=params, timeout=20)
        if "json" not in r.headers.get("Content-Type", "").lower():
            print(f"  {label:55s} -> non-JSON ({r.headers.get('Content-Type','?')})")
            return
        d = r.json()
        header = d.get("response", {}).get("header", {}) or {}
        body = d.get("response", {}).get("body", {}) or {}
        code = header.get("resultCode", "?")
        msg = header.get("resultMsg", "?")
        total = body.get("totalCount", "?")
        marker = "✓" if isinstance(total, int) and total <= 50 else ("✗" if isinstance(total, int) and total >= 100 else "?")
        print(f"  {label:55s} -> code={code:<3s} totalCount={str(total):<6s} {marker}  ({msg})")
    except requests.RequestException as e:
        print(f"  {label:55s} -> EXCEPTION {type(e).__name__}: {redact(str(e))[:80]}")


print("=" * 80)
print(f"BASELINE — no extra filter (date window 2026-05-06 → 2026-05-12)")
print("=" * 80)
hit("(no filter)", {})

print()
print("=" * 80)
print(f"FIELD-NAME-MIRRORS-RESPONSE — keyword='{KEYWORD}' (uniquely in 1 bid)")
print("=" * 80)
for p in ["bidNtceNm", "bidNtceNm1", "bidNtceNm2", "ntceInsttNm", "dminsttNm",
          "prdctClsfcNoNm", "bsnsDivNm", "bidNtceSttusNm"]:
    hit(f"{p}={KEYWORD}", {p: KEYWORD})

print()
print("=" * 80)
print(f"GENERIC SEARCH IDIOMS — keyword='{KEYWORD}'")
print("=" * 80)
for p in ["srchWord", "searchWord", "keyword", "srchBidNm", "srchKwd"]:
    hit(f"{p}={KEYWORD}", {p: KEYWORD})

# srchWord patterns sometimes need a companion srchType
for st in ["1", "2", "3", "bidNtceNm", "ntceNm"]:
    hit(f"srchWord={KEYWORD} & srchType={st}", {"srchWord": KEYWORD, "srchType": st})

print()
print("=" * 80)
print(f"CONDITION-FLAG ACTIVATION — keyword='{KEYWORD}'")
print("=" * 80)
for flag in ["bidNtceNmCondtn", "srchCondtn", "srchTypeNm"]:
    hit(f"bidNtceNm={KEYWORD} & {flag}=1", {"bidNtceNm": KEYWORD, flag: "1"})
    hit(f"bidNtceNm={KEYWORD} & {flag}=Y", {"bidNtceNm": KEYWORD, flag: "Y"})

print()
print("=" * 80)
print(f"SANITY: same-name params with NOISE keyword should NOT match")
print(f"(if totalCount stays large, that param is being ignored)")
print("=" * 80)
hit(f"bidNtceNm={NOISE_KEYWORD}", {"bidNtceNm": NOISE_KEYWORD})
hit(f"srchWord={NOISE_KEYWORD}", {"srchWord": NOISE_KEYWORD})

print()
print("Interpretation:")
print("  ✓ totalCount <= 50 with KEYWORD → param works AND filters on title-substring")
print("  ✗ totalCount >= 100             → param is being silently ignored (or matches wrong field)")
print("  ?                                → ambiguous; inspect manually")
