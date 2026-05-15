"""Tests for services.chart_render — Pillow PNG renderers."""

import os
from pathlib import Path

import pytest
from PIL import Image

pytestmark = pytest.mark.skipif(
    not os.environ.get("KIMBISEO_ENABLE_RFP_MODE"),
    reason="RFP mode dormant in Phase 1; set KIMBISEO_ENABLE_RFP_MODE=1 to run",
)

from services.chart_render import (
    render_org_chart_png,
    render_task_org_chart_png,
)
from services.proposal_data import OrgNode


def _sample_org() -> OrgNode:
    return OrgNode(
        name="대표이사",
        children=[
            OrgNode(name="컨설팅본부", children=[OrgNode(name="데이터팀")]),
            OrgNode(name="관리본부"),
        ],
    )


def test_render_org_chart_png_creates_valid_image(tmp_path: Path):
    out = tmp_path / "org.png"
    result = render_org_chart_png(_sample_org(), out)
    assert result == out
    assert out.is_file()
    with Image.open(out) as img:
        assert img.format == "PNG"
        assert img.width >= 400
        assert img.height >= 60


def test_render_org_chart_png_highlight_changes_pixels(tmp_path: Path):
    """A highlighted node uses steel-blue; same node un-highlighted uses navy.

    Scan the top band of the image for a non-background pixel — that is
    necessarily inside the root box. The two renders must differ there.
    """
    org = _sample_org()
    plain = tmp_path / "plain.png"
    hot = tmp_path / "hot.png"
    render_org_chart_png(org, plain, highlight=frozenset())
    render_org_chart_png(org, hot, highlight=frozenset({"대표이사"}))

    def first_box_pixel(img_path: Path) -> tuple[int, int, int]:
        with Image.open(img_path) as img:
            rgb = img.convert("RGB")
            # y=35 sits squarely inside the root box (margin 20 + half height 22).
            for x in range(0, rgb.width, 4):
                px = rgb.getpixel((x, 35))
                if px != (255, 255, 255):
                    return px
        raise AssertionError("no non-background pixel found in top band")

    assert first_box_pixel(plain) != first_box_pixel(hot)


def test_render_task_org_chart_png(tmp_path: Path):
    out = tmp_path / "task.png"
    render_task_org_chart_png(
        pm="총괄책임자",
        advisors=["전문위원A", "전문위원B"],
        task_forces=["TF1", "TF2", "TF3"],
        out_path=out,
    )
    assert out.is_file()
    with Image.open(out) as img:
        assert img.format == "PNG"
        assert img.width >= 400
        # Height grows with the larger of advisors/task_forces (3 here).
        assert img.height >= 200


def test_render_org_chart_png_single_node(tmp_path: Path):
    out = tmp_path / "single.png"
    render_org_chart_png(OrgNode(name="혼자"), out)
    assert out.is_file()


def test_render_org_chart_png_creates_parent_dirs(tmp_path: Path):
    out = tmp_path / "nested" / "dir" / "org.png"
    render_org_chart_png(_sample_org(), out)
    assert out.is_file()
