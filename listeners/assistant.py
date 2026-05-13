"""Slack Assistant-class handlers.

This file is intentionally thin: each handler converts a Slack event into a
call to services.agent.run() and writes the result back. All LLM and Notion
logic lives in services/.
"""

import re

from slack_bolt import Assistant

from services.agent import run as agent_run
from services import projects


SUGGESTED_PROMPTS = [
    {"title": "Notion 검색", "message": "Notion에서 ___ 관련 페이지를 찾아줘"},
    {"title": "회의록 작성", "message": "방금 회의 내용을 ___ 페이지 아래에 회의록으로 저장해줘"},
    {"title": "페이지 요약", "message": "이 페이지 URL의 내용을 요약해줘: "},
]


def register_assistant(app):
    assistant = Assistant()

    @assistant.thread_started
    def handle_thread_started(say, set_suggested_prompts, logger):
        try:
            say("안녕하세요, 김비서입니다. 무엇을 도와드릴까요?")
            set_suggested_prompts(prompts=SUGGESTED_PROMPTS, title="어떻게 도와드릴까요?")
        except Exception as e:
            logger.exception(f"thread_started 핸들러 오류: {e}")

    @assistant.user_message
    def handle_user_message(payload, set_status, say, logger, context):
        try:
            set_status("생각 중…")
            user_text = payload.get("text", "")
            thread_ts = context.get("thread_ts") or payload.get("thread_ts") or payload.get("ts", "")

            # Detect owner reply to a pending awaiting_reply sync DM.
            # Must run BEFORE the sync_match regex so a reply that happens to
            # contain "프로젝트 X 업데이트" is handled as the reply, not a new trigger.
            user_id = payload.get("user", "")
            has_pending_reply = any(
                k[0] == user_id and v.get("stage") == "awaiting_reply"
                for k, v in projects.PENDING_APPROVALS.items()
            )
            if has_pending_reply:
                result = projects.process_owner_reply(
                    user_id=user_id,
                    reply_text=user_text,
                    client=app.client,
                )
                if result.get("status") == "queued_for_approval":
                    say("초안을 작성해서 보내드렸습니다. 검토 후 ✅/✏️/⏭ 중 하나를 눌러주세요.")
                elif result.get("status") == "synthesis_failed":
                    say(f"죄송합니다, 답변 분석 중 오류가 발생했습니다: {result.get('error', '')}")
                elif result.get("status") == "no_pending":
                    pass  # fall through to normal handling — race condition guard
                else:
                    return
                return

            # Project flow recognition — short-circuit the deterministic
            # "trigger full sync" path so Block Kit DMs can fire without the
            # agent loop.
            sync_match = re.search(r"프로젝트\s+(.+?)\s+(?:업데이트|동기화|sync)", user_text, re.IGNORECASE)
            if sync_match:
                project_name = sync_match.group(1).strip()
                result = projects.trigger_sync(
                    client=app.client,
                    invoking_user_id=payload.get("user", ""),
                    project_name=project_name,
                )
                say(result["message"])
                return

            answer = agent_run(user_text=user_text, thread_ts=thread_ts)
            say(answer or "응답을 생성하지 못했습니다.")
        except Exception as e:
            logger.exception(f"user_message 핸들러 오류: {e}")
            say("죄송합니다, 처리 중 오류가 발생했습니다.")

    app.assistant(assistant)
