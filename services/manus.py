"""Thin HTTP client for delegating tasks to Manus.

Manus is an external autonomous research service. Per the kimbiseo
architecture, Manus handles 경쟁사/아이템 발굴 and 정부 과제 검색/정리,
writing results back to Notion. Kimbiseo's only job is to trigger
Manus tasks via this thin wrapper — no Manus internals here.

Env vars (required when this tool is called):
- MANUS_API_URL: Full POST endpoint (e.g., https://api.manus.im/v1/tasks)
- MANUS_API_KEY: Bearer token

If your Manus deployment uses a different auth header or request shape,
adjust the payload+headers below to match. The public function signature
stays the same.
"""

import logging
import os
import requests

_log = logging.getLogger("kimbiseo.manus")

_TIMEOUT_S = 30


def delegate_task(
    task_type: str,
    prompt: str,
    notion_target_db: str | None = None,
) -> dict:
    """Send a task to Manus and return its tracking handle.

    Args:
        task_type: One of 'competitor_research', 'government_task_search', or 'general'.
                   Manus uses this to pick a research strategy.
        prompt: Korean description of what Manus should do.
        notion_target_db: Optional Notion data_source_id where Manus should write results.
                          If None, Manus writes to its default workspace location.

    Returns:
        Dict with manus_task_id, status_url, estimated_completion.

    Raises:
        RuntimeError: If env vars are missing or Manus returns an error.
                      Error messages are sanitized to strip token/URL leakage.
    """
    api_url = os.environ.get("MANUS_API_URL")
    api_key = os.environ.get("MANUS_API_KEY")

    if not api_url or not api_key:
        raise RuntimeError(
            "Manus 통합이 설정되지 않았습니다. "
            "MANUS_API_URL과 MANUS_API_KEY 환경변수를 확인하세요."
        )

    payload = {"task_type": task_type, "prompt": prompt}
    if notion_target_db:
        payload["notion_target_db"] = notion_target_db

    _log.info(f"manus.delegate_task START type={task_type} prompt={prompt[:60]!r}")

    try:
        resp = requests.post(
            api_url,
            json=payload,
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=_TIMEOUT_S,
        )
        resp.raise_for_status()
        data = resp.json()
        _log.info(f"manus.delegate_task OK id={data.get('id', 'unknown')}")
        return {
            "manus_task_id": data.get("id", "unknown"),
            "status_url": data.get("status_url", ""),
            "estimated_completion": data.get("estimated_completion", "unknown"),
        }
    except requests.exceptions.RequestException as e:
        sanitized = str(e).replace(api_url, "[manus-api-url]").replace(api_key, "[redacted]")
        _log.warning(f"manus.delegate_task FAILED: {sanitized}")
        raise RuntimeError(f"Manus 호출 실패: {sanitized}") from None
