"""Block Kit 질문 버튼 리스너.

ask_user_question 도구가 options 목록과 함께 호출될 때 봇이 버튼 블록을
Slack에 게시합니다. 사용자가 버튼을 클릭하거나 모달에 직접 입력하면 이
모듈의 핸들러가 해당 이벤트를 처리하여 에이전트 루프를 재개합니다.

등록되는 핸들러:
  akq_option       — 선택지 버튼 클릭
  akq_other        — '직접 입력' 버튼 클릭 (모달 열기)
  akq_other_modal  — 모달 제출 (자유 입력 텍스트 처리)
"""

import logging
import re
from typing import Any

from services import question_blocks as _qb_mod
from services.agent import run as agent_run, BLOCKS_POSTED_SENTINEL
from services.slack_feedback import run_with_heartbeat

_log = logging.getLogger("kimbiseo.questions")


def _post_to_thread(client: Any, channel_id: str, thread_ts: str, text: str) -> None:
    """원본 스레드에 메시지를 게시합니다."""
    client.chat_postMessage(channel=channel_id, thread_ts=thread_ts, text=text)


def _run_agent_in_thread(
    client: Any,
    channel_id: str,
    thread_ts: str,
    user_text: str,
) -> None:
    """에이전트를 실행하고 응답을 스레드에 게시합니다.

    에이전트가 BLOCKS_POSTED_SENTINEL을 반환한 경우(즉, 에이전트 자체가
    버튼 블록을 직접 게시한 경우)에는 중복 게시를 피하기 위해 say()를
    호출하지 않습니다.
    """
    def _say(msg: str) -> None:
        _post_to_thread(client, channel_id, thread_ts, msg)

    answer = run_with_heartbeat(
        _say,
        lambda: agent_run(
            user_text=user_text,
            thread_ts=thread_ts,
            channel_id=channel_id,
            slack_client=client,
        ),
    )
    if answer != BLOCKS_POSTED_SENTINEL:
        _post_to_thread(client, channel_id, thread_ts, answer)


def register_questions(app) -> None:
    """세 개의 Bolt 핸들러를 앱에 등록합니다.

    - @app.action("akq_option")       — 선택지 버튼 클릭
    - @app.action("akq_other")        — '직접 입력' 버튼 → 모달 열기
    - @app.view("akq_other_modal")    — 모달 제출
    """

    @app.action(re.compile(_qb_mod.OPTION_ACTION_ID_RE))
    def handle_akq_option(ack, body, client, logger):
        ack()
        # body["actions"][0]["value"] 형식: "{qid}:{idx}"
        raw_value = (body.get("actions") or [{}])[0].get("value", "")
        qid, _, raw_idx = raw_value.partition(":")
        channel_id: str = ""
        thread_ts: str = ""
        try:
            entry = _qb_mod.pop_pending_question(qid)
            if entry is None:
                # 이미 처리됐거나 만료된 질문
                channel_id = (body.get("channel") or {}).get("id", "")
                thread_ts = (
                    (body.get("message") or {}).get("thread_ts")
                    or (body.get("message") or {}).get("ts", "")
                )
                if channel_id and thread_ts:
                    _post_to_thread(
                        client, channel_id, thread_ts,
                        "⚠️ 이미 처리되었거나 만료된 질문입니다.",
                    )
                return

            channel_id = entry["channel_id"]
            thread_ts = entry["thread_ts"]
            question = entry["question"]
            options: list[str] = entry["options"]

            idx = int(raw_idx)
            label = options[idx]

            # 원본 버튼 메시지를 '선택 완료' 상태로 업데이트하여 중복 클릭 방지
            msg_ts = (body.get("message") or {}).get("ts", "")
            if msg_ts:
                selected_blocks = [
                    {"type": "section", "text": {"type": "mrkdwn", "text": question}},
                    {
                        "type": "section",
                        "text": {
                            "type": "mrkdwn",
                            "text": f"✅ 선택: *{label}*",
                        },
                    },
                ]
                try:
                    client.chat_update(
                        channel=channel_id,
                        ts=msg_ts,
                        text=question,
                        blocks=selected_blocks,
                    )
                except Exception:
                    logger.exception("akq_option: 원본 메시지 업데이트 실패 (qid=%s)", qid)

            # 선택된 답변을 스레드에 확인 메시지로 게시
            _post_to_thread(
                client, channel_id, thread_ts,
                f"✅ 선택하신 답변: *{label}*",
            )

            # 선택된 라벨로 에이전트 재개
            _run_agent_in_thread(client, channel_id, thread_ts, label)

        except Exception:
            logger.exception("akq_option 핸들러 오류 (qid=%s)", qid)
            try:
                if channel_id and thread_ts:
                    _post_to_thread(
                        client, channel_id, thread_ts,
                        "❌ 선택 처리 중 오류가 발생했습니다.",
                    )
            except Exception:
                logger.exception("akq_option 오류 메시지 전송 실패")

    @app.action("akq_other")
    def handle_akq_other(ack, body, client, logger):
        ack()
        qid = (body.get("actions") or [{}])[0].get("value", "")
        channel_id: str = ""
        thread_ts: str = ""
        try:
            entry = _qb_mod.peek_pending_question(qid)
            if entry is None:
                channel_id = (body.get("channel") or {}).get("id", "")
                thread_ts = (
                    (body.get("message") or {}).get("thread_ts")
                    or (body.get("message") or {}).get("ts", "")
                )
                if channel_id and thread_ts:
                    _post_to_thread(
                        client, channel_id, thread_ts,
                        "⚠️ 이미 처리되었거나 만료된 질문입니다.",
                    )
                return

            channel_id = entry["channel_id"]
            thread_ts = entry["thread_ts"]

            view_payload = _qb_mod.build_other_modal(qid, entry["question"])
            try:
                client.views_open(trigger_id=body["trigger_id"], view=view_payload)
            except Exception:
                # 모달 열기에 실패하면 사용자는 다시 시도할 방법이 없으므로
                # 보류 중인 질문을 정리하여 등록부 누수를 방지합니다. 그리고
                # 외부 try/except로 에러 메시지를 게시할 수 있도록 다시 raise.
                _qb_mod.pop_pending_question(qid)
                raise

        except Exception:
            logger.exception("akq_other 핸들러 오류 (qid=%s)", qid)
            try:
                if channel_id and thread_ts:
                    _post_to_thread(
                        client, channel_id, thread_ts,
                        "❌ 직접 입력 처리 중 오류가 발생했습니다.",
                    )
            except Exception:
                logger.exception("akq_other 오류 메시지 전송 실패")

    @app.view("akq_other_modal")
    def handle_akq_other_modal(ack, body, client, logger):
        ack()
        qid = (body.get("view") or {}).get("private_metadata", "")
        channel_id: str = ""
        thread_ts: str = ""
        try:
            # 사용자가 입력한 텍스트 추출
            state_values = (
                (body.get("view") or {})
                .get("state", {})
                .get("values", {})
            )
            user_text: str = (
                state_values
                .get("akq_other_input_block", {})
                .get("akq_other_input", {})
                .get("value", "") or ""
            ).strip()

            entry = _qb_mod.pop_pending_question(qid)
            if entry is None:
                # 모달은 이미 닫혔으므로 Slack UI에 오류를 표시할 수 없음
                logger.warning("akq_other_modal: qid=%s 는 이미 처리됐거나 만료됨", qid)
                return

            channel_id = entry["channel_id"]
            thread_ts = entry["thread_ts"]

            # 사용자가 입력한 텍스트를 스레드에 에코
            _post_to_thread(
                client, channel_id, thread_ts,
                f"✏️ 직접 입력: *{user_text}*",
            )

            # 입력된 텍스트로 에이전트 재개
            _run_agent_in_thread(client, channel_id, thread_ts, user_text)

        except Exception:
            logger.exception("akq_other_modal 핸들러 오류 (qid=%s)", qid)
            try:
                if channel_id and thread_ts:
                    _post_to_thread(
                        client, channel_id, thread_ts,
                        "❌ 입력 처리 중 오류가 발생했습니다.",
                    )
            except Exception:
                logger.exception("akq_other_modal 오류 메시지 전송 실패")
