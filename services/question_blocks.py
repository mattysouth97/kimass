"""Block Kit builder + pending-question registry for ask_user_question.

When Claude calls `ask_user_question` with an `options` list, the agent loop
posts these blocks to Slack instead of plain text. Each option becomes a
button; an additional "✏️ 직접 입력" (Other) button opens a modal.

Pending state is held in memory under a short UUID so the action handler
can resolve a click back to (thread_ts, channel_id, question, chosen_label).
This mirrors `_PENDING` in listeners/approvals.py rather than introducing
a new persistence model — keeping the runtime shape predictable.

A FIFO cap (_MAX_PENDING) bounds memory: if a user abandons questions, the
oldest entries fall out instead of accumulating forever. Approvals don't
need this because they're rare; questions are routine.
"""

from collections import OrderedDict
from typing import Any
import uuid

# Slack hard limits we respect:
#   - actions block: ≤ 25 elements (we cap at 8 options + 1 Other = 9)
#   - button text: ≤ 75 chars (we truncate with ellipsis if longer)
#   - section text: ≤ 3000 chars (questions are far below)
#   - action_id: must be unique within the containing block — each option
#     button gets {OPTION_ACTION_ID_PREFIX}{idx}; the handler routes via
#     OPTION_ACTION_ID_RE regex match (see listeners/questions.py).
_MAX_OPTIONS = 8
_BUTTON_TEXT_LIMIT = 75
OPTION_ACTION_ID_PREFIX = "akq_option_"
OPTION_ACTION_ID_RE = r"^akq_option_\d+$"

# Pending-question store. Same shape and lifecycle story as _PENDING in
# listeners/approvals.py, with a FIFO eviction guard for unbounded growth.
_MAX_PENDING = 256
_PENDING: "OrderedDict[str, dict[str, Any]]" = OrderedDict()


def _truncate(label: str, limit: int = _BUTTON_TEXT_LIMIT) -> str:
    """Truncate a Korean/English button label to Slack's plain_text limit.

    Slack measures plain_text in characters (not bytes); Korean chars count
    as 1 each. Use a single-char ellipsis to preserve the most label.
    """
    if len(label) <= limit:
        return label
    return label[: limit - 1] + "…"


def register_pending_question(
    thread_ts: str,
    channel_id: str,
    question: str,
    options: list[str],
) -> str:
    """Register a pending question and return its short id.

    Stored fields are everything an action handler needs to resume the
    conversation without re-deriving anything from Slack message state.
    """
    qid = uuid.uuid4().hex[:12]
    _PENDING[qid] = {
        "thread_ts": thread_ts,
        "channel_id": channel_id,
        "question": question,
        "options": list(options),
    }
    # FIFO eviction: drop oldest entries beyond the cap.
    while len(_PENDING) > _MAX_PENDING:
        _PENDING.popitem(last=False)
    return qid


def pop_pending_question(qid: str) -> dict[str, Any] | None:
    """Consume and return the pending question, or None if missing/expired.

    Returns a shallow copy so callers can mutate freely. Removing on read
    matches approvals.py — a question is answered exactly once.
    """
    entry = _PENDING.pop(qid, None)
    return dict(entry) if entry else None


def peek_pending_question(qid: str) -> dict[str, Any] | None:
    """Read without consuming. Used by the 'Other' button handler so the
    modal-submission step can still pop it (one logical answer per qid).
    """
    entry = _PENDING.get(qid)
    return dict(entry) if entry else None


def build_question_blocks(
    qid: str,
    question: str,
    options: list[str],
) -> list[dict]:
    """Render a question + option buttons + 'Other' button as Block Kit.

    Slack mrkdwn is used in the section text — `*굵게*`, `<url|텍스트>` work;
    standard markdown does not. The actions row carries:
      - one button per option (action_id='akq_option_{idx}', value='{qid}:{idx}')
      - a final 'Other' button (action_id='akq_other', value='{qid}')

    action_id must be unique within the block (Slack rejects duplicates with
    'action_id "x" already exists'); the handler in listeners/questions.py
    routes all akq_option_* via OPTION_ACTION_ID_RE.
    """
    capped = options[:_MAX_OPTIONS]
    elements: list[dict] = []
    for idx, label in enumerate(capped):
        elements.append({
            "type": "button",
            "text": {
                "type": "plain_text",
                "text": _truncate(label),
                "emoji": True,
            },
            "action_id": f"{OPTION_ACTION_ID_PREFIX}{idx}",
            "value": f"{qid}:{idx}",
        })
    elements.append({
        "type": "button",
        "text": {
            "type": "plain_text",
            "text": "✏️ 직접 입력",
            "emoji": True,
        },
        "action_id": "akq_other",
        "value": qid,
        "style": "primary",
    })
    return [
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": question},
        },
        {
            "type": "actions",
            "elements": elements,
        },
    ]


def build_other_modal(qid: str, question: str) -> dict:
    """Build the views.open payload for the 'Other' free-text modal.

    The view's private_metadata carries the qid back to the view-submission
    handler. Title is capped to 24 chars (Slack limit on plain_text inside
    modal titles).
    """
    return {
        "type": "modal",
        "callback_id": "akq_other_modal",
        "private_metadata": qid,
        "title": {"type": "plain_text", "text": "직접 입력", "emoji": True},
        "submit": {"type": "plain_text", "text": "전송", "emoji": True},
        "close": {"type": "plain_text", "text": "취소", "emoji": True},
        "blocks": [
            {
                "type": "section",
                "text": {"type": "mrkdwn", "text": _truncate(question, 2900)},
            },
            {
                "type": "input",
                "block_id": "akq_other_input_block",
                "label": {
                    "type": "plain_text",
                    "text": "답변을 입력해 주세요",
                    "emoji": True,
                },
                "element": {
                    "type": "plain_text_input",
                    "action_id": "akq_other_input",
                    "multiline": True,
                    "placeholder": {
                        "type": "plain_text",
                        "text": "여기에 직접 입력…",
                    },
                },
            },
        ],
    }


def clear_pending_for_tests() -> None:
    """Test helper: drop all pending entries. Not used in production."""
    _PENDING.clear()
