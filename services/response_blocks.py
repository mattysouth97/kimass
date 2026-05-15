"""F-C hybrid response composer: Block Kit for structured moments, mrkdwn for conversational.

Each composer returns either:
- list[dict] — a Slack Block Kit blocks payload (send via chat_postMessage(blocks=...))
- str       — a mrkdwn-formatted string (send via chat_postMessage(text=...))

The agent decides which composer to call per response based on content shape.
See prompts/system_kr.py for the decision rule.
"""
from __future__ import annotations


_SECTION_TEXT_LIMIT = 2900  # Slack section block has 3000-char limit; reserve margin


def research_result_card(
    *,
    query: str,
    synthesis: str,
    kms_page_url: str = "",
    sources=None,
) -> list[dict]:
    """Card emitted after a deep_research run completes."""
    sources = sources or []
    blocks: list[dict] = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": f"🔍 {query[:140]}", "emoji": True},
        },
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": _truncate_for_section(synthesis)},
        },
    ]
    if kms_page_url:
        blocks.append({
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "📚 KMS 페이지 보기", "emoji": True},
                    "url": kms_page_url,
                },
            ],
        })
    if sources:
        src_text = " · ".join(
            f"<{_source_url(s)}|{_safe_title(s)}>" for s in sources[:5]
        )
        blocks.append({
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": f"*출처:* {src_text}"}],
        })
    return blocks


def kms_update_card(
    *,
    page_name: str,
    page_url: str,
    change_summary: str,
) -> list[dict]:
    """Card emitted when a KMS page is updated."""
    return [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"*📚 KMS 갱신:* <{page_url}|{page_name}>\n{change_summary}",
            },
        },
    ]


def progress_update_card(
    *,
    round_num: int,
    total: int,
    status: str,
    detail: str = "",
) -> list[dict]:
    """Progress card between DR-B rounds."""
    text = f"⏳ *{round_num}/{total}* — {status}"
    if detail:
        text += f"\n_{detail}_"
    return [
        {
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": text}],
        },
    ]


def capture_ack(
    *,
    log_title: str,
    log_url: str,
) -> list[dict]:
    """Compact ack for log-only captures."""
    return [
        {
            "type": "section",
            "text": {
                "type": "mrkdwn",
                "text": f"📓 *캡처 완료:* <{log_url}|{log_title}>",
            },
        },
    ]


def conversational(text: str) -> str:
    """Plain mrkdwn for short conversational replies."""
    return text


def _truncate_for_section(md: str, max_chars: int = _SECTION_TEXT_LIMIT) -> str:
    if not md:
        return "_(빈 응답)_"
    if len(md) <= max_chars:
        return md
    return md[:max_chars] + "\n\n_(이어서 KMS 페이지를 확인하세요)_"


def _safe_title(source) -> str:
    title = _get(source, "title") or "(제목 없음)"
    return str(title)[:60]


def _source_url(source) -> str:
    return _get(source, "url") or ""


def _get(source, attr: str):
    """Read attribute or dict key from a source uniformly."""
    if isinstance(source, dict):
        return source.get(attr)
    return getattr(source, attr, None)
