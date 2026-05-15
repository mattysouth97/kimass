"""Tests for services.proposal_document — Workstream B (Phase 3).

Covers:
  - to_korean_hierarchy: markdown → Block list mapping (heading/bullet level,
    table preservation, caption attachment)
  - build_document: chapter routing by <!-- ch:N --> tag (tagged → right
    chapter; untagged → Ch03 fallback) and full Ch01 population from
    CompanyData via proposal_data renderers.

Config dir for proposal_data is swapped via monkeypatch.setattr — never
importlib.reload (CLAUDE.md test-pollution discipline).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    not os.environ.get("KIMBISEO_ENABLE_RFP_MODE"),
    reason="RFP mode dormant in Phase 1; set KIMBISEO_ENABLE_RFP_MODE=1 to run",
)

from services import proposal_data as pd
from services import proposal_document as pdoc


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def empty_company() -> pd.CompanyData:
    """A CompanyData with placeholders — exercises every renderer's fallback."""
    return pd.CompanyData(name="더키(주)")


@pytest.fixture
def loaded_company(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> pd.CompanyData:
    """Load a populated CompanyData from a temp config dir."""
    (tmp_path / "company.yaml").write_text(
        """\
company:
  name: 더키(주)
  ceo: 홍길동
  business_area: 에너지 컨설팅
  address: 서울시 강남구
  phone: 02-1234-5678
  fax: 02-1234-5679
  founded: 2015
  history:
    - 2015 설립
    - 2020 ESG 자문 사업 진출
financials:
  - year: 2023
    revenue: "5,000"
    net_income: "300"
    total_assets: "8,000"
    total_liabilities: "2,000"
    capital: "6,000"
  - year: 2022
    revenue: "4,200"
    net_income: "250"
    total_assets: "7,500"
    total_liabilities: "2,100"
    capital: "5,400"
  - year: 2021
    revenue: "3,500"
    net_income: "200"
    total_assets: "7,000"
    total_liabilities: "2,200"
    capital: "4,800"
org_chart:
  name: 대표이사
  children:
    - name: 컨설팅본부
      children:
        - name: ESG팀
personnel:
  - name: 김에너지
    role: PM
    grade: 특급
    age: "45"
    certs: 기술사
    career:
      - project: A 용역
        period: 2023.01-2023.12
        duty: PM
        client: 한국에너지공단
similar_projects:
  - name: A 사업
    period: 2023.01-2023.12
    amount: "120,000"
    client: 한국에너지공단
    role: 주관
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(pd, "CONFIG_DIR", tmp_path)
    return pd.load_company(tmp_path)


@pytest.fixture
def empty_client() -> pd.ClientData:
    return pd.ClientData(
        agency="한국에너지공단",
        display_name="한국에너지공단",
        salutation="한국에너지공단 이사장 귀하",
        logo_path="logos/kemco.png",
    )


@pytest.fixture
def short_schedule() -> list[pd.ScheduleTask]:
    return [
        pd.ScheduleTask(name="분석", start_frac=0.0, end_frac=0.3),
        pd.ScheduleTask(name="설계", start_frac=0.2, end_frac=0.6),
        pd.ScheduleTask(name="개발", start_frac=0.5, end_frac=1.0),
    ]


def _intake(
    *,
    project_name: str = "X 용역",
    period: str = "6개월",
    pm: str = "김에너지",
    participants: str = "5인",
    contact: str = "김연락 010-1234",
    submitted_at: str = "2026.05.15",
) -> dict:
    return {
        "detected_fields": {
            "project_name": project_name,
            "period": period,
            "pm": pm,
            "participants": participants,
            "contact": contact,
            "submitted_at": submitted_at,
        },
    }


# ---------------------------------------------------------------------------
# to_korean_hierarchy — marker mapping
# ---------------------------------------------------------------------------


def test_to_korean_hierarchy_headings_map_to_levels():
    md = "# 대제목\n\n## 중제목\n\n### 소제목"
    blocks = pdoc.to_korean_hierarchy(md)
    levels = [(b.level, b.text) for b in blocks if isinstance(b, pdoc.HeadingBlock)]
    assert levels == [(1, "대제목"), (2, "중제목"), (3, "소제목")]


def test_to_korean_hierarchy_bullet_levels_map_to_korean_markers():
    md = (
        "- top level\n"
        "  - nested once\n"
        "    - nested twice\n"
        "      - nested deeper\n"
    )
    blocks = [b for b in pdoc.to_korean_hierarchy(md) if isinstance(b, pdoc.ParagraphBlock)]
    assert [b.marker for b in blocks] == ["n", "Ÿ", "-", "ㆍ"]
    assert [b.level for b in blocks] == [1, 2, 3, 4]


def test_to_korean_hierarchy_star_bullets_treated_as_dash():
    md = "* top\n  * second"
    markers = [
        b.marker for b in pdoc.to_korean_hierarchy(md) if isinstance(b, pdoc.ParagraphBlock)
    ]
    assert markers == ["n", "Ÿ"]


def test_to_korean_hierarchy_preserves_markdown_table_as_table_block():
    md = (
        "텍스트 앞\n"
        "\n"
        "| A | B |\n"
        "|---|---|\n"
        "| 1 | 2 |\n"
        "\n"
        "텍스트 뒤"
    )
    blocks = pdoc.to_korean_hierarchy(md)
    tables = [b for b in blocks if isinstance(b, pdoc.TableBlock)]
    assert len(tables) == 1
    assert "| A | B |" in tables[0].markdown
    assert "| 1 | 2 |" in tables[0].markdown


def test_to_korean_hierarchy_caption_attaches_to_following_table():
    md = (
        "<표 1. 인력현황>\n"
        "| 이름 | 직책 |\n"
        "|---|---|\n"
        "| 김 | PM |\n"
    )
    blocks = pdoc.to_korean_hierarchy(md)
    table = next(b for b in blocks if isinstance(b, pdoc.TableBlock))
    assert "표 1. 인력현황" in table.caption


def test_to_korean_hierarchy_caption_attaches_to_following_image_sentinel():
    md = "<그림 1. 조직도>\n<org_chart>"
    blocks = pdoc.to_korean_hierarchy(md)
    img = next(b for b in blocks if isinstance(b, pdoc.ImageBlock))
    assert img.path == "<org_chart>"
    assert "그림 1. 조직도" in img.caption


def test_to_korean_hierarchy_strips_chapter_tags():
    md = "<!-- ch:2 -->\n# 헤더\n<!-- ch:3 -->"
    blocks = pdoc.to_korean_hierarchy(md)
    # No paragraph/heading block should ever carry a routing tag.
    for b in blocks:
        if isinstance(b, (pdoc.HeadingBlock, pdoc.ParagraphBlock)):
            assert "ch:" not in b.text


def test_to_korean_hierarchy_plain_prose_becomes_marker_less_paragraph():
    md = "이것은 그냥 본문 문장입니다."
    blocks = pdoc.to_korean_hierarchy(md)
    paras = [b for b in blocks if isinstance(b, pdoc.ParagraphBlock)]
    assert len(paras) == 1
    assert paras[0].marker == ""
    assert "본문 문장" in paras[0].text


# ---------------------------------------------------------------------------
# build_document — chapter routing
# ---------------------------------------------------------------------------


def test_build_document_routes_tagged_content_to_correct_chapter(
    empty_company, empty_client, short_schedule
):
    md = (
        "<!-- ch:2 -->\n"
        "## 용역수행 방법\n"
        "- 분석 절차\n"
        "<!-- ch:3 -->\n"
        "## 추진전략 A\n"
        "- 전략 본문\n"
    )
    doc = pdoc.build_document(md, _intake(), empty_company, empty_client, short_schedule)
    ch2_text = " ".join(
        b.text for b in doc.chapters[1].blocks if isinstance(b, (pdoc.HeadingBlock, pdoc.ParagraphBlock))
    )
    ch3_text = " ".join(
        b.text for b in doc.chapters[2].blocks if isinstance(b, (pdoc.HeadingBlock, pdoc.ParagraphBlock))
    )
    assert "용역수행 방법" in ch2_text
    assert "분석 절차" in ch2_text
    assert "추진전략 A" in ch3_text
    assert "전략 본문" in ch3_text
    # Crossover check: ch2 content does NOT appear in ch3 and vice versa.
    assert "용역수행 방법" not in ch3_text
    assert "추진전략 A" not in ch2_text


def test_build_document_untagged_content_defaults_to_ch03(
    empty_company, empty_client, short_schedule
):
    md = "## 어디 챕터일까\n- 태그 없는 본문\n"
    doc = pdoc.build_document(md, _intake(), empty_company, empty_client, short_schedule)
    ch3_paras = [
        b for b in doc.chapters[2].blocks if isinstance(b, pdoc.ParagraphBlock)
    ]
    assert any("태그 없는 본문" in p.text for p in ch3_paras)


def test_build_document_chapter_numbers_titles_are_fixed(
    empty_company, empty_client, short_schedule
):
    doc = pdoc.build_document("", _intake(), empty_company, empty_client, short_schedule)
    assert [c.number for c in doc.chapters] == [1, 2, 3]
    assert [c.title for c in doc.chapters] == ["업체 일반사항", "용역수행계획", "용역추진전략"]


# ---------------------------------------------------------------------------
# build_document — Ch01 populated from CompanyData
# ---------------------------------------------------------------------------


def test_build_document_ch01_fully_populated_from_company_data(
    loaded_company, empty_client, short_schedule
):
    doc = pdoc.build_document("", _intake(), loaded_company, empty_client, short_schedule)
    ch1 = doc.chapters[0]

    # Find the 5 expected Ch01 content blocks by caption hints.
    tables = [b for b in ch1.blocks if isinstance(b, pdoc.TableBlock)]
    images = [b for b in ch1.blocks if isinstance(b, pdoc.ImageBlock)]

    # Captions identify each block in §2.3 order.
    captions = [t.caption for t in tables]
    assert any("일반현황" in c for c in captions)
    assert any("경영상태" in c for c in captions)
    assert any("투입인력 요약" in c for c in captions)
    assert any("이력카드" in c for c in captions)
    assert any("유사용역 수행실적" in c for c in captions)
    # Org chart sentinel image present (Phase 4 writers swap in the PNG path).
    assert any(i.path == "<org_chart>" for i in images)
    # The general-status table actually carries the loaded company name.
    gen_status = next(t for t in tables if "일반현황" in t.caption)
    assert "더키(주)" in gen_status.markdown
    assert "홍길동" in gen_status.markdown
    # Personnel table carries the loaded person.
    personnel = next(t for t in tables if "투입인력 요약" in t.caption)
    assert "김에너지" in personnel.markdown


def test_build_document_ch02_includes_gantt_and_task_org_chart(
    empty_company, empty_client, short_schedule
):
    md = "<!-- ch:2 -->\n- 수행 방법 한 줄"
    doc = pdoc.build_document(md, _intake(period="6개월"), empty_company, empty_client, short_schedule)
    ch2 = doc.chapters[1]
    tables = [b for b in ch2.blocks if isinstance(b, pdoc.TableBlock)]
    images = [b for b in ch2.blocks if isinstance(b, pdoc.ImageBlock)]
    assert any("간트차트" in t.caption or "용역수행 일정" in t.caption for t in tables)
    # Gantt table preserves the period in its header.
    gantt = next(t for t in tables if "용역수행 일정" in t.caption)
    assert "6개월" in gantt.markdown  # last column label
    # Task-org-chart sentinel present.
    assert any(i.path == "<task_org_chart>" for i in images)


# ---------------------------------------------------------------------------
# build_document — cover / submission form / TOC / footer
# ---------------------------------------------------------------------------


def test_build_document_cover_and_submission_pull_from_intake_and_client(
    empty_company, empty_client, short_schedule
):
    intake = _intake(project_name="산업발전부문 목표관리제 연구")
    doc = pdoc.build_document("", intake, empty_company, empty_client, short_schedule)
    assert doc.cover.project_name == "산업발전부문 목표관리제 연구"
    assert doc.cover.organization_name == empty_company.name
    assert doc.cover.client_logo_path == empty_client.logo_path
    assert doc.submission_form.salutation == empty_client.salutation
    assert doc.submission_form.pm == "김에너지"
    assert doc.footer.project_name == intake["detected_fields"]["project_name"]
    assert doc.footer.organization == empty_company.name
    # TOC mirrors chapter ordering.
    assert [t.chapter_no for t in doc.toc] == [1, 2, 3]
