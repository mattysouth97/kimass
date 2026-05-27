"""
Single seam for invoking hwpx-core skill scripts via subprocess.

All external hwpx-core invocations go through this module. No other module
should call hwpx-core scripts directly.
"""

import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from typing import Literal, TYPE_CHECKING

if TYPE_CHECKING:
    from services.proposal_document import ProposalDocument

_LOG = logging.getLogger(__name__)


class HwpxValidationError(RuntimeError):
    """Raised when any hwpx-core stage fails or produces invalid output."""

    def __init__(self, stage: str, exit_code: int = 0, stderr_tail: str = ""):
        super().__init__(
            f"hwpx-core {stage} failed (exit={exit_code}): {stderr_tail[-200:]}"
        )
        self.stage = stage
        self.exit_code = exit_code
        self.stderr_tail = stderr_tail


_PROJECT_ROOT = Path(__file__).resolve().parent.parent  # services/.. = project root
_DEFAULT_HWPX_CORE_DIR = _PROJECT_ROOT / "skills" / "hwpx-core"

SKILL_DIR = Path(os.environ.get("HWPX_CORE_SKILL_DIR", str(_DEFAULT_HWPX_CORE_DIR)))


def _run(argv: list, timeout_s: int, stage: str) -> subprocess.CompletedProcess:
    """Run an hwpx-core script subprocess and raise HwpxValidationError on failure."""
    try:
        result = subprocess.run(
            argv,
            capture_output=True,
            timeout=timeout_s,
            encoding="utf-8",
            errors="replace",  # Windows cp949 protection
            # Force the child's own stdout/stderr to UTF-8. Without this,
            # analyze_template.py (which prints a Korean analysis report)
            # crashes with UnicodeEncodeError under the Windows cp949 console
            # codec — *after* it has already written its --style-map output,
            # turning a successful run into a non-zero exit.
            env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        )
    except subprocess.TimeoutExpired:
        raise HwpxValidationError(stage="timeout", exit_code=0, stderr_tail="")
    if result.returncode != 0:
        raise HwpxValidationError(
            stage=stage,
            exit_code=result.returncode,
            stderr_tail=result.stderr or "",
        )
    return result


def _validate_hwpx_output(path: Path) -> None:
    """Validate a freshly-built .hwpx file meets structural requirements.

    Checks:
    - File size > 4096 bytes
    - First 4 bytes are PK\\x03\\x04 (ZIP magic)
    - First ZIP entry is 'mimetype' with content 'application/hwp+zip'
    """
    size = path.stat().st_size
    if size < 4096:
        raise HwpxValidationError(
            stage="size",
            exit_code=0,
            stderr_tail=f"file size {size} < 4096",
        )
    with open(path, "rb") as f:
        magic = f.read(4)
    if magic != b"PK\x03\x04":
        raise HwpxValidationError(
            stage="zip_magic",
            exit_code=0,
            stderr_tail="not a ZIP file",
        )
    with zipfile.ZipFile(path) as zf:
        infos = zf.infolist()
        if not infos or infos[0].filename != "mimetype":
            first = infos[0].filename if infos else "none"
            raise HwpxValidationError(
                stage="mimetype_first",
                exit_code=0,
                stderr_tail=f"first entry: {first}",
            )
        content = zf.read("mimetype").strip()
        if content != b"application/hwp+zip":
            raise HwpxValidationError(
                stage="mimetype_content",
                exit_code=0,
                stderr_tail=content.decode("utf-8", "replace"),
            )


def build(
    *,
    output_path: Path,
    template: str | None = None,
    section_xml_path: Path | None = None,
    header_xml_path: Path | None = None,
    timeout_s: int = 300,
) -> Path:
    """Build an .hwpx file from the base template plus optional overrides.

    Mirrors build_hwpx.py's real CLI: only ``--output`` is required. With no
    ``template`` or ``section_xml_path`` this produces a bare base-template
    .hwpx — useful as the input to analyze_template() for style extraction.

    Args:
        output_path: Destination .hwpx path.
        template: Optional document-type overlay. build_hwpx.py only accepts
            gonmun|report|minutes; pass None to use the base template.
        section_xml_path: Optional section body XML to override section0.xml.
            When None, the template's own section0.xml is kept.
        header_xml_path: Optional path to header XML (overrides template header).
        timeout_s: Subprocess timeout in seconds.

    Returns:
        output_path after successful build and validation.

    Raises:
        HwpxValidationError: On subprocess failure, timeout, or invalid output.
    """
    argv = [
        sys.executable,
        str(SKILL_DIR / "scripts" / "build_hwpx.py"),
        "--output", str(output_path),
    ]
    if template is not None:
        argv += ["--template", template]
    if section_xml_path is not None:
        argv += ["--section", str(section_xml_path)]
    if header_xml_path is not None:
        argv += ["--header", str(header_xml_path)]
    _run(argv, timeout_s, stage="build")
    _validate_hwpx_output(output_path)
    validate(output_path)
    return output_path


def validate(hwpx_path: Path, *, strict: bool = False, timeout_s: int = 60) -> None:
    """Run hwpx-core validate.py against an .hwpx file.

    Args:
        hwpx_path: Path to the .hwpx file.
        strict: Pass --strict flag to the validator.
        timeout_s: Subprocess timeout in seconds.

    Raises:
        HwpxValidationError: On non-zero exit or timeout.
    """
    argv = [sys.executable, str(SKILL_DIR / "scripts" / "validate.py"), str(hwpx_path)]
    if strict:
        argv.append("--strict")
    _run(argv, timeout_s, stage="validate")


def page_guard(reference: Path, output: Path, *, timeout_s: int = 60) -> None:
    """Run hwpx-core page_guard.py to enforce page constraints.

    Args:
        reference: Reference .hwpx used as the page-count baseline.
        output: Output .hwpx to check/trim.
        timeout_s: Subprocess timeout in seconds.

    Raises:
        HwpxValidationError: On non-zero exit or timeout.
    """
    argv = [
        sys.executable,
        str(SKILL_DIR / "scripts" / "page_guard.py"),
        "--reference", str(reference),
        "--output", str(output),
    ]
    _run(argv, timeout_s, stage="page_guard")


def text_extract(
    hwpx_path: Path,
    *,
    format: Literal["plain", "markdown"] = "plain",
    timeout_s: int = 60,
) -> str:
    """Extract text content from an .hwpx file.

    Args:
        hwpx_path: Path to the .hwpx file.
        format: Output format — 'plain' or 'markdown'.
        timeout_s: Subprocess timeout in seconds.

    Returns:
        Extracted text as a string.

    Raises:
        HwpxValidationError: On non-zero exit or timeout.
    """
    argv = [sys.executable, str(SKILL_DIR / "scripts" / "text_extract.py"), str(hwpx_path)]
    if format == "markdown":
        argv.append("--markdown")
    result = _run(argv, timeout_s, stage="text_extract")
    return result.stdout


def md_parser(
    md_path: Path,
    out_parsed_json_path: Path,
    *,
    timeout_s: int = 60,
) -> Path:
    """Parse a Markdown file into a structured JSON file via hwpx-core md_parser.py.

    Args:
        md_path: Path to input Markdown file.
        out_parsed_json_path: Path where parsed JSON should be written.
        timeout_s: Subprocess timeout in seconds.

    Returns:
        out_parsed_json_path after successful parse.

    Raises:
        HwpxValidationError: On non-zero exit or timeout.
    """
    # md_parser.py's CLI is `md_parser.py [--output OUTPUT] input` — the
    # output path is an *option*, not a second positional. Passing it
    # positionally made argparse reject it ("unrecognized arguments"),
    # which surfaced as `HwpxValidationError: md_parser failed (exit=2)`.
    argv = [
        sys.executable,
        str(SKILL_DIR / "scripts" / "md_parser.py"),
        str(md_path),
        "--output", str(out_parsed_json_path),
    ]
    _run(argv, timeout_s, stage="md_parser")
    return out_parsed_json_path


def xml_writer(
    parsed_json_path: Path,
    output_xml_path: Path,
    *,
    style_config_path: Path | None = None,
    wrap_section: bool = False,
    timeout_s: int = 60,
) -> Path:
    """Convert a parsed JSON file to an HWP XML fragment via hwpx-core xml_writer.py.

    Args:
        parsed_json_path: Path to parsed JSON produced by md_parser.
        output_xml_path: Destination XML fragment path.
        style_config_path: Path to a styles JSON configuration file. xml_writer.py
            requires this (--style-config is mandatory); produce one with
            analyze_template(). Optional here only so callers that pre-supply a
            wrapped fragment can still reach the seam.
        wrap_section: When True, pass --wrap-section so the output is a complete
            <hs:sec> document body — required when the result is fed to build()
            as section_xml_path (build_hwpx --section overrides section0.xml).
        timeout_s: Subprocess timeout in seconds.

    Returns:
        output_xml_path after successful conversion.

    Raises:
        HwpxValidationError: On non-zero exit or timeout.
    """
    argv = [
        sys.executable,
        str(SKILL_DIR / "scripts" / "xml_writer.py"),
        "--input", str(parsed_json_path),
        "--output", str(output_xml_path),
    ]
    if style_config_path is not None:
        argv += ["--style-config", str(style_config_path)]
    if wrap_section:
        argv.append("--wrap-section")
    _run(argv, timeout_s, stage="xml_writer")
    return output_xml_path


def analyze_template(
    hwpx_path: Path,
    style_map_path: Path,
    *,
    timeout_s: int = 60,
) -> Path:
    """Extract a style-map JSON from an .hwpx via hwpx-core analyze_template.py.

    The style map is the --style-config input that xml_writer() requires; it
    maps logical style names (heading_1, body, bullet, table_header, …) to the
    charPr/paraPr IDs defined in the source .hwpx's header.xml.

    Args:
        hwpx_path: Source .hwpx whose styles should be extracted (e.g. a bare
            base-template .hwpx produced by build()).
        style_map_path: Destination styles JSON path.
        timeout_s: Subprocess timeout in seconds.

    Returns:
        style_map_path after a successful run.

    Raises:
        HwpxValidationError: On non-zero exit or timeout.
    """
    argv = [
        sys.executable,
        str(SKILL_DIR / "scripts" / "analyze_template.py"),
        str(hwpx_path),
        "--style-map", str(style_map_path),
    ]
    _run(argv, timeout_s, stage="analyze_template")
    return style_map_path


def image_embed(
    hwpx_path: Path,
    images_dir: Path,
    mapping: dict[str, dict[str, str]] | Path,
    out_path: Path,
    *,
    timeout_s: int = 120,
) -> Path:
    """Embed image files into an .hwpx via hwpx-core image_embedder.py.

    The image_embedder.py CLI replaces ``<!--IMAGE:imageN-->`` placeholders
    in ``Contents/section0.xml`` with ``<hp:pic>`` elements, copies the
    referenced binaries into ``BinData/``, and updates ``content.hpf``.

    Args:
        hwpx_path: Input .hwpx file whose section0.xml carries
            ``<!--IMAGE:imageN-->`` placeholders.
        images_dir: Directory containing the source PNG/JPG files. The
            mapping's ``file`` values are resolved against this directory
            when not absolute.
        mapping: Either a dict shaped like ``{"image1": {"file": "...",
            "caption": "..."}, ...}`` (serialised to a temp JSON file), or
            a Path pointing to an existing mapping JSON.
        out_path: Destination .hwpx path.
        timeout_s: Subprocess timeout in seconds.

    Returns:
        out_path after a successful embed.

    Raises:
        HwpxValidationError: On non-zero exit or timeout.
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    cleanup_mapping_path: Path | None = None
    if isinstance(mapping, Path):
        mapping_path = mapping
    else:
        # Serialise to a temp JSON file; image_embedder.py only accepts a path.
        fd, tmp_name = tempfile.mkstemp(prefix="hwpx_img_map_", suffix=".json")
        os.close(fd)
        mapping_path = Path(tmp_name)
        cleanup_mapping_path = mapping_path
        mapping_path.write_text(json.dumps(mapping, ensure_ascii=False), encoding="utf-8")

    try:
        argv = [
            sys.executable,
            str(SKILL_DIR / "scripts" / "image_embedder.py"),
            "--hwpx", str(hwpx_path),
            "--images-dir", str(images_dir),
            "--mapping", str(mapping_path),
            "--output", str(out_path),
        ]
        _run(argv, timeout_s, stage="image_embed")
    finally:
        if cleanup_mapping_path is not None:
            try:
                cleanup_mapping_path.unlink()
            except OSError:
                pass

    _validate_hwpx_output(out_path)
    return out_path


# ---------------------------------------------------------------------------
# build_document — orchestrate full HWPX render of a ProposalDocument
# ---------------------------------------------------------------------------


_SEC_ROOT_NS = (
    'xmlns:hp="http://www.hancom.co.kr/hwpml/2011/paragraph" '
    'xmlns:hc="http://www.hancom.co.kr/hwpml/2011/core" '
    'xmlns:hs="http://www.hancom.co.kr/hwpml/2011/section" '
    'xmlns:hh="http://www.hancom.co.kr/hwpml/2011/head"'
)

_ORG_CHART_SENTINEL = "<org_chart>"
_TASK_ORG_CHART_SENTINEL = "<task_org_chart>"


def _xml_escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def _para(pid: int, text: str, *, para_pr: str = "0", char_pr: str = "0") -> str:
    """Build one ``<hp:p>`` paragraph carrying a single text run."""
    safe = _xml_escape(text)
    return (
        f'<hp:p id="{pid}" paraPrIDRef="{para_pr}" styleIDRef="0" '
        'pageBreak="0" columnBreak="0" merged="0">'
        f'<hp:run charPrIDRef="{char_pr}"><hp:t>{safe}</hp:t></hp:run>'
        "</hp:p>"
    )


def _empty_para(pid: int) -> str:
    return (
        f'<hp:p id="{pid}" paraPrIDRef="0" styleIDRef="0" '
        'pageBreak="0" columnBreak="0" merged="0">'
        '<hp:run charPrIDRef="0"><hp:t/></hp:run>'
        "</hp:p>"
    )


def _page_break_para(pid: int) -> str:
    return (
        f'<hp:p id="{pid}" paraPrIDRef="0" styleIDRef="0" '
        'pageBreak="1" columnBreak="0" merged="0">'
        '<hp:run charPrIDRef="0"><hp:t/></hp:run>'
        "</hp:p>"
    )


def _build_cover_xml(doc: "ProposalDocument", pid_base: int = 6000000001) -> str:
    """Generate cover-page paragraphs: project_name + organization_name.

    Marker strings ``<!--COVER-->`` are embedded as XML comments so tests can
    grep for them inside the packed .hwpx.
    """
    parts: list[str] = ["<!--COVER-->"]
    parts.append(_empty_para(pid_base))
    parts.append(_empty_para(pid_base + 1))
    parts.append(_para(pid_base + 2, "제 안 서", para_pr="0", char_pr="0"))
    parts.append(_empty_para(pid_base + 3))
    parts.append(_para(pid_base + 4, doc.cover.project_name, para_pr="0", char_pr="0"))
    parts.append(_empty_para(pid_base + 5))
    parts.append(_para(pid_base + 6, doc.cover.organization_name, para_pr="0", char_pr="0"))
    parts.append(_page_break_para(pid_base + 7))
    return "".join(parts)


def _build_submission_xml(doc: "ProposalDocument", pid_base: int = 6100000001) -> str:
    """Generate 제출문 (submission form) paragraphs."""
    sf = doc.submission_form
    parts: list[str] = ["<!--SUBMISSION-->"]
    parts.append(_para(pid_base, "제 출 문"))
    parts.append(_empty_para(pid_base + 1))
    parts.append(_para(pid_base + 2, sf.salutation))
    parts.append(_empty_para(pid_base + 3))
    parts.append(_para(pid_base + 4, f"용역명: {sf.project_name}"))
    parts.append(_para(pid_base + 5, f"수행기관: {sf.organization}"))
    parts.append(_para(pid_base + 6, f"책임자(PM): {sf.pm}"))
    parts.append(_para(pid_base + 7, f"수행기간: {sf.period}"))
    parts.append(_para(pid_base + 8, f"참여인력: {sf.participants}"))
    parts.append(_para(pid_base + 9, f"실무담당자: {sf.contact}"))
    parts.append(_empty_para(pid_base + 10))
    parts.append(_para(pid_base + 11, f"제출일: {sf.submitted_at}"))
    parts.append(_page_break_para(pid_base + 12))
    return "".join(parts)


def _build_divider_xml(chapter_no: int, chapter_title: str, pid_base: int) -> str:
    """Generate one chapter divider page: ``Chapter NN`` + title + page break."""
    parts: list[str] = [f"<!--DIVIDER:{chapter_no}-->"]
    parts.append(_empty_para(pid_base))
    parts.append(_empty_para(pid_base + 1))
    parts.append(_para(pid_base + 2, f"Chapter {chapter_no:02d}"))
    parts.append(_empty_para(pid_base + 3))
    parts.append(_para(pid_base + 4, chapter_title))
    parts.append(_page_break_para(pid_base + 5))
    return "".join(parts)


def _chapter_to_markdown(chapter) -> str:
    """Flatten a Chapter's blocks back into the markdown subset md_parser
    understands. The chapter title is rendered as an H1.
    """
    # Local imports to avoid circular import at module load time.
    from services.proposal_document import (
        DividerBlock,
        HeadingBlock,
        ImageBlock,
        ParagraphBlock,
        TableBlock,
    )

    out: list[str] = []
    out.append(f"# {chapter.title}")
    out.append("")

    for block in chapter.blocks:
        if isinstance(block, HeadingBlock):
            hashes = "#" * max(1, min(block.level + 1, 6))  # offset by 1 under chapter H1
            out.append(f"{hashes} {block.text}")
            out.append("")
        elif isinstance(block, ParagraphBlock):
            if block.marker:
                indent = "  " * max(0, block.level - 1)
                out.append(f"{indent}- {block.marker} {block.text}")
            else:
                out.append(block.text)
            out.append("")
        elif isinstance(block, TableBlock):
            if block.caption:
                out.append(f"<{block.caption}>")
            out.append(block.markdown)
            out.append("")
        elif isinstance(block, ImageBlock):
            # Use a markdown image ref; embedded via image_embedder.py later.
            out.append(f"![{block.caption}]({block.path})")
            out.append("")
        elif isinstance(block, DividerBlock):
            out.append("")
            out.append(f"# Chapter {block.chapter_no:02d} — {block.chapter_title}")
            out.append("")
    return "\n".join(out)


def _make_proposal_section_xml(
    doc: "ProposalDocument",
    chapter_body_xml: str,
    workdir: Path,
) -> Path:
    """Assemble the final section0.xml: cover + submission + chapter dividers
    interleaved with the body XML, wrapped in ``<hs:sec>``.

    *chapter_body_xml* is the inner content (no wrapper) produced by joining
    each chapter's md_parser → xml_writer output. The dividers are inserted
    here as plain paragraph runs so we don't have to split *chapter_body_xml*
    by chapter — Phase 4c keeps body assembly simple by feeding the whole
    proposal markdown to md_parser at once and prepending dividers as a
    single chapter-pack before the body.
    """
    cover_xml = _build_cover_xml(doc)
    submission_xml = _build_submission_xml(doc)
    dividers: list[str] = []
    pid_cursor = 6200000001
    for ch in doc.chapters:
        dividers.append(_build_divider_xml(ch.number, ch.title, pid_cursor))
        pid_cursor += 100

    # The default secPr block in base section0.xml is the first <hp:p>; we
    # synthesise an equivalent here so the new section0.xml is self-contained.
    # Lifting it verbatim from the base template would require runtime file
    # read; instead we use a minimal but valid secPr matching base template
    # page dimensions (A4 portrait, default margins).
    sec_pr_p = (
        '<hp:p id="3121190098" paraPrIDRef="0" styleIDRef="0" '
        'pageBreak="0" columnBreak="0" merged="0">'
        '<hp:run charPrIDRef="0">'
        '<hp:secPr id="" textDirection="HORIZONTAL" spaceColumns="1134" '
        'tabStop="8000" tabStopVal="4000" tabStopUnit="HWPUNIT" '
        'outlineShapeIDRef="1" memoShapeIDRef="0" textVerticalWidthHead="0" '
        'masterPageCnt="0">'
        '<hp:grid lineGrid="0" charGrid="0" wonggojiFormat="0"/>'
        '<hp:startNum pageStartsOn="BOTH" page="0" pic="0" tbl="0" equation="0"/>'
        '<hp:visibility hideFirstHeader="0" hideFirstFooter="0" '
        'hideFirstMasterPage="0" border="SHOW_ALL" fill="SHOW_ALL" '
        'hideFirstPageNum="0" hideFirstEmptyLine="0" showLineNumber="0"/>'
        '<hp:lineNumberShape restartType="0" countBy="0" distance="0" startNumber="0"/>'
        '<hp:pagePr landscape="WIDELY" width="59528" height="84186" '
        'gutterType="LEFT_ONLY">'
        '<hp:margin header="4252" footer="4252" gutter="0" left="8504" '
        'right="8504" top="5668" bottom="4252"/>'
        '</hp:pagePr>'
        '</hp:secPr>'
        '<hp:colPr id="" type="NEWSPAPER" layout="LEFT" colCount="1" '
        'sameSz="1" sameGap="0"/>'
        '</hp:run>'
        '<hp:run charPrIDRef="0"><hp:t/></hp:run>'
        "</hp:p>"
    )

    body = (
        sec_pr_p
        + cover_xml
        + submission_xml
        + "".join(dividers)
        + chapter_body_xml
    )

    section_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        f"<hs:sec {_SEC_ROOT_NS}>{body}</hs:sec>"
    )

    out = workdir / "proposal_section.xml"
    out.write_text(section_xml, encoding="utf-8")
    return out


def _build_page_number_header_xml() -> str:
    """Return a header.xml snippet that adds a ``- 페이지 -`` page-number field.

    Phase 4c note: the base header.xml is structurally complex (refList /
    fontfaces / borderFills / paraPrList / charPrList). Synthesising a new
    one risks invalidating xml_writer's style-map references. For this
    release we DO NOT generate a custom header; page numbers are emitted as
    Korean text strings inside the divider paragraphs (best-effort). This
    function is reserved for a follow-up that injects a true ``<hh:masterPage>``
    page-number field.
    """
    raise NotImplementedError(
        "custom header.xml generation is reserved for a follow-up phase"
    )


def build_document(
    doc: "ProposalDocument",
    out_path: Path,
    *,
    company_org_chart=None,
    timeout_s: int = 300,
) -> Path:
    """Render a ``ProposalDocument`` to an HWPX file.

    Per the proposal-quality plan §4.3, the seam orchestrates a multi-stage
    pipeline. The strategy is:

      1. Build a bare base .hwpx + extract its style map (analyze_template).
      2. Flatten all chapters' blocks back into one markdown blob.
      3. md_parser + xml_writer produce the body section XML.
      4. Prepend cover + 제출문 + chapter-divider XML and write the combined
         section0.xml.
      5. ``build()`` assembles base template + combined section.xml.
      6. ``image_embed()`` injects org-chart PNGs (rendered to tmp via
         ``chart_render``) for the ``<org_chart>`` / ``<task_org_chart>``
         sentinels.

    If any step in the full-structure path fails (XML assembly, image
    embed, or build), the function falls back to the *partial-build* path:
    a plain markdown-only build via the existing chain, with cover /
    divider / images omitted. A Korean WARNING is logged describing what
    was dropped so callers can surface it to users (per plan §4.3
    risk-mitigation: "ship hwpx without cover page rather than block").

    Args:
        doc: The fully-built ``ProposalDocument``.
        out_path: Destination .hwpx path. Parent dirs created if needed.
        company_org_chart: Optional ``OrgNode`` used to render the
            ``<org_chart>`` sentinel via ``chart_render.render_org_chart_png``.
            When None, the sentinel image is skipped.
        timeout_s: Per-subprocess timeout.

    Returns:
        Resolved out_path. The file passes ``_validate_hwpx_output``.
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="hwpx_doc_") as tmp:
        workdir = Path(tmp)
        try:
            return _build_document_full(
                doc, out_path, workdir, company_org_chart, timeout_s
            )
        except Exception as exc:
            _LOG.warning(
                "HWPX 전체 구조 생성 실패 — 표지·구분장 페이지 없이 본문만 포함된 "
                "부분 HWPX로 폴백합니다 (원인: %s). PDF/DOCX 출력에는 영향이 없습니다.",
                exc,
            )
            return _build_document_partial(doc, out_path, workdir, timeout_s)


def _build_document_full(
    doc: "ProposalDocument",
    out_path: Path,
    workdir: Path,
    company_org_chart,
    timeout_s: int,
) -> Path:
    """Full-structure path: cover + 제출문 + dividers + body + image embed."""
    # Local import — proposal_document loads matplotlib indirectly via
    # proposal_data; avoid pulling it at module import time.
    from services import chart_render
    from services.proposal_document import ImageBlock

    base_hwpx_path = workdir / "_base.hwpx"
    styles_json_path = workdir / "_styles.json"
    body_md_path = workdir / "_body.md"
    parsed_json_path = workdir / "_body_parsed.json"
    body_xml_path = workdir / "_body_fragment.xml"
    pre_embed_path = workdir / "_pre_embed.hwpx"

    # 1. Base + style map.
    build(output_path=base_hwpx_path, timeout_s=timeout_s)
    analyze_template(base_hwpx_path, styles_json_path, timeout_s=timeout_s)

    # 2. Body markdown — flatten all chapters back to markdown.
    body_md_parts: list[str] = []
    for chapter in doc.chapters:
        body_md_parts.append(_chapter_to_markdown(chapter))
        body_md_parts.append("")
    body_md_path.write_text("\n".join(body_md_parts), encoding="utf-8")

    # 3. md_parser → xml_writer (body fragment, NOT wrapped — we wrap manually).
    md_parser(body_md_path, parsed_json_path, timeout_s=timeout_s)
    xml_writer(
        parsed_json_path,
        body_xml_path,
        style_config_path=styles_json_path,
        wrap_section=False,
        timeout_s=timeout_s,
    )

    # The xml_writer fragment is wrapped in <hwpx-fragment ...>...</hwpx-fragment>.
    # Strip that wrapper so the inner paragraphs go straight into our <hs:sec>.
    body_xml = body_xml_path.read_text(encoding="utf-8")
    body_inner = _strip_fragment_wrapper(body_xml)

    # 4. Compose final section.xml: cover + submission + dividers + body.
    section_xml_path = _make_proposal_section_xml(doc, body_inner, workdir)

    # 5. Build .hwpx from base + composed section.xml.
    build(
        section_xml_path=section_xml_path,
        output_path=pre_embed_path,
        timeout_s=timeout_s,
    )

    # 6. Image embed — render sentinels to PNGs and embed them.
    placeholder_count = _count_image_placeholders(pre_embed_path)
    if placeholder_count == 0 or company_org_chart is None:
        # Nothing to embed (no <org_chart> blocks reached xml_writer or no
        # org tree available). Copy the pre-embed file to out_path.
        shutil.copy2(pre_embed_path, out_path)
    else:
        images_dir = workdir / "images"
        images_dir.mkdir(exist_ok=True)
        mapping: dict[str, dict[str, str]] = {}

        for idx in range(1, placeholder_count + 1):
            png_name = f"image{idx}.png"
            png_path = images_dir / png_name
            try:
                chart_render.render_org_chart_png(company_org_chart, png_path)
            except Exception as exc:
                _LOG.warning(
                    "조직도 이미지 렌더 실패 (image%d): %s — 이미지 없이 진행합니다.",
                    idx,
                    exc,
                )
                # Drop this placeholder from the embed map; image_embedder
                # requires every placeholder to have a mapping, so if any
                # render fails we'd fail the embed. Skip embed entirely.
                mapping = {}
                break
            mapping[f"image{idx}"] = {"file": png_name, "caption": ""}

        if mapping:
            image_embed(
                hwpx_path=pre_embed_path,
                images_dir=images_dir,
                mapping=mapping,
                out_path=out_path,
                timeout_s=timeout_s,
            )
        else:
            # No usable images — ship the pre-embed file (still has placeholder
            # comments, which Hangul ignores).
            shutil.copy2(pre_embed_path, out_path)

    _validate_hwpx_output(out_path)
    validate(out_path)
    return out_path


def _build_document_partial(
    doc: "ProposalDocument",
    out_path: Path,
    workdir: Path,
    timeout_s: int,
) -> Path:
    """Partial-build fallback: body-only HWPX via the proven md → xml chain.

    Drops cover / 제출문 / dividers / images. Used when the full-structure
    pipeline hits a fault. Always produces a valid .hwpx if md_parser +
    xml_writer can be reached.
    """
    base_hwpx_path = workdir / "_pf_base.hwpx"
    styles_json_path = workdir / "_pf_styles.json"
    body_md_path = workdir / "_pf_body.md"
    parsed_json_path = workdir / "_pf_parsed.json"
    section_xml_path = workdir / "_pf_section.xml"

    build(output_path=base_hwpx_path, timeout_s=timeout_s)
    analyze_template(base_hwpx_path, styles_json_path, timeout_s=timeout_s)

    body_md_parts: list[str] = []
    for chapter in doc.chapters:
        body_md_parts.append(_chapter_to_markdown(chapter))
        body_md_parts.append("")
    body_md_path.write_text("\n".join(body_md_parts), encoding="utf-8")

    md_parser(body_md_path, parsed_json_path, timeout_s=timeout_s)
    xml_writer(
        parsed_json_path,
        section_xml_path,
        style_config_path=styles_json_path,
        wrap_section=True,
        timeout_s=timeout_s,
    )

    build(
        section_xml_path=section_xml_path,
        output_path=out_path,
        timeout_s=timeout_s,
    )
    return out_path


def _strip_fragment_wrapper(fragment_xml: str) -> str:
    """Strip ``<hwpx-fragment ...>...</hwpx-fragment>`` so the inner XML can
    be embedded inside another ``<hs:sec>`` element.
    """
    s = fragment_xml.strip()
    # Drop XML decl if present.
    if s.startswith("<?xml"):
        end_decl = s.find("?>")
        if end_decl != -1:
            s = s[end_decl + 2 :].lstrip()
    if s.startswith("<hwpx-fragment"):
        open_end = s.find(">")
        if open_end != -1:
            s = s[open_end + 1 :]
        close_tag = "</hwpx-fragment>"
        if s.endswith(close_tag):
            s = s[: -len(close_tag)]
    return s


def _count_image_placeholders(hwpx_path: Path) -> int:
    """Count ``<!--IMAGE:imageN-->`` placeholders in section0.xml of *hwpx_path*."""
    import re

    try:
        with zipfile.ZipFile(hwpx_path) as zf:
            section = zf.read("Contents/section0.xml").decode("utf-8", "replace")
    except (KeyError, zipfile.BadZipFile):
        return 0
    return len(re.findall(r"<!--IMAGE:image\d+-->", section))
