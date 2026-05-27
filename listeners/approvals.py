"""Block Kit 승인 버튼 리스너.

보류 중인 Notion KB 작업을 인-메모리에 저장하고,
세 개의 Slack 버튼 클릭(승인/수정/건너뜀)을 처리합니다.
"""

import logging
from typing import Any

from services import projects

_log = logging.getLogger("kimbiseo.approvals")

# approval_id → {"kind": str, "args": dict, "thread_ts": str, "channel_id": str}
_PENDING: dict[str, dict] = {}


def register_pending(approval_id: str, operation: dict) -> None:
    """보류 중인 Notion 작업을 저장합니다.

    operation 필수 키:
      kind       — 'create_project' | 'update_status'
      args       — 서비스 함수에 전달할 인자 dict
      thread_ts  — 원본 DM 스레드의 ts
      channel_id — Slack 채널 ID
    """
    _PENDING[approval_id] = operation


def build_approval_blocks(approval_id: str, summary: str) -> list[dict]:
    """Block Kit 블록을 반환합니다.

    섹션(summary 텍스트) + 액션 블록(버튼 3개).
    버튼 action_id: 'kb_approve', 'kb_edit', 'kb_skip'.
    각 버튼의 value 필드에 approval_id를 담습니다.
    승인 버튼은 style='primary'.
    """
    return [
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": summary},
        },
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "✅ 승인", "emoji": True},
                    "style": "primary",
                    "action_id": "kb_approve",
                    "value": approval_id,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "✏️ 수정", "emoji": True},
                    "action_id": "kb_edit",
                    "value": approval_id,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "⏭ 건너뜀", "emoji": True},
                    "action_id": "kb_skip",
                    "value": approval_id,
                },
            ],
        },
    ]


def _get_approval_id(body: dict) -> str:
    """body에서 approval_id(버튼 value)를 추출합니다."""
    actions = body.get("actions") or []
    if actions:
        return actions[0].get("value", "")
    return ""


def _post_to_thread(client: Any, channel_id: str, thread_ts: str, text: str) -> None:
    """원본 스레드에 메시지를 게시합니다."""
    client.chat_postMessage(channel=channel_id, thread_ts=thread_ts, text=text)


# ---------------------------------------------------------------------------
# W1 RFP gate-override (Phase D — W1 L0–L4, Task T8)
#
# When the L3 gates block a W1 RFP draft, the orchestrator posts a Block Kit
# card with two buttons: [강제 진행] re-runs propose_l0_l4 with
# gate_override=True; [수정 요청] flags the pending op for a single-section
# L2 re-run when the user replies with correction text.
#
# Per decision D5 the flow is async: the button click triggers a callback,
# not a synchronous block-and-wait. The pending op carries enough state
# (intake + company_deck_summary) for the re-run.
# ---------------------------------------------------------------------------


def build_w1_gate_blocked_blocks(
    approval_id: str,
    gate_failures: list[str],
    *,
    summary_prefix: str = "⚠️ L3 게이트 검증에 실패했습니다",
) -> list[dict]:
    """Block Kit for a W1 gate-block notice.

    Section block carries the human-readable failure list (capped at 10 lines
    so the message doesn't explode); action block carries two buttons:
    - `w1_force_proceed` (style=primary): re-run with gate_override=True
    - `w1_request_edit`: mark pending for user correction text
    Both buttons' value field carries `approval_id`.
    """
    rendered = "\n".join(f"• {f}" for f in gate_failures[:10])
    if len(gate_failures) > 10:
        rendered += f"\n(... 외 {len(gate_failures) - 10}건 생략)"
    summary = f"{summary_prefix}:\n{rendered}" if rendered else summary_prefix
    return [
        {"type": "section", "text": {"type": "mrkdwn", "text": summary}},
        {
            "type": "actions",
            "elements": [
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "🚀 강제 진행", "emoji": True},
                    "style": "primary",
                    "action_id": "w1_force_proceed",
                    "value": approval_id,
                },
                {
                    "type": "button",
                    "text": {"type": "plain_text", "text": "✏️ 수정 요청", "emoji": True},
                    "action_id": "w1_request_edit",
                    "value": approval_id,
                },
            ],
        },
    ]


def handle_w1_force_proceed(
    approval_id: str,
    *,
    post_message,
    orchestrator=None,
) -> "dict | None":
    """Re-run propose_l0_l4 with gate_override=True for the pending op.

    `post_message(channel_id, thread_ts, text)` is the side-effect injection
    point (real handler passes `_post_to_thread`-bound function; tests pass
    a recording fake). `orchestrator` defaults to
    `services.propose_orchestrator.propose_l0_l4` and is overridable for tests.

    Returns the orchestrator result dict, or `None` if the approval expired.
    """
    op = _PENDING.pop(approval_id, None)
    if op is None:
        return None

    if orchestrator is None:
        from services.propose_orchestrator import propose_l0_l4  # lazy import
        orchestrator = propose_l0_l4

    channel_id = op["channel_id"]
    thread_ts = op["thread_ts"]
    args = op.get("args") or {}
    intake = args.get("intake") or {}
    deck = args.get("company_deck_summary", "")

    try:
        result = orchestrator(intake, company_deck_summary=deck, gate_override=True)
    except Exception as e:
        _log.exception("w1_force_proceed orchestrator raised (approval_id=%s)", approval_id)
        post_message(channel_id, thread_ts, f"❌ 재실행 중 오류: {e}")
        return None

    if result.get("blocked"):
        post_message(channel_id, thread_ts, "⚠️ 재실행에서도 차단되었습니다.")
    else:
        overridden = ", ".join(result.get("gate_overrides") or [])
        suffix = f" (재정의: {overridden})" if overridden else ""
        post_message(channel_id, thread_ts,
                     f"🚀 강제 진행 완료{suffix}. 다음 단계로 진행합니다.")
    return result


def handle_w1_request_edit(approval_id: str, *, post_message) -> "dict | None":
    """Flag the pending op for edit, prompt the user for correction text.

    The follow-up step (reading the user's reply and running a single L2
    section re-draft) is handled by listeners/assistant.py when it sees a
    thread reply on a pending-w1_edit op. Returns the pending op (with the
    new `w1_edit_pending` flag) or `None` if expired.
    """
    op = _PENDING.get(approval_id)
    if op is None:
        return None
    op["w1_edit_pending"] = True
    post_message(op["channel_id"], op["thread_ts"],
                 "✏️ 어떤 부분을 수정할까요? 이 스레드에 답장해 주시면 해당 섹션을 다시 작성합니다.")
    return op


def register_approvals(app) -> None:
    """세 개의 @app.action 핸들러를 Bolt 앱에 등록합니다."""

    @app.action("kb_approve")
    def handle_kb_approve(ack, body, client, logger):
        ack()
        approval_id = _get_approval_id(body)
        try:
            op = _PENDING.pop(approval_id, None)
            if op is None:
                # 이미 처리됐거나 만료된 요청
                # body에서 채널/스레드를 최선으로 추출
                channel_id = (body.get("channel") or {}).get("id", "")
                thread_ts = (body.get("message") or {}).get("thread_ts") or (body.get("message") or {}).get("ts", "")
                if channel_id and thread_ts:
                    _post_to_thread(client, channel_id, thread_ts,
                                    "⚠️ 이미 처리되었거나 만료된 승인 요청입니다.")
                return

            channel_id = op["channel_id"]
            thread_ts = op["thread_ts"]
            kind = op["kind"]
            args = op["args"]

            if kind == "create_project":
                projects.create_project_page(args["intake"])
            elif kind == "update_status":
                projects.update_project_status(args["page_id"], args["status"])

            _post_to_thread(client, channel_id, thread_ts, "✅ Notion에 반영했습니다.")
        except Exception:
            logger.exception("kb_approve 핸들러 오류 (approval_id=%s)", approval_id)
            try:
                op_for_err = _PENDING.get(approval_id) or {}
                ch = op_for_err.get("channel_id") or (body.get("channel") or {}).get("id", "")
                ts = op_for_err.get("thread_ts") or (body.get("message") or {}).get("ts", "")
                if ch and ts:
                    _post_to_thread(client, ch, ts, "❌ 승인 처리 중 오류가 발생했습니다.")
            except Exception:
                logger.exception("kb_approve 오류 메시지 전송 실패")

    @app.action("kb_edit")
    def handle_kb_edit(ack, body, client, logger):
        ack()
        approval_id = _get_approval_id(body)
        try:
            op = _PENDING.get(approval_id)
            if op is None:
                channel_id = (body.get("channel") or {}).get("id", "")
                thread_ts = (body.get("message") or {}).get("thread_ts") or (body.get("message") or {}).get("ts", "")
                if channel_id and thread_ts:
                    _post_to_thread(client, channel_id, thread_ts,
                                    "⚠️ 이미 처리되었거나 만료된 승인 요청입니다.")
                return

            # 보류 상태 유지, edit_pending 플래그 설정
            op["edit_pending"] = True
            channel_id = op["channel_id"]
            thread_ts = op["thread_ts"]
            _post_to_thread(client, channel_id, thread_ts,
                            "✏️ 무엇을 수정할까요? 이 스레드에 답장해 주시면 반영하겠습니다.")
        except Exception:
            logger.exception("kb_edit 핸들러 오류 (approval_id=%s)", approval_id)
            try:
                op_for_err = _PENDING.get(approval_id) or {}
                ch = op_for_err.get("channel_id") or (body.get("channel") or {}).get("id", "")
                ts = op_for_err.get("thread_ts") or (body.get("message") or {}).get("ts", "")
                if ch and ts:
                    _post_to_thread(client, ch, ts, "❌ 수정 처리 중 오류가 발생했습니다.")
            except Exception:
                logger.exception("kb_edit 오류 메시지 전송 실패")

    @app.action("kb_skip")
    def handle_kb_skip(ack, body, client, logger):
        ack()
        approval_id = _get_approval_id(body)
        try:
            op = _PENDING.pop(approval_id, None)
            if op is None:
                channel_id = (body.get("channel") or {}).get("id", "")
                thread_ts = (body.get("message") or {}).get("thread_ts") or (body.get("message") or {}).get("ts", "")
                if channel_id and thread_ts:
                    _post_to_thread(client, channel_id, thread_ts,
                                    "⚠️ 이미 처리되었거나 만료된 승인 요청입니다.")
                return

            channel_id = op["channel_id"]
            thread_ts = op["thread_ts"]
            _post_to_thread(client, channel_id, thread_ts,
                            "⏭ 건너뛰었습니다. Notion에 저장하지 않았습니다.")
        except Exception:
            logger.exception("kb_skip 핸들러 오류 (approval_id=%s)", approval_id)
            try:
                op_for_err = _PENDING.get(approval_id) or {}
                ch = op_for_err.get("channel_id") or (body.get("channel") or {}).get("id", "")
                ts = op_for_err.get("thread_ts") or (body.get("message") or {}).get("ts", "")
                if ch and ts:
                    _post_to_thread(client, ch, ts, "❌ 건너뜀 처리 중 오류가 발생했습니다.")
            except Exception:
                logger.exception("kb_skip 오류 메시지 전송 실패")

    # -----------------------------------------------------------------------
    # W1 RFP gate-override (Phase D Task T8) — Bolt action shims around the
    # standalone handle_w1_* helpers defined at module scope.
    # -----------------------------------------------------------------------

    @app.action("w1_force_proceed")
    def handle_w1_force_proceed_action(ack, body, client, logger):
        ack()
        approval_id = _get_approval_id(body)
        try:
            def _post(ch: str, ts: str, text: str) -> None:
                _post_to_thread(client, ch, ts, text)
            result = handle_w1_force_proceed(approval_id, post_message=_post)
            if result is None:
                channel_id = (body.get("channel") or {}).get("id", "")
                thread_ts = (body.get("message") or {}).get("thread_ts") or (body.get("message") or {}).get("ts", "")
                if channel_id and thread_ts:
                    _post_to_thread(client, channel_id, thread_ts,
                                    "⚠️ 이미 처리되었거나 만료된 강제진행 요청입니다.")
        except Exception:
            logger.exception("w1_force_proceed 핸들러 오류 (approval_id=%s)", approval_id)

    @app.action("w1_request_edit")
    def handle_w1_request_edit_action(ack, body, client, logger):
        ack()
        approval_id = _get_approval_id(body)
        try:
            def _post(ch: str, ts: str, text: str) -> None:
                _post_to_thread(client, ch, ts, text)
            result = handle_w1_request_edit(approval_id, post_message=_post)
            if result is None:
                channel_id = (body.get("channel") or {}).get("id", "")
                thread_ts = (body.get("message") or {}).get("thread_ts") or (body.get("message") or {}).get("ts", "")
                if channel_id and thread_ts:
                    _post_to_thread(client, channel_id, thread_ts,
                                    "⚠️ 이미 처리되었거나 만료된 수정 요청입니다.")
        except Exception:
            logger.exception("w1_request_edit 핸들러 오류 (approval_id=%s)", approval_id)
