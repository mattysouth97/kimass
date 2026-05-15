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
