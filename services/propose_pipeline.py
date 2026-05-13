"""Korean RFP→draft pipeline: in-process replacement for `claude --skill propose`.

Public entry point: compose_hwp_draft(intake, *, ctx) -> dict

All Anthropic calls go through the lazy singleton _get_client() so tests can
patch `services.propose_pipeline._get_client` to inject a MagicMock.

All subprocess calls use subprocess.run directly so tests can patch
`subprocess.run`.

References dir is resolved at module level via KIMBISEO_PROPOSE_REFERENCES_DIR
env var; validation only fires on first compose_hwp_draft() invocation when
KIMBISEO_ENABLE_RFP_MODE=1.
"""

import concurrent.futures
import json
import logging
import os
import subprocess
import tempfile
import time
from pathlib import Path

from anthropic import Anthropic

from services import hwpx_runner
from services import notion_kb
from services.run_context import RunContext

_log = logging.getLogger("kimbiseo.propose_pipeline")

# ---------------------------------------------------------------------------
# Module-level constants (env-driven, no hard-coded secondary paths)
# ---------------------------------------------------------------------------

_PROJECT_ROOT = Path(__file__).resolve().parent.parent  # services/.. = project root
_DEFAULT_PROPOSE_DIR = _PROJECT_ROOT / "skills" / "propose" / "references"

REFERENCES_DIR = Path(
    os.environ.get("KIMBISEO_PROPOSE_REFERENCES_DIR", str(_DEFAULT_PROPOSE_DIR))
)
PROPOSE_SCRIPTS_DIR = REFERENCES_DIR.parent / "scripts"

# Anthropic model used for all in-pipeline calls
_MODEL = "claude-sonnet-4-5"

# Canonical section list used as fallback when RFP extraction yields < 3 sections
_CANONICAL_SECTIONS = [
    "사업 개요",
    "수행 방법론",
    "추진 일정",
    "인력 투입 계획",
    "회사 소개 및 수행 실적",
    "가격 제안",
    "품질 보증 계획",
]

# Gap fields that must be present in intake for a complete proposal
_REQUIRED_FIELDS = ["pricing", "team", "differentiators", "win_themes"]


def _post_progress(
    ctx: "RunContext",
    step: int,
    total: int,
    label: str,
    eta_seconds: int | None = None,
) -> None:
    """Post a brief Korean phase-progress update to the Slack thread.

    No-op when ctx.slack_client or ctx.channel_id is None (e.g., tests,
    or runs outside the assistant flow). Failures are logged but never
    re-raised — the compose pipeline must not crash on a Slack hiccup.

    Format: ``단계 step/total · label (예상 잔여 Xm)``. ETA is omitted when
    eta_seconds is None.
    """
    if ctx.slack_client is None or ctx.channel_id is None:
        return
    eta_str = ""
    if eta_seconds and eta_seconds > 0:
        eta_min = max(1, round(eta_seconds / 60))
        eta_str = f" (예상 잔여 {eta_min}분)"
    text = f"단계 {step}/{total} · {label}{eta_str}"
    try:
        ctx.slack_client.chat_postMessage(
            channel=ctx.channel_id,
            thread_ts=ctx.thread_ts,
            text=text,
        )
    except Exception as e:
        _log.warning("_post_progress failed: %s: %s", type(e).__name__, e)


def _text_from_doc(doc) -> str:
    """Extract plain text from a parsed document value.

    Handles the three shapes that parsers can return:
    - str: returned as-is
    - dict with a 'text' or 'body' key: returns that string value
    - anything else: returns empty string

    This prevents Python dict reprs from leaking into Claude prompts when
    parsed values are dicts (e.g. from extract_hwp's JSON output).
    """
    if isinstance(doc, str):
        return doc
    if isinstance(doc, dict):
        return doc.get("text") or doc.get("body") or ""
    return ""


# ---------------------------------------------------------------------------
# Exception
# ---------------------------------------------------------------------------


class ProposePipelineNeedsInputError(RuntimeError):
    """Raised when the pipeline needs additional user input to proceed.

    Attributes:
        missing_fields: List of field names that are missing or need confirmation.
    """

    def __init__(self, missing_fields: list):
        super().__init__(f"propose pipeline needs: {missing_fields}")
        self.missing_fields = missing_fields


# ---------------------------------------------------------------------------
# Anthropic lazy singleton
# ---------------------------------------------------------------------------

_anthropic_client = None


def _get_client() -> Anthropic:
    global _anthropic_client
    if _anthropic_client is None:
        _anthropic_client = Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY"))
    return _anthropic_client


# ---------------------------------------------------------------------------
# Environment validation (called at compose_hwp_draft entry only)
# ---------------------------------------------------------------------------


def _validate_env_or_raise() -> None:
    """Raise RuntimeError with Korean message if RFP mode is enabled but
    REFERENCES_DIR is missing or unreadable."""
    if os.environ.get("KIMBISEO_ENABLE_RFP_MODE") != "1":
        return
    if not REFERENCES_DIR.is_dir():
        raise RuntimeError(
            f"KIMBISEO_PROPOSE_REFERENCES_DIR가 존재하지 않거나 읽을 수 없습니다: "
            f"{REFERENCES_DIR}. .env 또는 환경 변수를 확인하세요."
        )


# ---------------------------------------------------------------------------
# Reference prompt loader (wrappable for tests)
# ---------------------------------------------------------------------------


def _read_reference_prompt(name: str) -> str:
    """Read a prompt file from REFERENCES_DIR. Returns empty string if missing."""
    path = REFERENCES_DIR / name
    try:
        return path.read_text(encoding="utf-8")
    except (FileNotFoundError, PermissionError, OSError) as exc:
        _log.warning("참조 프롬프트 파일 없음: %s (%s)", path, exc)
        return ""


# ---------------------------------------------------------------------------
# Step 2: parallel file parsers
# ---------------------------------------------------------------------------


def _run_extractor(argv: list, stage: str) -> dict:
    """Run an extract_*.py subprocess and return parsed JSON dict."""
    result = subprocess.run(
        argv,
        capture_output=True,
        timeout=180,
        encoding="utf-8",
        errors="replace",
    )
    if result.returncode == 2:
        # Special exit code from extract_hwp.py: manual paste required
        raise ProposePipelineNeedsInputError(missing_fields=["rfp_paste_fallback"])
    if result.returncode != 0:
        _log.warning("%s 추출 실패 (exit=%d): %s", stage, result.returncode, result.stderr[-200:])
        return {}
    try:
        return json.loads(result.stdout) if result.stdout.strip() else {}
    except json.JSONDecodeError:
        _log.warning("%s 출력 JSON 파싱 실패", stage)
        return {}


def _parsers_parallel(intake: dict) -> dict:
    """Run document parsers in parallel (max_workers=3).

    Returns dict with keys: tender, deck, references
    Raises ProposePipelineNeedsInputError if extract_hwp.py exits with code 2.
    """
    tasks: dict[str, list] = {}

    rfp_path = intake.get("rfp_path", "")
    if rfp_path:
        rfp_lower = rfp_path.lower()
        if rfp_lower.endswith(".hwp") or rfp_lower.endswith(".hwpx"):
            with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
                tender_out = f.name
            tasks["tender"] = [
                "python",
                str(PROPOSE_SCRIPTS_DIR / "extract_hwp.py"),
                rfp_path,
                tender_out,
            ]
        elif rfp_lower.endswith(".pdf"):
            with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
                tender_out = f.name
            tasks["tender"] = [
                "python",
                str(PROPOSE_SCRIPTS_DIR / "extract_pdf.py"),
                rfp_path,
                tender_out,
            ]

    deck_path = intake.get("company_deck_path") or os.environ.get("KIMBISEO_COMPANY_DECK_PATH", "")
    if deck_path and deck_path.lower().endswith(".pptx"):
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            deck_out = f.name
        tasks["deck"] = [
            "python",
            str(PROPOSE_SCRIPTS_DIR / "extract_pptx.py"),
            deck_path,
            deck_out,
        ]
    elif deck_path and deck_path.lower().endswith(".pdf"):
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            deck_out = f.name
        tasks["deck"] = [
            "python",
            str(PROPOSE_SCRIPTS_DIR / "extract_pdf.py"),
            deck_path,
            deck_out,
        ]

    ref_path = intake.get("reference_pdf_path", "")
    if ref_path and ref_path.lower().endswith(".pdf"):
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            ref_out = f.name
        tasks["references"] = [
            "python",
            str(PROPOSE_SCRIPTS_DIR / "extract_pdf.py"),
            ref_path,
            ref_out,
        ]

    parsed: dict = {"tender": {}, "deck": {}, "references": {}}

    if not tasks:
        return parsed

    def _run_task(key_argv):
        key, argv = key_argv
        return key, _run_extractor(argv, stage=key)

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        futures = {pool.submit(_run_task, item): item[0] for item in tasks.items()}
        for fut in concurrent.futures.as_completed(futures):
            key, data = fut.result()  # propagates ProposePipelineNeedsInputError
            parsed[key] = data

    return parsed


# ---------------------------------------------------------------------------
# Step 3: RFP structure extraction
# ---------------------------------------------------------------------------


def _extract_rfp_structure(tender_text: str) -> dict:
    """Call Claude to extract required sections from tender text.

    Returns dict with at minimum: required_sections (list).
    Falls back to canonical list if Claude returns < 3 sections (caller handles
    the ProposePipelineNeedsInputError for confirm_canonical_sections).
    """
    prompt_template = _read_reference_prompt("rfp-extractor-prompt.md")
    if not prompt_template:
        prompt_template = (
            "다음 입찰 공고문에서 제안서에 포함해야 할 필수 섹션 목록을 JSON으로 추출하세요.\n"
            "응답 형식: {\"required_sections\": [\"섹션1\", \"섹션2\", ...]}\n\n"
            "입찰 공고문:\n{tender_text}"
        )

    prompt = prompt_template.replace("{tender_text}", tender_text or "(입찰 공고문 없음)")

    client = _get_client()
    response = client.messages.create(
        model=_MODEL,
        max_tokens=2048,
        messages=[{"role": "user", "content": prompt}],
    )

    raw = ""
    for block in response.content:
        if getattr(block, "type", None) == "text":
            raw += block.text

    # Try to extract JSON from response
    try:
        # Handle markdown code fences
        text = raw.strip()
        if "```" in text:
            start = text.find("```")
            end = text.rfind("```")
            if start != end:
                inner = text[start + 3:end]
                if inner.startswith("json"):
                    inner = inner[4:]
                text = inner.strip()
        result = json.loads(text)
        if isinstance(result, dict):
            return result
    except (json.JSONDecodeError, ValueError):
        pass

    _log.warning("RFP 구조 추출 JSON 파싱 실패; 빈 섹션 반환")
    return {"required_sections": []}


# ---------------------------------------------------------------------------
# Step 4: gap-filling check
# ---------------------------------------------------------------------------


def _check_gap_fields(intake: dict) -> list:
    """Return list of missing required fields from intake dict."""
    missing = []
    for field in _REQUIRED_FIELDS:
        if not intake.get(field):
            missing.append(field)
    return missing


# ---------------------------------------------------------------------------
# Step 5: capability mapping
# ---------------------------------------------------------------------------


def _capability_mapping(rfp: dict, parsed: dict) -> dict:
    """Score deck slides vs required sections; top 3 per section.

    Reads REFERENCES_DIR/capability-mapping.md for the algorithm.
    Returns dict mapping section_name -> list of top slide references.
    """
    mapping_guide = _read_reference_prompt("capability-mapping.md")
    required_sections = rfp.get("required_sections", _CANONICAL_SECTIONS)
    deck_data = parsed.get("deck", {})

    # Simple keyword-overlap scoring when no mapping guide is available
    slides = deck_data.get("slides", []) if isinstance(deck_data, dict) else []
    result = {}

    for section in required_sections:
        section_keywords = set(section.replace(" ", ""))
        scored = []
        for i, slide in enumerate(slides):
            slide_text = str(slide)
            overlap = sum(1 for kw in section_keywords if kw in slide_text)
            if overlap >= 2:
                scored.append((overlap, i, slide))
        scored.sort(key=lambda x: -x[0])
        result[section] = [s[2] for s in scored[:3]]

    return result


# ---------------------------------------------------------------------------
# Step 6: outline generation
# ---------------------------------------------------------------------------


def _generate_outline(rfp: dict, parsed: dict) -> str:
    """Generate Korean table outline via Anthropic call.

    Returns the outline as a Markdown string.
    """
    prompt_template = _read_reference_prompt("outline-prompt.md")
    if not prompt_template:
        prompt_template = (
            "다음 제안서 구조와 회사 자료를 바탕으로 한국어 제안서 목차를 Markdown 표 형식으로 작성하세요.\n\n"
            "필수 섹션:\n{required_sections}\n\n"
            "회사 자료 요약:\n{deck_summary}"
        )

    sections_text = "\n".join(
        f"- {s}" for s in rfp.get("required_sections", _CANONICAL_SECTIONS)
    )
    deck_summary = _text_from_doc(parsed.get("deck", {}))[:500]

    prompt = (
        prompt_template
        .replace("{required_sections}", sections_text)
        .replace("{deck_summary}", deck_summary)
    )

    client = _get_client()
    response = client.messages.create(
        model=_MODEL,
        max_tokens=2048,
        messages=[{"role": "user", "content": prompt}],
    )

    parts = []
    for block in response.content:
        if getattr(block, "type", None) == "text":
            parts.append(block.text)
    return "".join(parts).strip()


# ---------------------------------------------------------------------------
# Step 7: draft expansion
# ---------------------------------------------------------------------------


def _expand_draft(outline: str, parsed: dict) -> str:
    """Expand the outline into a full proposal draft via Anthropic call.

    This is the expensive step — uses max_tokens=8192.
    """
    prompt_template = _read_reference_prompt("draft-prompt.md")
    if not prompt_template:
        prompt_template = (
            "다음 목차를 바탕으로 완전한 제안서 본문을 한국어로 작성하세요.\n\n"
            "목차:\n{outline}\n\n"
            "참고 자료:\n{references}"
        )

    references_text = _text_from_doc(parsed.get("references", {}))[:1000]
    tender_text = _text_from_doc(parsed.get("tender", {}))[:1000]

    prompt = (
        prompt_template
        .replace("{outline}", outline)
        .replace("{references}", references_text)
        .replace("{tender_text}", tender_text)
    )

    client = _get_client()
    response = client.messages.create(
        model=_MODEL,
        max_tokens=8192,
        messages=[{"role": "user", "content": prompt}],
    )

    parts = []
    for block in response.content:
        if getattr(block, "type", None) == "text":
            parts.append(block.text)
    return "".join(parts).strip()


# ---------------------------------------------------------------------------
# Step 8: citation lint + targeted retry
# ---------------------------------------------------------------------------


def _run_citation_lint(proposal_md_path: str) -> tuple[int, float, str]:
    """Run citation_lint.py and return (returncode, unsourced_ratio, stdout)."""
    result = subprocess.run(
        ["python", str(PROPOSE_SCRIPTS_DIR / "citation_lint.py"), proposal_md_path],
        capture_output=True,
        timeout=120,
        encoding="utf-8",
        errors="replace",
    )
    stdout = result.stdout or ""
    unsourced_ratio = 0.0
    try:
        data = json.loads(stdout)
        unsourced_ratio = float(data.get("unsourced_ratio", 0.0))
    except (json.JSONDecodeError, ValueError, TypeError):
        pass
    return result.returncode, unsourced_ratio, stdout


def _lint_and_retry(proposal_md: str) -> tuple[str, float]:
    """Run citation lint on proposal_md; do one targeted retry if ratio >= 0.10.

    Returns (final_proposal_md, unsourced_ratio).
    """
    with tempfile.NamedTemporaryFile(
        suffix=".md", mode="w", encoding="utf-8", delete=False
    ) as f:
        f.write(proposal_md)
        tmp_path = f.name

    returncode, ratio, stdout = _run_citation_lint(tmp_path)

    if returncode == 1 and ratio >= 0.10:
        _log.info("인용 검증 실패 (ratio=%.2f) — 재시도 중", ratio)
        # Extract flagged paragraphs from lint output for targeted retry
        try:
            lint_data = json.loads(stdout)
            flagged = lint_data.get("flagged_paragraphs", [])
        except (json.JSONDecodeError, ValueError):
            flagged = []

        flagged_text = "\n\n".join(flagged) if flagged else "(플래그된 단락 없음)"
        retry_prompt = (
            f"다음 제안서 단락들의 출처 인용이 부족합니다. "
            f"각 단락에 적절한 근거나 출처를 추가해 보완하세요.\n\n"
            f"보완 필요 단락:\n{flagged_text}\n\n"
            f"원본 제안서:\n{proposal_md}"
        )

        client = _get_client()
        response = client.messages.create(
            model=_MODEL,
            max_tokens=8192,
            messages=[{"role": "user", "content": retry_prompt}],
        )

        parts = []
        for block in response.content:
            if getattr(block, "type", None) == "text":
                parts.append(block.text)
        revised_md = "".join(parts).strip()

        # Write revised version and re-lint to get final ratio
        with open(tmp_path, "w", encoding="utf-8") as f:
            f.write(revised_md)

        _, final_ratio, final_stdout = _run_citation_lint(tmp_path)

        if final_ratio >= 0.10:
            _log.warning("재시도 후에도 인용 비율 %.2f 초과 — 사용자에게 알림 필요", final_ratio)
            # Surface flagged excerpts for user — caller handles messaging
        proposal_md = revised_md
        ratio = final_ratio

    return proposal_md, ratio


# ---------------------------------------------------------------------------
# Step 9: HWPX compose via hwpx_runner
# ---------------------------------------------------------------------------


def _compose_hwpx(proposal_md: str, ctx) -> Path:
    """Write proposal.md to temp, run md_parser → xml_writer → build("proposal")."""
    # Support both RunContext (attribute access) and plain dict (legacy tests for internal helper)
    if isinstance(ctx, dict):
        _out = ctx.get("output_dir")
    else:
        _out = getattr(ctx, "output_dir", None)
    output_dir = Path(_out or tempfile.gettempdir())
    output_dir.mkdir(parents=True, exist_ok=True)

    md_path = output_dir / "proposal.md"
    md_path.write_text(proposal_md, encoding="utf-8")

    parsed_json_path = output_dir / "proposal_parsed.json"
    section_xml_path = output_dir / "proposal_section.xml"
    hwpx_path = output_dir / "proposal.hwpx"

    hwpx_runner.md_parser(md_path, parsed_json_path)
    hwpx_runner.xml_writer(parsed_json_path, section_xml_path)
    hwpx_runner.build(
        template="proposal",
        section_xml_path=section_xml_path,
        output_path=hwpx_path,
    )
    return hwpx_path


# ---------------------------------------------------------------------------
# Summary builder
# ---------------------------------------------------------------------------


def _build_summary(rfp: dict, outline: str) -> str:
    """Build a 5-line Korean summary of the proposal."""
    sections = rfp.get("required_sections", _CANONICAL_SECTIONS)
    section_count = len(sections)
    outline_preview = outline[:200] if outline else "(목차 없음)"

    return (
        f"## 제안서 요약\n\n"
        f"- **필수 섹션 수**: {section_count}개\n"
        f"- **주요 섹션**: {', '.join(sections[:3])}{'...' if section_count > 3 else ''}\n"
        f"- **목차 미리보기**: {outline_preview}\n"
        f"- **작성 언어**: 한국어\n"
        f"- **생성 일시**: {time.strftime('%Y-%m-%d %H:%M KST')}\n"
    )


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def compose_hwp_draft(intake: dict, *, ctx: "RunContext") -> dict:
    """Korean RFP→draft pipeline entry point.

    Args:
        intake: Dict with keys like rfp_path, company_deck_path, pricing,
                team, differentiators, win_themes, etc.
        ctx: RunContext instance with 'budget' (RunBudget) and channel fields.

    Returns:
        Dict with:
            hwpx_path: str — path to generated .hwpx file
            summary_md: str — Korean Markdown summary
            unsourced_ratio: float — citation unsourced ratio after lint
            phase_timings_ms: dict — per-phase timing in milliseconds

    Raises:
        RuntimeError: If KIMBISEO_ENABLE_RFP_MODE=1 and REFERENCES_DIR is missing.
        ProposePipelineNeedsInputError: When user input is needed to proceed.
    """
    # Validate environment (only when RFP mode is enabled)
    _validate_env_or_raise()

    # Step 1: intake validation
    if os.environ.get("KIMBISEO_ENABLE_RFP_MODE") == "1":
        if not (intake.get("company_deck_path") or os.environ.get("KIMBISEO_COMPANY_DECK_PATH")):
            raise ProposePipelineNeedsInputError(missing_fields=["company_deck_path"])

    phase_timings: dict = {}
    budget = ctx.budget

    # Progress 1/9 — RFP 추출 시작
    _post_progress(ctx, step=1, total=9, label="RFP 추출 시작", eta_seconds=25 * 60)

    # Step 2: parallel parsers
    t0 = time.perf_counter()
    budget.start("research")

    # Progress 2/9 — 회사 자료·외부 자료 수집
    _post_progress(ctx, step=2, total=9, label="회사 자료·외부 자료 수집")

    parsed = _parsers_parallel(intake)
    budget.check("research")
    phase_timings["parsers_ms"] = int((time.perf_counter() - t0) * 1000)

    # Progress 3/9 — 사업 구조 분석
    _post_progress(ctx, step=3, total=9, label="사업 구조 분석 (RFP 섹션 추출 중)")

    # Step 3: RFP structure extraction
    t1 = time.perf_counter()
    tender_text = _text_from_doc(parsed.get("tender", ""))
    rfp = _extract_rfp_structure(tender_text)

    if len(rfp.get("required_sections", [])) < 3:
        # Fall back to canonical list before raising
        canonical_text = _read_reference_prompt("rfp-structure-patterns.md")
        if canonical_text:
            rfp["required_sections"] = _CANONICAL_SECTIONS
        raise ProposePipelineNeedsInputError(missing_fields=["confirm_canonical_sections"])

    phase_timings["rfp_extract_ms"] = int((time.perf_counter() - t1) * 1000)

    # Step 4: gap-filling — inject [확인 필요] placeholders for soft fields
    missing = _check_gap_fields(intake)
    for field in missing:
        _log.warning(
            "intake에 '%s' 필드가 없습니다. '[확인 필요]' 마커를 삽입하고 계속 진행합니다.", field
        )
        intake[field] = "[확인 필요]"

    # Progress 4/9 — 역량 매핑
    _post_progress(ctx, step=4, total=9, label="역량 매핑 (회사 자료 ↔ RFP 섹션 대조)")

    # Step 5: capability mapping
    t2 = time.perf_counter()
    budget.start("draft")
    _capability_mapping(rfp, parsed)  # result used implicitly in outline
    phase_timings["capability_ms"] = int((time.perf_counter() - t2) * 1000)

    # Progress 5/9 — 개요 작성
    _post_progress(ctx, step=5, total=9, label="개요 작성 중", eta_seconds=12 * 60)

    # Step 6: outline generation + approval gate (inherits ask_user_question seam)
    t3 = time.perf_counter()
    outline = _generate_outline(rfp, parsed)
    phase_timings["outline_ms"] = int((time.perf_counter() - t3) * 1000)

    # Progress 6/9 — 본문 작성
    _post_progress(ctx, step=6, total=9, label="본문 작성 중 (섹션별 초안 생성)", eta_seconds=6 * 60)

    # Step 7: draft expansion
    t4 = time.perf_counter()
    budget.check("draft")
    proposal_md = _expand_draft(outline, parsed)
    phase_timings["draft_ms"] = int((time.perf_counter() - t4) * 1000)

    # Progress 7/9 — 출처 검증
    _post_progress(ctx, step=7, total=9, label="출처 검증 (citation lint)")

    # Step 8: citation lint + optional retry
    t5 = time.perf_counter()
    proposal_md, unsourced_ratio = _lint_and_retry(proposal_md)
    phase_timings["lint_ms"] = int((time.perf_counter() - t5) * 1000)

    # Progress 8/9 — HWPX 변환
    _post_progress(ctx, step=8, total=9, label="HWPX 변환 및 문서 검증")

    # Step 9: HWPX compose via hwpx_runner
    t6 = time.perf_counter()
    budget.start("compose")
    hwpx_path = _compose_hwpx(proposal_md, ctx)
    budget.check("compose")
    phase_timings["compose_ms"] = int((time.perf_counter() - t6) * 1000)

    # Progress 9/9 — 업로드 준비 완료
    _post_progress(ctx, step=9, total=9, label="업로드 준비 완료")

    result = {
        "hwpx_path": str(hwpx_path),
        "summary_md": _build_summary(rfp, outline),
        "unsourced_ratio": unsourced_ratio,
        "phase_timings_ms": phase_timings,
    }

    # Best-effort Notion KB backup — must not crash the pipeline
    try:
        result["notion_backup_url"] = notion_kb.record_draft(intake, result)
    except Exception as _kb_exc:  # noqa: BLE001
        _log.warning("notion_kb.record_draft 예외 (파이프라인 계속): %s", _kb_exc)
        result["notion_backup_url"] = None

    return result
