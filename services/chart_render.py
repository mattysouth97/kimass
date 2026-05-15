"""Workstream C — Pillow-drawn PNG charts for proposal embedding.

Two renderers:
    render_org_chart_png        — 회사 조직도 (재귀 트리)
    render_task_org_chart_png   — 과업 수행조직도 (PM + 자문 + task forces)

Both use the shared `services.fonts.resolve_korean_fonts()` for Hangul glyphs
and emit a ~800px-wide PNG at `out_path`, suitable for direct embedding in
PDF/HWPX/DOCX writers.

Color palette (roadmap §2.5):
    Primary navy  #1F3A5F   비강조 박스 배경
    Steel blue    #4A6FA5   강조(참여) 박스 배경
    Border        #B0B7BF   박스 테두리
    Text on dark  #FFFFFF
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from services.fonts import resolve_korean_fonts
from services.proposal_data import OrgNode

# Palette
_NAVY = "#1F3A5F"
_STEEL = "#4A6FA5"
_BORDER = "#B0B7BF"
_TEXT_ON_DARK = "#FFFFFF"
_BG = "#FFFFFF"

# Layout
_CANVAS_WIDTH = 800
_BOX_WIDTH = 140
_BOX_HEIGHT = 44
_H_GAP = 16
_V_GAP = 56
_MARGIN = 20
_FONT_SIZE = 13


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _load_font(size: int = _FONT_SIZE) -> ImageFont.ImageFont:
    regular, _bold = resolve_korean_fonts()
    return ImageFont.truetype(regular, size=size)


def _text_centered(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    text: str,
    font: ImageFont.ImageFont,
    fill: str,
) -> None:
    x0, y0, x1, y1 = box
    # Use textbbox for accurate centring on Pillow >= 10.
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    cx = x0 + (x1 - x0 - tw) / 2 - bbox[0]
    cy = y0 + (y1 - y0 - th) / 2 - bbox[1]
    draw.text((cx, cy), text, font=font, fill=fill)


def _draw_box(
    draw: ImageDraw.ImageDraw,
    cx: int,
    cy: int,
    label: str,
    font: ImageFont.ImageFont,
    *,
    highlighted: bool,
) -> tuple[int, int, int, int]:
    """Draw a single rounded box centred at (cx, cy). Return its bbox."""
    x0 = cx - _BOX_WIDTH // 2
    y0 = cy - _BOX_HEIGHT // 2
    x1 = cx + _BOX_WIDTH // 2
    y1 = cy + _BOX_HEIGHT // 2
    fill = _STEEL if highlighted else _NAVY
    draw.rectangle([x0, y0, x1, y1], fill=fill, outline=_BORDER, width=2)
    _text_centered(draw, (x0, y0, x1, y1), label, font, _TEXT_ON_DARK)
    return (x0, y0, x1, y1)


# ---------------------------------------------------------------------------
# Org chart layout (회사 조직도)
# ---------------------------------------------------------------------------


@dataclass
class _LayoutNode:
    org: OrgNode
    children: list["_LayoutNode"]
    width: int = 0  # subtree pixel width
    x_center: int = 0
    y_center: int = 0


def _build_layout(org: OrgNode) -> _LayoutNode:
    node = _LayoutNode(org=org, children=[_build_layout(c) for c in org.children])
    if not node.children:
        node.width = _BOX_WIDTH
    else:
        node.width = sum(c.width for c in node.children) + _H_GAP * (
            len(node.children) - 1
        )
        node.width = max(node.width, _BOX_WIDTH)
    return node


def _assign_positions(node: _LayoutNode, left: int, depth: int) -> None:
    node.x_center = left + node.width // 2
    node.y_center = _MARGIN + _BOX_HEIGHT // 2 + depth * _V_GAP
    cursor = left
    for child in node.children:
        _assign_positions(child, cursor, depth + 1)
        cursor += child.width + _H_GAP


def _tree_depth(node: _LayoutNode) -> int:
    if not node.children:
        return 1
    return 1 + max(_tree_depth(c) for c in node.children)


def _render_layout(
    node: _LayoutNode,
    draw: ImageDraw.ImageDraw,
    font: ImageFont.ImageFont,
    highlight: frozenset[str],
) -> None:
    is_hot = node.org.name in highlight
    _draw_box(
        draw,
        node.x_center,
        node.y_center,
        node.org.name,
        font,
        highlighted=is_hot,
    )
    for child in node.children:
        # Connector: from bottom of parent to top of child
        draw.line(
            [
                (node.x_center, node.y_center + _BOX_HEIGHT // 2),
                (node.x_center, child.y_center - _BOX_HEIGHT // 2 - 4),
            ],
            fill=_BORDER,
            width=2,
        )
        draw.line(
            [
                (node.x_center, child.y_center - _BOX_HEIGHT // 2 - 4),
                (child.x_center, child.y_center - _BOX_HEIGHT // 2 - 4),
            ],
            fill=_BORDER,
            width=2,
        )
        draw.line(
            [
                (child.x_center, child.y_center - _BOX_HEIGHT // 2 - 4),
                (child.x_center, child.y_center - _BOX_HEIGHT // 2),
            ],
            fill=_BORDER,
            width=2,
        )
        _render_layout(child, draw, font, highlight)


def render_org_chart_png(
    org: OrgNode,
    out_path: Path,
    *,
    highlight: frozenset[str] = frozenset(),
) -> Path:
    """Render *org* as a top-down box tree PNG at *out_path*.

    Names listed in *highlight* (matched on `OrgNode.name`) are filled with
    the steel-blue accent color; others use the primary navy. The canvas is
    fixed-width (~800px) and grows in height with tree depth.
    """
    out_path = Path(out_path)
    layout = _build_layout(org)
    _assign_positions(layout, _MARGIN, depth=0)
    depth = _tree_depth(layout)

    width = max(_CANVAS_WIDTH, layout.width + 2 * _MARGIN)
    height = 2 * _MARGIN + _BOX_HEIGHT + (depth - 1) * _V_GAP

    img = Image.new("RGB", (width, height), _BG)
    draw = ImageDraw.Draw(img)
    font = _load_font()
    _render_layout(layout, draw, font, frozenset(highlight))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG")
    return out_path


# ---------------------------------------------------------------------------
# Task-execution org chart (과업 수행조직도)
# ---------------------------------------------------------------------------


def render_task_org_chart_png(
    pm: str,
    advisors: list[str],
    task_forces: list[str],
    out_path: Path,
) -> Path:
    """Render 과업 수행조직도: PM box top-center, advisors left, task-forces right.

    Layout (fixed-grid, 800px wide):
        [advisors stacked]   [PM box]    [task forces stacked]
                                  |
                            (vertical line)
                              ──────────
                              (per-tf line)
    """
    out_path = Path(out_path)
    rows = max(len(advisors), len(task_forces), 1)
    width = _CANVAS_WIDTH
    height = _MARGIN * 2 + _BOX_HEIGHT + _V_GAP + rows * (_BOX_HEIGHT + 12)

    img = Image.new("RGB", (width, height), _BG)
    draw = ImageDraw.Draw(img)
    font = _load_font()

    # PM top-center, highlighted
    pm_cx = width // 2
    pm_cy = _MARGIN + _BOX_HEIGHT // 2
    _draw_box(draw, pm_cx, pm_cy, pm, font, highlighted=True)

    # Vertical drop from PM
    drop_top = pm_cy + _BOX_HEIGHT // 2
    drop_bot = drop_top + _V_GAP // 2
    draw.line([(pm_cx, drop_top), (pm_cx, drop_bot)], fill=_BORDER, width=2)

    # Horizontal bar across the row band
    row_y0 = drop_bot
    left_x = _MARGIN + _BOX_WIDTH // 2
    right_x = width - _MARGIN - _BOX_WIDTH // 2
    draw.line([(left_x, row_y0), (right_x, row_y0)], fill=_BORDER, width=2)

    # Advisors (left column)
    for i, adv in enumerate(advisors):
        cy = row_y0 + 12 + _BOX_HEIGHT // 2 + i * (_BOX_HEIGHT + 12)
        cx = _MARGIN + _BOX_WIDTH // 2
        draw.line([(cx, row_y0), (cx, cy - _BOX_HEIGHT // 2)], fill=_BORDER, width=2)
        _draw_box(draw, cx, cy, adv, font, highlighted=False)

    # Task forces (right column, highlighted as participating teams)
    for i, tf in enumerate(task_forces):
        cy = row_y0 + 12 + _BOX_HEIGHT // 2 + i * (_BOX_HEIGHT + 12)
        cx = width - _MARGIN - _BOX_WIDTH // 2
        draw.line([(cx, row_y0), (cx, cy - _BOX_HEIGHT // 2)], fill=_BORDER, width=2)
        _draw_box(draw, cx, cy, tf, font, highlighted=True)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="PNG")
    return out_path
