"""Web search wrapper: Anthropic server-side web search with Exa SDK fallback.

Primary backend: Anthropic Messages API with the built-in web_search tool
  (type="web_search_20250305"). This is a server-side tool — Anthropic's
  infrastructure performs the actual search; we only send the query and parse
  the WebSearchResultBlock items from the response content.

Fallback backend (Exa): activated when EXA_API_KEY is set AND the Anthropic
  call fails with a rate-limit or 5xx error. Pinned from day one per consensus
  plan v3 (Critic required change #13, Architect SHOULD #10).

Error sanitization follows the services/g2b.py pattern: API keys, full URLs,
  and request details that could leak credentials are stripped from RuntimeError
  messages before they reach callers/tracebacks.

Verification source for tool name constant: context7 /anthropics/anthropic-sdk-python
  (queried 2026-05-13) confirmed {"name": "web_search", "type": "web_search_20250305"}
  is the current stable tool descriptor. The SDK type list also shows
  WebSearchTool20260209 exists, so treat this constant as the known-good default
  rather than a forever-frozen value.
"""

import json
import logging
import os
import re
from datetime import datetime, timezone

import anthropic

_log = logging.getLogger("kimbiseo.web_search")

# ---------------------------------------------------------------------------
# Module-level constant: Anthropic web_search tool type identifier.
# Verified via context7 (anthropic-sdk-python, 2026-05-13):
#   tools=[{"name": "web_search", "type": "web_search_20250305"}]
# If Anthropic releases a newer version (e.g. web_search_20260209), update
# this constant and the matching test assertion.
# ---------------------------------------------------------------------------
_ANTHROPIC_WEB_SEARCH_TOOL_NAME = "web_search_20250305"

# System prompt for the Anthropic web_search call. Anthropic's
# WebSearchResultBlock exposes NO plaintext excerpt — only title, url,
# page_age, and an opaque `encrypted_content` token (not human-readable). To
# get a readable per-source snippet, ask the model — which CAN read the
# decrypted page content in-context — to emit a compact JSON summary array.
# _parse_summaries() extracts it; the snippet then falls back to page_age,
# never to encrypted_content.
_SEARCH_SYSTEM = (
    "당신은 웹 검색 어시스턴트입니다. 사용자의 질문을 web_search 도구로 검색하세요. "
    "검색을 마친 뒤, 검색에 사용한 각 출처에 대해 아래 JSON 배열 형식으로만 답하세요. "
    "JSON 외의 설명 텍스트는 출력하지 마세요:\n"
    '[{"url": "<출처 URL>", "summary": "<해당 페이지 내용의 핵심을 한국어 2~3문장으로>"}]'
)

# Module-level lazy clients — patched in tests via
#   @patch("services.web_search._anthropic_client")
#   @patch("services.web_search._exa_client")
_anthropic_client: anthropic.Anthropic | None = None
_exa_client = None  # exa_py.Exa instance, created lazily


def _get_anthropic_client() -> anthropic.Anthropic:
    global _anthropic_client
    if _anthropic_client is None:
        _anthropic_client = anthropic.Anthropic(
            api_key=os.environ.get("ANTHROPIC_API_KEY")
        )
    return _anthropic_client


def _get_exa_client():
    """Lazily create an Exa client. Returns None if exa-py is unavailable."""
    global _exa_client
    if _exa_client is None:
        try:
            import exa_py  # noqa: PLC0415 — optional dep, imported lazily
            _exa_client = exa_py.Exa(api_key=os.environ.get("EXA_API_KEY", ""))
        except ImportError:
            _log.warning("exa-py not installed; Exa fallback unavailable")
    return _exa_client


def _normalize(title: str, url: str, snippet: str) -> dict:
    """Return a record with stable keys; missing fields become empty string."""
    return {
        "title": title or "",
        "url": url or "",
        "snippet": snippet or "",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
    }


def _parse_summaries(message) -> dict:
    """Extract a {url: summary} map from the search model's JSON output.

    The Anthropic web_search call's text content holds a JSON array of
    {"url", "summary"} objects (see _SEARCH_SYSTEM). Lenient: tolerates code
    fences and surrounding prose; returns {} on any parse failure so the
    caller falls back to page_age.
    """
    text = "".join(
        getattr(b, "text", "") or ""
        for b in getattr(message, "content", [])
        if getattr(b, "type", None) == "text"
    )
    if not text.strip():
        return {}
    candidates: list[str] = [
        re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.DOTALL).strip()
    ]
    array_match = re.search(r"\[.*\]", text, re.DOTALL)
    if array_match:
        candidates.append(array_match.group(0))
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except (ValueError, TypeError):
            continue
        if not isinstance(data, list):
            continue
        out: dict = {}
        for entry in data:
            if isinstance(entry, dict) and entry.get("url"):
                out[str(entry["url"])] = str(entry.get("summary", "") or "")
        if out:
            return out
    return {}


def _anthropic_web_search(query: str, max_results: int, locale: str) -> list[dict]:
    """Call Anthropic Messages API with the built-in web_search server tool.

    The query is sent as UTF-8 (Python str); Anthropic's SDK handles encoding.
    Results come back as WebSearchResultBlock items inside
    WebSearchToolResultBlock content blocks.
    """
    client = _get_anthropic_client()

    # The web_search tool is a server-side tool: we just declare its type/name
    # and Anthropic's infrastructure performs the search.
    try:
        message = client.messages.create(
            model="claude-haiku-4-5",  # cheapest model; result quality is
            # determined by Anthropic's search infra, not the model tier.
            # Use the unpinned alias (matches convention in deep_research.py
            # and dr_gates.py) so this survives Haiku point releases.
            max_tokens=4096,  # room for the per-source JSON summary array
            system=_SEARCH_SYSTEM,
            messages=[{"role": "user", "content": query}],
            tools=[{"type": _ANTHROPIC_WEB_SEARCH_TOOL_NAME, "name": "web_search"}],
        )
    except anthropic.RateLimitError as e:
        raise anthropic.RateLimitError(
            f"web_search 실패 (rate limit): {e}", response=e.response, body=e.body
        ) from e
    except anthropic.APIStatusError as e:
        raise anthropic.APIStatusError(
            f"web_search 실패 (API 오류): {e}",
            response=e.response,
            body=e.body,
        ) from e

    # Anthropic's WebSearchResultBlock has no plaintext excerpt. The readable
    # per-source snippet comes from the model's JSON summary output; page_age
    # is the fallback. encrypted_content is an opaque API-internal token and
    # is NEVER used as a snippet — that produced the base64 blob in KMS pages.
    summary_map = _parse_summaries(message)

    results: list[dict] = []
    for block in message.content:
        # WebSearchToolResultBlock contains a list of WebSearchResultBlock items
        if getattr(block, "type", None) == "web_search_tool_result":
            for item in getattr(block, "content", []):
                if getattr(item, "type", None) == "web_search_result":
                    url = getattr(item, "url", "") or ""
                    snippet = (
                        summary_map.get(url)
                        or getattr(item, "page_age", "")
                        or ""
                    )
                    results.append(
                        _normalize(
                            title=getattr(item, "title", "") or "",
                            url=url,
                            snippet=snippet,
                        )
                    )
                    if len(results) >= max_results:
                        return results

    return results[:max_results]


def _exa_fallback(query: str, max_results: int, locale: str) -> list[dict]:
    """Fallback to Exa search_and_contents when Anthropic backend fails."""
    client = _get_exa_client()
    if client is None:
        raise RuntimeError(
            "Exa 클라이언트를 초기화할 수 없습니다. "
            "exa-py 패키지가 설치되어 있는지 확인하세요."
        )

    try:
        response = client.search_and_contents(
            query,
            num_results=max_results,
            text=True,
        )
    except Exception as e:
        # Sanitize: do not surface the API key (which may appear in exception
        # messages from some SDK versions). Only expose the exception type.
        raise RuntimeError(
            f"Exa 검색 실패: {type(e).__name__}. "
            "EXA_API_KEY 설정을 확인하세요."
        ) from None

    results: list[dict] = []
    for item in getattr(response, "results", []):
        results.append(
            _normalize(
                title=getattr(item, "title", "") or "",
                url=getattr(item, "url", "") or "",
                snippet=getattr(item, "text", "") or "",
            )
        )
        if len(results) >= max_results:
            break
    return results


def web_search(
    query: str,
    max_results: int = 8,
    locale: str = "ko-KR",
) -> list[dict]:
    """Search the web and return normalized result records.

    Args:
        query: Search query string. Korean (UTF-8) is fully supported.
        max_results: Maximum number of records to return (default 8).
        locale: BCP-47 locale hint for result language preference (default ko-KR).
            Currently passed to the Exa fallback; Anthropic web_search does not
            expose a locale parameter but handles Korean queries natively.

    Returns:
        List of dicts with stable keys: title, url, snippet, fetched_at.
        All string values are non-None (missing fields become "").
        List length is at most max_results.

    Raises:
        RuntimeError: When both backends fail, with a sanitized message that
            does not expose API keys or full request URLs.
    """
    try:
        return _anthropic_web_search(query, max_results, locale)
    except (anthropic.RateLimitError, anthropic.APIStatusError, anthropic.APIError):
        exa_key = os.environ.get("EXA_API_KEY")
        if exa_key:
            _log.warning(
                "Anthropic web_search 실패, Exa fallback으로 전환합니다. "
                "query=%r", query
            )
            return _exa_fallback(query, max_results, locale)
        raise RuntimeError(
            "web_search 실패: Anthropic API 오류 및 EXA_API_KEY 미설정. "
            "ANTHROPIC_API_KEY 또는 EXA_API_KEY를 확인하세요."
        ) from None
