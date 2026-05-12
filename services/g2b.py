"""나라장터 (g2b) 입찰공고 API wrapper via data.go.kr Open Data.

Data flow:
  조달청 (Korea Public Procurement Service)
    → bid data published in g2b internal system
    → exposed via data.go.kr OpenAPI (BidPublicInfoService)
    → this module wraps the 4 sub-endpoints (services / goods / construction / foreign)
    → returns one deduplicated, keyword-filtered list to Claude.

The 4 sub-endpoints are deliberately fanned out because xEMS-related bids
can appear under any of them (e.g. EMS hardware = 물품, EMS implementation =
용역, EMS-equipped building = 공사). Filtering at the API rather than after
download keeps response payloads small and stays well under the 1,000 req/day
dev tier limit.
"""

import os
from datetime import datetime, timedelta, timezone

import requests

_API_KEY = os.environ.get("DATA_GO_KR_API_KEY", "")

# Base URL for the data.go.kr BidPublicInfoService endpoints.
# If 조달청 publishes a new versioned path (e.g. ...BidPublicInfoService06), update this.
BASE_URL = "https://apis.data.go.kr/1230000/ad/BidPublicInfoService"

# Sub-endpoints grouped by Korean procurement category.
# The category label flows through to the bot's response so users see which
# kind of bid each result is (용역 = service contracts, 물품 = goods, etc.).
#
# The `PPSSrch` suffix variants ("나라장터검색조건에 의한 …조회") are the only
# ones that actually honor `bidNtceNm` as a server-side title-substring filter;
# the plain `getBidPblancListInfoServc` etc. silently ignore every filter param
# and return the full date-windowed firehose. Verified live against data.go.kr
# 2026-05-12 with distinctive keyword "키르기스스탄" → 1 hit vs. 4358 unfiltered.
_ENDPOINTS = {
    "용역": "/getBidPblancListInfoServcPPSSrch",
    "물품": "/getBidPblancListInfoThngPPSSrch",
    "공사": "/getBidPblancListInfoCnstwkPPSSrch",
    "외자": "/getBidPblancListInfoFrgcptPPSSrch",
}

DEFAULT_KEYWORDS = ["EMS", "BEMS", "FEMS", "REMS"]
PAGE_SIZE = 100
MAX_PAGES_PER_FILTER = 5    # safety cap; xEMS rarely exceeds 500/day per filter
HTTP_TIMEOUT = 30           # seconds

KST = timezone(timedelta(hours=9))


def _format_kst(dt: datetime) -> str:
    """Format a datetime as YYYYMMDDHHMM (the format data.go.kr expects)."""
    return dt.astimezone(KST).strftime("%Y%m%d%H%M")


def _today_window(days_back: int) -> tuple[str, str]:
    """Return (start, end) KST timestamps spanning the requested number of days.

    days_back=1 → today 00:00 to now
    days_back=7 → 6 days ago 00:00 to now (last 7 calendar days inclusive)
    """
    now = datetime.now(KST)
    start = now.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days_back - 1)
    return _format_kst(start), _format_kst(now)


def _call_endpoint(path: str, params: dict) -> list[dict]:
    """Call one data.go.kr endpoint and return its `items` list.

    Raises RuntimeError with a SANITIZED message on any error path so the API
    key (passed as `serviceKey` query param) never appears in tracebacks or
    log lines. The full URL is intentionally omitted from error messages —
    only the path and HTTP status are surfaced.
    """
    if not _API_KEY:
        raise RuntimeError(
            "DATA_GO_KR_API_KEY is not set in .env. "
            "Register at https://www.data.go.kr and request the BidPublicInfoService API."
        )
    full_url = f"{BASE_URL}{path}"
    full_params = {"serviceKey": _API_KEY, "type": "json", **params}

    # Wrap network + HTTP errors so the URL (which contains the key) never
    # reaches Python's default traceback formatting. `raise ... from None`
    # suppresses the original chain.
    try:
        resp = requests.get(full_url, params=full_params, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
    except requests.HTTPError as e:
        status = e.response.status_code if e.response is not None else "?"
        raise RuntimeError(
            f"data.go.kr HTTP {status} at {path}. "
            f"Likely causes: key not yet activated (wait 5-30 min), "
            f"wrong API URL version, or the registered service doesn't include this endpoint."
        ) from None
    except requests.RequestException as e:
        raise RuntimeError(
            f"data.go.kr request failed at {path}: {type(e).__name__}"
        ) from None

    # data.go.kr sometimes returns XML even with type=json when the request errors out
    # at the gateway level. Detect that early so the user gets a clean diagnostic.
    ctype = resp.headers.get("Content-Type", "")
    if "json" not in ctype.lower():
        raise RuntimeError(
            f"data.go.kr returned non-JSON ({ctype}) at {path}. "
            f"First 200 chars of body: {resp.text[:200]}"
        )

    try:
        data = resp.json()
    except ValueError:
        raise RuntimeError(f"data.go.kr returned malformed JSON at {path}") from None

    header = data.get("response", {}).get("header", {}) or {}
    code = header.get("resultCode", "")
    if code != "00":
        msg = header.get("resultMsg", "unknown error")
        raise RuntimeError(f"data.go.kr error {code} at {path}: {msg}")

    body = data.get("response", {}).get("body", {}) or {}
    items = body.get("items", [])

    # data.go.kr APIs are inconsistent: items can be (a) a list, (b) a dict like
    # {"item": [...]}, (c) a dict like {"item": {...}} for single results, or
    # (d) an empty string "". Normalize all to a list.
    if isinstance(items, str):
        return []
    if isinstance(items, dict):
        inner = items.get("item", [])
        if isinstance(inner, dict):
            return [inner]
        return inner or []
    return items or []


def _fetch_bids_for_keyword(endpoint_path: str, keyword: str, start: str, end: str) -> list[dict]:
    """Drain pagination for one (endpoint, keyword) pair."""
    all_items: list[dict] = []
    for page in range(1, MAX_PAGES_PER_FILTER + 1):
        items = _call_endpoint(endpoint_path, {
            "bidNtceNm": keyword,        # server-side substring filter on bid title
            "inqryDiv": 1,                # 1 = 등록일시 (registration datetime)
            "inqryBgnDt": start,
            "inqryEndDt": end,
            "pageNo": page,
            "numOfRows": PAGE_SIZE,
        })
        all_items.extend(items)
        if len(items) < PAGE_SIZE:
            break
    return all_items


def _normalize_record(raw: dict, category: str) -> dict:
    """Map a raw API record to a stable shape Claude can summarize."""
    bid_no = raw.get("bidNtceNo", "") or raw.get("bidNtceNoOrd", "")
    return {
        "공고번호": bid_no,
        "공고명": raw.get("bidNtceNm", ""),
        "발주기관": raw.get("ntceInsttNm", "") or raw.get("dminsttNm", ""),
        "공고일시": raw.get("bidNtceDt", ""),
        "입찰마감일시": raw.get("bidClseDt", ""),
        "입찰방식": raw.get("bidMethdNm", "") or raw.get("cntrctCnclsMthdNm", ""),
        "분류": category,
        "URL": raw.get("bidNtceUrl") or (
            f"https://www.g2b.go.kr/pn/pnp/pnpe/commBidPblanc/selectGdsBidPblancRslt.do?bidNtceNo={bid_no}"
            if bid_no else ""
        ),
    }


def search_bids(keywords: list[str] | None = None, days_back: int = 1) -> list[dict]:
    """Search 나라장터 bid announcements matching any of the given keywords.

    Defaults to xEMS keywords (EMS, BEMS, FEMS, REMS) and the last 1 day.
    Returns records deduplicated by 공고번호, sorted by 입찰마감일시 ascending
    (most imminent deadlines first).

    Each record:
      {공고번호, 공고명, 발주기관, 공고일시, 입찰마감일시, 입찰방식, 분류, URL}
    """
    keywords = keywords or DEFAULT_KEYWORDS
    days_back = max(1, min(days_back, 30))    # clamp to [1, 30]
    start, end = _today_window(days_back)

    seen: dict[str, dict] = {}
    for category, path in _ENDPOINTS.items():
        for kw in keywords:
            raw_items = _fetch_bids_for_keyword(path, kw, start, end)
            for raw in raw_items:
                rec = _normalize_record(raw, category)
                bid_no = rec["공고번호"]
                if not bid_no or bid_no in seen:
                    continue
                seen[bid_no] = rec

    return sorted(seen.values(), key=lambda r: r.get("입찰마감일시", ""))
