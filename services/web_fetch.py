"""Read the contents of a URL as text.

Simple fetcher that downloads a public URL, extracts text from HTML if
applicable, returns a structured dict. Used by both Planning and Design
agents for ad-hoc reading of external pages, design system docs,
articles, government notices, etc.

Hard caps: 5 MB byte limit, 8000-char text truncation by default.
"""

import logging
import re
import requests

_log = logging.getLogger("kimbiseo.web_fetch")

_MAX_BYTES = 5 * 1024 * 1024  # 5 MB hard cap
_DEFAULT_MAX_CHARS = 8000
_TIMEOUT_S = 20

_TAG_RE = re.compile(r"<[^>]+>")
_WHITESPACE_RE = re.compile(r"\s+")
_TITLE_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)


def fetch(url: str, max_chars: int = _DEFAULT_MAX_CHARS) -> dict:
    """Fetch a URL and return its text content.

    Args:
        url: HTTP/HTTPS URL to fetch.
        max_chars: Truncate returned text to this many characters (default 8000).

    Returns:
        Dict with url, status, content_type, title, text, truncated.

    Raises:
        ValueError: For non-HTTP(S) URL schemes.
        RuntimeError: For network errors or size violations. Error messages
                      are sanitized to redact the full URL.
    """
    if not url.startswith(("http://", "https://")):
        raise ValueError(f"URL은 http:// 또는 https://로 시작해야 합니다: {url}")

    _log.info(f"web_fetch START url={url[:120]}")

    try:
        with requests.get(url, stream=True, timeout=_TIMEOUT_S, allow_redirects=True) as resp:
            resp.raise_for_status()
            content_type = resp.headers.get("Content-Type", "").lower()
            content_length_header = resp.headers.get("Content-Length", "0")
            try:
                content_length = int(content_length_header)
            except ValueError:
                content_length = 0
            if content_length > _MAX_BYTES:
                raise RuntimeError(
                    f"페이지가 너무 큽니다: {content_length} bytes (최대 5MB)"
                )

            chunks = []
            bytes_read = 0
            for chunk in resp.iter_content(chunk_size=64 * 1024, decode_unicode=False):
                bytes_read += len(chunk)
                if bytes_read > _MAX_BYTES:
                    raise RuntimeError(
                        "페이지가 너무 큽니다 (스트리밍 중 5MB 초과)"
                    )
                chunks.append(chunk)
            raw = b"".join(chunks)

            text = raw.decode("utf-8", errors="replace")

            title = ""
            if "text/html" in content_type or "<html" in text[:1000].lower():
                title_match = _TITLE_RE.search(text)
                if title_match:
                    title = title_match.group(1).strip()[:200]
                text = _TAG_RE.sub(" ", text)
                text = _WHITESPACE_RE.sub(" ", text).strip()

            truncated = len(text) > max_chars
            if truncated:
                text = text[:max_chars] + "\n\n[...본문 일부 생략됨...]"

            _log.info(
                f"web_fetch OK url={url[:60]} bytes={bytes_read} "
                f"truncated={truncated} title_present={bool(title)}"
            )
            return {
                "url": url,
                "status": resp.status_code,
                "content_type": content_type,
                "title": title,
                "text": text,
                "truncated": truncated,
            }
    except requests.exceptions.RequestException as e:
        sanitized = str(e).replace(url, "[url-redacted]")
        _log.warning(f"web_fetch FAILED: {sanitized}")
        raise RuntimeError(f"web_fetch 실패: {sanitized}") from None
