"""Notion KB write-back for RFP draft backups.

Public function: record_draft(intake, draft_result, *, parent_page_id_override)

Best-effort: never raises. All Notion API errors are caught and logged as
Korean warnings. The caller's pipeline continues regardless.
"""

import logging
import os
import re
from datetime import datetime

from services import notion as _notion

_log = logging.getLogger("kimbiseo.notion_kb")

# Regex to strip URLs (including query-string secrets) from error messages
_URL_RE = re.compile(r"https?://\S+")


def _sanitize_error(msg: str) -> str:
    """Strip URLs (and embedded secrets) from an error message string."""
    return _URL_RE.sub("[url-redacted]", str(msg))


def record_draft(
    intake: dict,
    draft_result: dict,
    *,
    parent_page_id_override: str | None = None,
) -> str | None:
    """Best-effort backup of an RFP draft to Notion.

    intake: the dict returned by services.rfp_extract.extract_rfp (must contain
            at least the keys 'project_name' or '과업명', plus body content).
            Tolerate missing keys gracefully.
    draft_result: the dict returned by services.propose_pipeline.compose_hwp_draft
            with at least {"hwpx_path", "summary_md", "unsourced_ratio",
            "phase_timings_ms"}.
    parent_page_id_override: optional override; if None, reads
            os.environ.get("KIMBISEO_DRAFTS_PARENT_PAGE_ID").

    Returns the URL of the created Notion page, or None if KB write-back was
    skipped (env var unset) or failed (Notion API error). Never raises.
    """
    parent_page_id = parent_page_id_override or os.environ.get(
        "KIMBISEO_DRAFTS_PARENT_PAGE_ID", ""
    )
    if not parent_page_id:
        _log.warning(
            "KIMBISEO_DRAFTS_PARENT_PAGE_ID 미설정 — Notion KB 백업을 건너뜁니다."
        )
        return None

    try:
        # Build page title
        project_name = (
            intake.get("project_name")
            or intake.get("과업명")
            or "제목 미상"
        )
        title = f"RFP 초안: {project_name} ({datetime.now():%Y-%m-%d})"

        # Build page body
        summary_md = draft_result.get("summary_md", "")
        unsourced_ratio = draft_result.get("unsourced_ratio", 0.0)
        phase_timings = draft_result.get("phase_timings_ms", {})

        lines: list[str] = []

        if summary_md:
            lines.append(summary_md)
            lines.append("")

        # Key intake fields (optional — tolerate missing keys)
        intake_fields: list[tuple[str, str]] = [
            ("발주처", intake.get("발주처") or intake.get("client") or ""),
            ("제출 기한", intake.get("제출 기한") or intake.get("deadline") or ""),
            ("예상 예산", intake.get("예상 예산") or intake.get("budget_amount") or ""),
        ]
        intake_lines = [
            f"- **{label}:** {value}"
            for label, value in intake_fields
            if value
        ]
        if intake_lines:
            lines.append("## 입찰 정보")
            lines.extend(intake_lines)
            lines.append("")

        # Metrics
        lines.append("## 생성 지표")
        lines.append(f"- **미인용 비율:** {unsourced_ratio:.2%}")
        if phase_timings:
            timing_parts = ", ".join(
                f"{k}={v}ms" for k, v in phase_timings.items()
            )
            lines.append(f"- **단계별 소요 시간:** {timing_parts}")
        lines.append("")

        lines.append("---")
        lines.append("*자동 생성 — 김비서*")

        markdown_body = "\n".join(lines)

        resp = _notion.create_page(
            parent_page_id=parent_page_id,
            title=title,
            markdown_body=markdown_body,
        )
        return resp.get("url") or None

    except Exception as e:
        safe_msg = _sanitize_error(f"{type(e).__name__}: {e}")
        _log.warning("Notion KB 백업 실패: %s", safe_msg)
        return None
