"""Tests for services.hwpx_runner.image_embed and build_document (Phase 4c).

Two surfaces under test:

1. ``image_embed`` — thin subprocess wrapper around hwpx-core
   image_embedder.py. Verifies argv shape (--hwpx / --images-dir / --mapping
   / --output), dict-mapping serialised to a tmp JSON file, and that
   ``_validate_hwpx_output`` is called after the subprocess returns.

2. ``build_document`` — end-to-end ``ProposalDocument`` → ``.hwpx``
   orchestration with full-structure assembly (cover + 제출문 + dividers +
   body + image embed) and a partial-build fallback path when any stage
   fails.

The hwpx-core subprocess layer is mocked for all tests in this file — no
real ``python build_hwpx.py`` calls. A side-effect creates a valid
.hwpx file at the subprocess's --output path so the post-build
``_validate_hwpx_output`` gate can succeed.
"""

from __future__ import annotations

import io
import json
import os
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("KIMBISEO_ENABLE_RFP_MODE"),
    reason="RFP mode dormant in Phase 1; set KIMBISEO_ENABLE_RFP_MODE=1 to run",
)

# Ensure SKILL_DIR points somewhere stable BEFORE importing the module.
# Mirrors test_hwpx_runner.py — that file is collected first (alphabetical),
# so by the time this file is imported the module is already stable. We
# deliberately do NOT reload here: a second reload would invalidate the
# HwpxValidationError class identity captured by test_hwpx_runner.py and
# break its pytest.raises assertions (test-pollution discipline per CLAUDE.md).
os.environ.setdefault("HWPX_CORE_SKILL_DIR", "/fake/hwpx-core")

from services.hwpx_runner import (  # noqa: E402
    HwpxValidationError,
    _strip_fragment_wrapper,
    build_document,
    image_embed,
)
from services.proposal_document import (  # noqa: E402
    Chapter,
    CoverPage,
    FooterSpec,
    HeadingBlock,
    ImageBlock,
    ParagraphBlock,
    ProposalDocument,
    SubmissionForm,
    TableBlock,
    TocEntry,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _write_valid_hwpx(path: Path, *, section_xml: str | None = None) -> None:
    """Write a minimal valid .hwpx (ZIP, mimetype first, size > 4096) at *path*.

    When *section_xml* is given it lands at ``Contents/section0.xml`` —
    used so tests can assert prepended marker strings survived into the
    final archive.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    buf = io.BytesIO()
    section_xml = section_xml or "<hs:sec/>"
    content_hpf = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<opf:package xmlns:opf="http://www.idpf.org/2007/opf/">'
        "<opf:manifest/></opf:package>"
    )
    header_xml = "<?xml version='1.0' encoding='UTF-8'?><hh:head/>"
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("mimetype", "application/hwp+zip")
        zf.writestr("Contents/content.hpf", content_hpf)
        zf.writestr("Contents/header.xml", header_xml)
        zf.writestr("Contents/section0.xml", section_xml)
        zf.writestr("padding", "x" * 4096)
    path.write_bytes(buf.getvalue())


def _ok_proc() -> MagicMock:
    m = MagicMock()
    m.returncode = 0
    m.stdout = ""
    m.stderr = ""
    return m


def _fail_proc(returncode: int = 1, stderr: str = "boom") -> MagicMock:
    m = MagicMock()
    m.returncode = returncode
    m.stdout = ""
    m.stderr = stderr
    return m


@pytest.fixture
def sample_doc() -> ProposalDocument:
    cover = CoverPage(
        client_logo_path="",
        project_name="산업발전부문 목표관리제 중장기 발전방향 연구",
        organization_name="더키(주)",
    )
    submission = SubmissionForm(
        project_name="산업발전부문 목표관리제 중장기 발전방향 연구",
        organization="더키(주)",
        pm="김상철 이사",
        period="2026.06 ~ 2026.12 (7개월)",
        participants="29인",
        contact="이지은 책임",
        salutation="한국에너지공단 이사장 귀하",
        submitted_at="2026.05.20",
    )
    toc = [
        TocEntry(chapter_no=1, title="업체 일반사항"),
        TocEntry(chapter_no=2, title="용역수행계획"),
        TocEntry(chapter_no=3, title="용역추진전략"),
    ]
    ch1 = Chapter(
        number=1,
        title="업체 일반사항",
        blocks=[
            HeadingBlock(level=2, text="1. 일반현황"),
            TableBlock(
                markdown=(
                    "| 구분 | 내용 |\n"
                    "|---|---|\n"
                    "| 회사명 | 더키(주) |\n"
                ),
                caption="표 1. 일반현황",
            ),
        ],
    )
    ch2 = Chapter(
        number=2,
        title="용역수행계획",
        blocks=[
            HeadingBlock(level=2, text="용역수행 방법"),
            ParagraphBlock(level=1, marker="n", text="단계별 접근을 채택한다."),
            ImageBlock(path="<task_org_chart>", caption="그림 1. 과업 수행조직도"),
        ],
    )
    ch3 = Chapter(
        number=3,
        title="용역추진전략",
        blocks=[
            HeadingBlock(level=2, text="전략 개요"),
            ParagraphBlock(level=1, marker="n", text="통합 전략을 수립한다."),
        ],
    )
    footer = FooterSpec(
        project_name="산업발전부문 목표관리제 중장기 발전방향 연구",
        organization="더키(주)",
    )
    return ProposalDocument(
        cover=cover,
        submission_form=submission,
        toc=toc,
        chapters=[ch1, ch2, ch3],
        footer=footer,
    )


# ---------------------------------------------------------------------------
# image_embed()
# ---------------------------------------------------------------------------


class TestImageEmbed:
    def test_argv_shape_with_dict_mapping(self, tmp_path):
        hwpx_in = tmp_path / "in.hwpx"
        hwpx_in.touch()
        images_dir = tmp_path / "images"
        images_dir.mkdir()
        out = tmp_path / "out.hwpx"
        mapping = {"image1": {"file": "chart.png", "caption": ""}}

        def fake_run(argv, **_kwargs):
            # image_embedder.py is invoked via `python <script> ...` — the
            # --output arg points to where the produced .hwpx must land.
            output_idx = argv.index("--output")
            _write_valid_hwpx(Path(argv[output_idx + 1]))
            return _ok_proc()

        with patch("subprocess.run", side_effect=fake_run) as mock_run:
            result = image_embed(hwpx_in, images_dir, mapping, out)

        argv = mock_run.call_args[0][0]
        assert argv[0] == "python"
        assert argv[1].endswith("image_embedder.py")
        assert "--hwpx" in argv
        assert str(hwpx_in) in argv
        assert "--images-dir" in argv
        assert str(images_dir) in argv
        assert "--mapping" in argv
        # mapping path must be a real file — image_embedder.py reads it.
        mapping_idx = argv.index("--mapping")
        mapping_path = Path(argv[mapping_idx + 1])
        # By now the tmp mapping JSON has been cleaned up; check the data
        # was written by inspecting that subprocess.run was called with a
        # path under tmp and that the path was JSON when the call was made.
        # (We assert structure indirectly via the dict captured below.)
        assert mapping_path.suffix == ".json"
        assert "--output" in argv
        assert str(out) in argv
        assert result == out
        assert out.exists()

    def test_dict_mapping_serialised_to_json(self, tmp_path):
        hwpx_in = tmp_path / "in.hwpx"
        hwpx_in.touch()
        images_dir = tmp_path / "images"
        images_dir.mkdir()
        out = tmp_path / "out.hwpx"
        mapping = {
            "image1": {"file": "a.png", "caption": "조직도"},
            "image2": {"file": "b.png", "caption": ""},
        }

        captured: dict[str, object] = {}

        def fake_run(argv, **_kwargs):
            mapping_idx = argv.index("--mapping")
            mapping_path = Path(argv[mapping_idx + 1])
            # Read the JSON while it exists (cleanup happens after _run returns).
            captured["data"] = json.loads(mapping_path.read_text(encoding="utf-8"))
            output_idx = argv.index("--output")
            _write_valid_hwpx(Path(argv[output_idx + 1]))
            return _ok_proc()

        with patch("subprocess.run", side_effect=fake_run):
            image_embed(hwpx_in, images_dir, mapping, out)

        assert captured["data"] == mapping

    def test_path_mapping_passed_through_without_temp(self, tmp_path):
        hwpx_in = tmp_path / "in.hwpx"
        hwpx_in.touch()
        images_dir = tmp_path / "images"
        images_dir.mkdir()
        out = tmp_path / "out.hwpx"
        mapping_path = tmp_path / "mapping.json"
        mapping_path.write_text('{"image1": {"file": "a.png"}}', encoding="utf-8")

        def fake_run(argv, **_kwargs):
            output_idx = argv.index("--output")
            _write_valid_hwpx(Path(argv[output_idx + 1]))
            return _ok_proc()

        with patch("subprocess.run", side_effect=fake_run) as mock_run:
            image_embed(hwpx_in, images_dir, mapping_path, out)

        argv = mock_run.call_args[0][0]
        mapping_idx = argv.index("--mapping")
        # Must be the exact path the caller supplied — NOT a synthesized tmp.
        assert argv[mapping_idx + 1] == str(mapping_path)
        # And the supplied file is not deleted afterwards.
        assert mapping_path.exists()

    def test_nonzero_exit_raises_hwpx_error(self, tmp_path):
        hwpx_in = tmp_path / "in.hwpx"
        hwpx_in.touch()
        images_dir = tmp_path / "images"
        images_dir.mkdir()
        out = tmp_path / "out.hwpx"

        with patch("subprocess.run", return_value=_fail_proc(1, "missing placeholder")):
            with pytest.raises(HwpxValidationError) as exc_info:
                image_embed(hwpx_in, images_dir, {"image1": {"file": "a.png"}}, out)
        assert exc_info.value.stage == "image_embed"

    def test_calls_validate_hwpx_output_on_result(self, tmp_path):
        hwpx_in = tmp_path / "in.hwpx"
        hwpx_in.touch()
        images_dir = tmp_path / "images"
        images_dir.mkdir()
        out = tmp_path / "out.hwpx"

        def fake_run(argv, **_kwargs):
            output_idx = argv.index("--output")
            _write_valid_hwpx(Path(argv[output_idx + 1]))
            return _ok_proc()

        with patch("subprocess.run", side_effect=fake_run), \
             patch("services.hwpx_runner._validate_hwpx_output") as mock_vho:
            image_embed(hwpx_in, images_dir, {"image1": {"file": "a.png"}}, out)

        mock_vho.assert_called_once_with(out)

    def test_timeout_propagated(self, tmp_path):
        hwpx_in = tmp_path / "in.hwpx"
        hwpx_in.touch()
        images_dir = tmp_path / "images"
        images_dir.mkdir()
        out = tmp_path / "out.hwpx"

        def fake_run(argv, **_kwargs):
            output_idx = argv.index("--output")
            _write_valid_hwpx(Path(argv[output_idx + 1]))
            return _ok_proc()

        with patch("subprocess.run", side_effect=fake_run) as mock_run:
            image_embed(
                hwpx_in,
                images_dir,
                {"image1": {"file": "a.png"}},
                out,
                timeout_s=42,
            )

        _, kwargs = mock_run.call_args
        assert kwargs.get("timeout") == 42


# ---------------------------------------------------------------------------
# _strip_fragment_wrapper helper
# ---------------------------------------------------------------------------


class TestStripFragmentWrapper:
    def test_strips_wrapper_and_xml_decl(self):
        s = (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<hwpx-fragment xmlns:hp="x"><hp:p id="1"/></hwpx-fragment>'
        )
        assert _strip_fragment_wrapper(s) == '<hp:p id="1"/>'

    def test_no_wrapper_passes_through(self):
        s = "<hp:p id=\"1\"/>"
        assert _strip_fragment_wrapper(s) == s


# ---------------------------------------------------------------------------
# build_document — full-structure path
# ---------------------------------------------------------------------------


def _make_build_side_effect(prepend_section_marker: bool = True):
    """Build a subprocess.run side_effect that writes a valid .hwpx whose
    section0.xml mirrors the --section override (if any).

    When *prepend_section_marker* is True, the produced .hwpx contains
    the supplied section.xml verbatim — so tests can grep for the cover
    / divider marker comments.
    """

    def fake_run(argv, **_kwargs):
        # Determine which hwpx-core script is being invoked.
        script_idx = 1  # argv[0] is "python", argv[1] is the script path
        script = argv[script_idx] if len(argv) > script_idx else ""

        def _arg_value(name: str) -> str | None:
            if name in argv:
                idx = argv.index(name)
                return argv[idx + 1] if idx + 1 < len(argv) else None
            return None

        if script.endswith("build_hwpx.py"):
            output = _arg_value("--output")
            section = _arg_value("--section")
            section_xml: str | None = None
            if prepend_section_marker and section:
                section_xml = Path(section).read_text(encoding="utf-8")
            if output:
                _write_valid_hwpx(Path(output), section_xml=section_xml)
        elif script.endswith("analyze_template.py"):
            style_map = _arg_value("--style-map")
            if style_map:
                # Minimal valid style map matching xml_writer.py's `require_styles`.
                Path(style_map).write_text(
                    json.dumps(
                        {
                            "heading_1": {"paraPrIDRef": "0", "charPrIDRef": "0"},
                            "heading_2": {"paraPrIDRef": "0", "charPrIDRef": "0"},
                            "heading_3": {"paraPrIDRef": "0", "charPrIDRef": "0"},
                            "heading_4": {"paraPrIDRef": "0", "charPrIDRef": "0"},
                            "body": {"paraPrIDRef": "0", "charPrIDRef": "0"},
                            "bullet": {"paraPrIDRef": "0", "charPrIDRef": "0"},
                            "bold": {"charPrIDRef": "1"},
                            "table_header": {
                                "paraPrIDRef": "0",
                                "charPrIDRef": "0",
                                "borderFillIDRef": "1",
                            },
                            "table_cell": {
                                "paraPrIDRef": "0",
                                "charPrIDRef": "0",
                                "borderFillIDRef": "1",
                            },
                            "table_width": 42520,
                            "image_placeholder": {"paraPrIDRef": "0", "charPrIDRef": "0"},
                        }
                    ),
                    encoding="utf-8",
                )
        elif script.endswith("md_parser.py"):
            output = _arg_value("--output")
            if output:
                Path(output).write_text(
                    json.dumps({"blocks": [{"type": "paragraph", "text": "test"}]}),
                    encoding="utf-8",
                )
        elif script.endswith("xml_writer.py"):
            output = _arg_value("--output")
            if output:
                body = '<hp:p id="9000000001" paraPrIDRef="0" styleIDRef="0"><hp:run charPrIDRef="0"><hp:t>BODY</hp:t></hp:run></hp:p>'
                if "--wrap-section" in argv:
                    Path(output).write_text(
                        f'<hs:sec xmlns:hp="x" xmlns:hs="y" xmlns:hc="z" xmlns:hh="w">{body}</hs:sec>',
                        encoding="utf-8",
                    )
                else:
                    Path(output).write_text(
                        f'<hwpx-fragment xmlns:hp="x" xmlns:hs="y" xmlns:hc="z">{body}</hwpx-fragment>',
                        encoding="utf-8",
                    )
        elif script.endswith("image_embedder.py"):
            output = _arg_value("--output")
            input_hwpx = _arg_value("--hwpx")
            if output and input_hwpx and Path(input_hwpx).exists():
                # Simulate image embed by carrying the input's section through.
                with zipfile.ZipFile(input_hwpx) as zf:
                    try:
                        section = zf.read("Contents/section0.xml").decode("utf-8")
                    except KeyError:
                        section = None
                _write_valid_hwpx(Path(output), section_xml=section)
        elif script.endswith("validate.py"):
            pass  # No-op; validate.py is purely a checker.
        return _ok_proc()

    return fake_run


class TestBuildDocumentFull:
    def test_returns_valid_hwpx(self, tmp_path, sample_doc):
        out = tmp_path / "proposal.hwpx"

        with patch("subprocess.run", side_effect=_make_build_side_effect()):
            result = build_document(sample_doc, out)

        assert result == out
        assert out.exists()
        # File passes the same gate the existing tests assert.
        data = out.read_bytes()
        assert len(data) > 4096
        assert data[:4] == b"PK\x03\x04"
        with zipfile.ZipFile(out) as zf:
            assert zf.infolist()[0].filename == "mimetype"
            assert zf.read("mimetype").strip() == b"application/hwp+zip"

    def test_cover_and_divider_markers_present(self, tmp_path, sample_doc):
        """The synthesised section0.xml should carry the COVER + DIVIDER:N
        marker comments end-to-end. This is the load-bearing assertion that
        the prepend-section-XML strategy actually reaches the packed .hwpx.
        """
        out = tmp_path / "proposal.hwpx"

        with patch("subprocess.run", side_effect=_make_build_side_effect()):
            build_document(sample_doc, out)

        with zipfile.ZipFile(out) as zf:
            section = zf.read("Contents/section0.xml").decode("utf-8")

        assert "<!--COVER-->" in section
        assert "<!--SUBMISSION-->" in section
        assert "<!--DIVIDER:1-->" in section
        assert "<!--DIVIDER:2-->" in section
        assert "<!--DIVIDER:3-->" in section

    def test_partial_fallback_on_xml_writer_failure(self, tmp_path, sample_doc, caplog):
        """When xml_writer fails, the partial-build path must produce a valid
        .hwpx and log the Korean WARNING message.

        Setup: xml_writer fails on the first call (full path, wrap=False),
        succeeds on the second (partial path, wrap=True).
        """
        out = tmp_path / "proposal.hwpx"

        normal_side_effect = _make_build_side_effect()
        call_count = {"xml_writer": 0}

        def selective_run(argv, **kwargs):
            script = argv[1] if len(argv) > 1 else ""
            if script.endswith("xml_writer.py"):
                call_count["xml_writer"] += 1
                if call_count["xml_writer"] == 1:
                    # First call (full-structure path) fails.
                    return _fail_proc(1, "xml_writer boom")
            return normal_side_effect(argv, **kwargs)

        with caplog.at_level("WARNING"):
            with patch("subprocess.run", side_effect=selective_run):
                result = build_document(sample_doc, out)

        assert result == out
        assert out.exists()
        # Korean WARNING fired.
        assert any("부분 HWPX로 폴백" in rec.message for rec in caplog.records)

    def test_skips_image_embed_when_no_placeholders(self, tmp_path, sample_doc):
        """If section0.xml has no <!--IMAGE:imageN--> placeholders (xml_writer
        emitted no image_ref blocks), image_embedder must NOT be invoked.
        """
        out = tmp_path / "proposal.hwpx"

        normal = _make_build_side_effect()
        invoked: list[str] = []

        def tracking_run(argv, **kwargs):
            script = argv[1] if len(argv) > 1 else ""
            invoked.append(script)
            return normal(argv, **kwargs)

        with patch("subprocess.run", side_effect=tracking_run):
            build_document(sample_doc, out)

        assert not any("image_embedder.py" in s for s in invoked)
