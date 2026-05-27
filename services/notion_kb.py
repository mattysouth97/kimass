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


# === KMS writer/reader (Phase 1 — slack_integration_guidelines.md compliant) ===

import datetime as dt
import os
from dataclasses import dataclass
from typing import Optional

try:
    from notion_client import Client as _NotionClient
except ImportError:
    _NotionClient = None  # type: ignore

_KMS_CLIENT = None


def _get_client():
    """Lazy notion-client; tests monkeypatch this to a mock."""
    global _KMS_CLIENT
    if _KMS_CLIENT is None:
        if _NotionClient is None:
            raise RuntimeError("notion_client not installed")
        _KMS_CLIENT = _NotionClient(auth=os.environ["NOTION_API_KEY"])
    return _KMS_CLIENT


def _kms_db_id() -> str:
    val = os.environ.get("KIMBISEO_KMS_DB_ID")
    if not val:
        raise RuntimeError(
            "KIMBISEO_KMS_DB_ID not set. Run scripts/verify_kms_access.py for setup help."
        )
    return val


_KMS_DS_ID: str | None = None


def _kms_data_source_id() -> str:
    """Resolve KIMBISEO_KMS_DB_ID to a Notion data_source_id (Notion 2024+ API).

    Cached after first resolution. Notion replaced the legacy
    pages.create(parent={"database_id": ...}) shape with
    pages.create(parent={"data_source_id": ...}) for multi-source databases;
    the env var's name predates that change and may hold either ID type.

    Tries data_sources.retrieve first (cheap — single round trip when the env
    var is already a data_source_id, which it is in most current Notion
    workspaces). Falls back to databases.retrieve + extracting the first
    data_sources[] entry. Mirrors services.notion._resolve_data_source_id
    but uses the KMS client (which may be a test mock distinct from
    services.notion._client).
    """
    global _KMS_DS_ID
    if _KMS_DS_ID is not None:
        return _KMS_DS_ID
    db_id = _kms_db_id()
    client = _get_client()
    try:
        client.data_sources.retrieve(data_source_id=db_id)
        _KMS_DS_ID = db_id
        return _KMS_DS_ID
    except Exception:
        pass
    try:
        db = client.databases.retrieve(database_id=db_id)
        sources = db.get("data_sources", []) if isinstance(db, dict) else []
        if not sources:
            raise RuntimeError(
                f"Notion KMS object {db_id} resolves as neither data_source nor "
                f"database with data_sources. Check KIMBISEO_KMS_DB_ID."
            )
        _KMS_DS_ID = sources[0]["id"]
        return _KMS_DS_ID
    except Exception as e:
        raise RuntimeError(
            f"Failed to resolve KMS data_source_id: {_sanitize_error(str(e))}"
        ) from None


@dataclass
class KmsPage:
    id: str
    url: str
    name: str = ""


def _slug_for_multiselect(handle) -> dict:
    """Normalize a participant value into a Notion multi_select option dict."""
    if isinstance(handle, dict):
        return handle
    s = str(handle).strip().lstrip("@")
    return {"name": s[:100]}


def kms_record_slack_thread(
    *,
    name: str,
    original_link: str,
    participants: list,
    date,
    body_blocks: list,
    triggered_by: str,
) -> KmsPage:
    """Write a Slack-thread capture to KMS. AI Summary + Tags left blank for KMSLinter."""
    client = _get_client()
    ds_id = _kms_data_source_id()

    multi = [_slug_for_multiselect(p) for p in participants if p]
    properties = {
        "Name": {"title": [{"type": "text", "text": {"content": (name or "")[:200]}}]},
        "Source": {"select": {"name": "Slack"}},
        "Participants": {"multi_select": multi},
        "Date": {"date": {"start": date.isoformat() if hasattr(date, "isoformat") else str(date)}},
    }
    if original_link:
        properties["Original Link"] = {"url": original_link}

    blocks = body_blocks or []
    page = client.pages.create(
        parent={"data_source_id": ds_id},
        properties=properties,
        children=blocks[:_notion._NOTION_CHILDREN_LIMIT],
    )
    if len(blocks) > _notion._NOTION_CHILDREN_LIMIT:
        _notion._append_children_paginated(
            client, page["id"], blocks[_notion._NOTION_CHILDREN_LIMIT:],
        )
    return KmsPage(id=page["id"], url=page.get("url", ""), name=name)


def kms_record_research_session(
    *,
    name: str,
    query: str,
    tier: str,              # "normal" | "deep"
    inputs: list,           # e.g. ["Slack thread", "Web"] or ["Web", "Notion KMS"]
    triggered_by: str,      # Slack username/handle
    sources: list,          # list of {"title": str, "url": str, "snippet": str}
    raw_notes_md: str,
    original_link: str = "",
    gate_warnings: "list[str] | None" = None,  # advisory L3 gate findings, recorded into the page
) -> KmsPage:
    """Write a research-session page to KMS via the deterministic payload builder.

    Depends on services/payload_builder.py (Task 7'). Until that ships, this function
    raises ImportError when called, which is intentional — the two callsite tests are
    marked xfail until Task 7' lands.
    """
    if gate_warnings:
        # Advisory L3 findings (contradictions / unsourced citations) are
        # recorded INTO the page rather than blocking the write — the
        # divergence is evidence worth keeping. See deep_research L4.
        raw_notes_md = (raw_notes_md or "") + (
            "\n\n## ⚠️ 검증 경고 (Verification Warnings)\n"
            + "\n".join(f"- {w}" for w in gate_warnings)
            + "\n"
        )

    from services.payload_builder import build_research_session_blocks  # may not exist yet (Task 7')

    client = _get_client()
    ds_id = _kms_data_source_id()

    body_blocks = build_research_session_blocks(
        query=query, tier=tier, inputs=inputs, triggered_by=triggered_by,
        sources=sources, raw_notes_md=raw_notes_md,
    )

    participants = [
        _slug_for_multiselect(triggered_by),
        {"name": "김비서"},
    ]

    properties = {
        "Name": {"title": [{"type": "text", "text": {"content": (name or "")[:200]}}]},
        "Source": {"select": {"name": "Slack"}},
        "Participants": {"multi_select": participants},
        "Date": {"date": {"start": dt.datetime.now().isoformat()}},
    }
    if original_link:
        properties["Original Link"] = {"url": original_link}

    page = client.pages.create(
        parent={"data_source_id": ds_id},
        properties=properties,
        children=body_blocks[:_notion._NOTION_CHILDREN_LIMIT],
    )
    if len(body_blocks) > _notion._NOTION_CHILDREN_LIMIT:
        _notion._append_children_paginated(
            client, page["id"], body_blocks[_notion._NOTION_CHILDREN_LIMIT:],
        )
    return KmsPage(id=page["id"], url=page.get("url", ""), name=name)


def kms_query(filter_text: str, limit: int = 5) -> list:
    """Query KMS for pages matching a Name substring."""
    client = _get_client()
    ds_id = _kms_data_source_id()
    resp = client.data_sources.query(
        data_source_id=ds_id,
        filter={"property": "Name", "title": {"contains": filter_text}},
        page_size=limit,
    )
    out = []
    for r in resp.get("results", []):
        title_arr = r.get("properties", {}).get("Name", {}).get("title", [])
        title = title_arr[0].get("text", {}).get("content", "") if title_arr else ""
        out.append(KmsPage(id=r["id"], url=r.get("url", ""), name=title))
    return out


def kms_find_page(name_query: str) -> Optional[KmsPage]:
    """Best-match single-page lookup. Returns KmsPage or None."""
    results = kms_query(name_query, limit=1)
    return results[0] if results else None
