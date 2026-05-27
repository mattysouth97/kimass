"""Tests for services.proposal_data — YAML loaders + markdown renderers."""

import os
from pathlib import Path

import pytest

from tests._rfp_mode import rfp_mode_skipif

pytestmark = rfp_mode_skipif

from services import proposal_data as pd


_MISSING = "[확인 필요]"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def cfg_dir(tmp_path: Path) -> Path:
    return tmp_path


@pytest.fixture
def populated_cfg(cfg_dir: Path) -> Path:
    (cfg_dir / "company.yaml").write_text(
        """
company:
  name: 더키
  ceo: 홍길동
  business_area: ICT 컨설팅
  address: 서울시 강남구
  phone: "02-0000-0000"
  fax: "02-0000-0001"
  founded: "2015"
  history:
    - "2015 설립"
    - "2020 ISO 27001"

financials:
  - year: 2022
    revenue: 1500
    net_income: 200
    total_assets: 3000
    total_liabilities: 1000
    capital: 2000
  - year: 2023
    revenue: 1800
    net_income: 250
    total_assets: 3200
    total_liabilities: 1100
    capital: 2100
  - year: 2024
    revenue: 2100
    net_income: 320
    total_assets: 3500
    total_liabilities: 1200
    capital: 2300

org_chart:
  name: 대표이사
  children:
    - name: 컨설팅본부
      children:
        - name: 데이터팀
        - name: 시스템팀

personnel:
  - name: 김PM
    role: 사업관리자
    grade: 특급
    age: 만 42세
    certs: PMP
    career:
      - project: A 사업
        period: "6개월"
        duty: PM
        client: 발주처A
        note: ""

similar_projects:
  - name: A 사업
    period: "2023.01 ~ 2023.06"
    amount: "100,000"
    client: 발주처A
    role: 주관
""",
        encoding="utf-8",
    )
    (cfg_dir / "clients.yaml").write_text(
        """
_default:
  salutation: "○○ 이사장 귀하"
  display_name: "기본 발주처"
  logo_path: ""
한국에너지공단:
  salutation: "한국에너지공단 이사장 귀하"
  display_name: "한국에너지공단"
  logo_path: "/tmp/logo.png"
""",
        encoding="utf-8",
    )
    (cfg_dir / "schedule_template.yaml").write_text(
        """
- name: 분석
  start_frac: 0.0
  end_frac: 0.2
- name: 설계
  start_frac: 0.15
  end_frac: 0.5
- name: 개발
  start_frac: 0.4
  end_frac: 0.9
""",
        encoding="utf-8",
    )
    return cfg_dir


# ---------------------------------------------------------------------------
# load_company
# ---------------------------------------------------------------------------


def test_load_company_full(populated_cfg: Path):
    co = pd.load_company(populated_cfg)
    assert co.name == "더키"
    assert co.ceo == "홍길동"
    assert co.business_area == "ICT 컨설팅"
    assert "2015 설립" in co.history
    assert len(co.financials) == 3
    assert co.org_chart is not None
    assert co.org_chart.name == "대표이사"
    assert len(co.org_chart.children) == 1
    assert co.org_chart.children[0].name == "컨설팅본부"
    assert len(co.personnel) == 1
    assert co.personnel[0].name == "김PM"
    assert len(co.similar_projects) == 1
    assert co.similar_projects[0].name == "A 사업"


def test_load_company_missing_file_gives_placeholders(cfg_dir: Path):
    co = pd.load_company(cfg_dir)  # no company.yaml present
    assert co.name == _MISSING
    assert co.ceo == _MISSING
    assert co.history == []
    assert co.personnel == []


def test_load_company_partial_yaml_fills_placeholders(cfg_dir: Path):
    (cfg_dir / "company.yaml").write_text(
        "company:\n  name: 더키\n",
        encoding="utf-8",
    )
    co = pd.load_company(cfg_dir)
    assert co.name == "더키"
    assert co.ceo == _MISSING
    assert co.business_area == _MISSING


def test_load_company_respects_env_override(populated_cfg: Path, monkeypatch):
    monkeypatch.setattr(pd, "CONFIG_DIR", populated_cfg)
    co = pd.load_company()  # no arg → uses module-level CONFIG_DIR
    assert co.name == "더키"


# ---------------------------------------------------------------------------
# load_client
# ---------------------------------------------------------------------------


def test_load_client_known_agency(populated_cfg: Path):
    client = pd.load_client("한국에너지공단", populated_cfg)
    assert client.display_name == "한국에너지공단"
    assert "이사장 귀하" in client.salutation
    assert client.logo_path == "/tmp/logo.png"


def test_load_client_unknown_falls_back_to_default(populated_cfg: Path):
    client = pd.load_client("아무발주처", populated_cfg)
    assert client.salutation == "○○ 이사장 귀하"
    assert client.display_name in {"기본 발주처", "아무발주처"} or client.display_name == "기본 발주처"


def test_load_client_no_file_uses_safe_defaults(cfg_dir: Path):
    client = pd.load_client("X", cfg_dir)
    assert client.salutation == "○○ 이사장 귀하"


# ---------------------------------------------------------------------------
# load_schedule_template
# ---------------------------------------------------------------------------


def test_load_schedule_template(populated_cfg: Path):
    tasks = pd.load_schedule_template(populated_cfg)
    assert [t.name for t in tasks] == ["분석", "설계", "개발"]
    assert tasks[0].start_frac == 0.0
    assert tasks[0].end_frac == 0.2


def test_load_schedule_template_missing_file(cfg_dir: Path):
    assert pd.load_schedule_template(cfg_dir) == []


# ---------------------------------------------------------------------------
# Renderers
# ---------------------------------------------------------------------------


def test_render_general_status_table(populated_cfg: Path):
    co = pd.load_company(populated_cfg)
    out = pd.render_general_status_table(co)
    assert "회사명" in out
    assert "더키" in out
    assert "대표자" in out
    assert "주요연혁" in out
    # 8 data rows + header + separator
    assert out.count("\n") >= 9


def test_render_financials_table_three_year_columns(populated_cfg: Path):
    co = pd.load_company(populated_cfg)
    out = pd.render_financials_table(co.financials)
    # Header should have 4 cells (구분 + 3 years)
    header_line = out.splitlines()[0]
    assert header_line.count("|") == 5
    assert "매출액" in out
    assert "당기순이익" in out
    assert "총자산" in out
    assert "총부채" in out
    assert "총자본금" in out


def test_render_financials_table_pads_missing_years():
    out = pd.render_financials_table([])
    header_line = out.splitlines()[0]
    assert header_line.count("|") == 5
    assert _MISSING in out


def test_render_personnel_summary_table_headers(populated_cfg: Path):
    co = pd.load_company(populated_cfg)
    out = pd.render_personnel_summary_table(co.personnel)
    for header in ["구분", "성명(연령)", "참여기간", "기술등급", "직위", "자격증", "유사분야경력"]:
        assert header in out
    assert "김PM" in out


def test_render_personnel_summary_empty():
    out = pd.render_personnel_summary_table([])
    assert "구분" in out and _MISSING in out


def test_render_personnel_cards_includes_career_section(populated_cfg: Path):
    co = pd.load_company(populated_cfg)
    out = pd.render_personnel_cards(co.personnel)
    assert "김PM 이력 카드" in out
    assert "경력사항" in out
    assert "A 사업" in out


def test_render_similar_projects_table_headers(populated_cfg: Path):
    co = pd.load_company(populated_cfg)
    out = pd.render_similar_projects_table(co.similar_projects)
    for header in ["계약명", "계약기간", "계약금액", "발주처", "비고"]:
        assert header in out
    assert "A 사업" in out


def test_render_gantt_table_column_count(populated_cfg: Path):
    tasks = pd.load_schedule_template(populated_cfg)
    out = pd.render_gantt_table(tasks, period_months=5)
    header_line = out.splitlines()[0]
    # 과업내용 + 5 month columns = 6 cells → 7 pipes
    assert header_line.count("|") == 7
    assert "1개월" in out
    assert "5개월" in out
    assert "███" in out


def test_render_gantt_table_empty_tasks_still_renders():
    out = pd.render_gantt_table([], period_months=3)
    header_line = out.splitlines()[0]
    assert header_line.count("|") == 5


# ---------------------------------------------------------------------------
# RequirementsLedger (Phase D — W1 L0–L4, Task T1)
# ---------------------------------------------------------------------------


_SAMPLE_EXTRACTED = {
    "full_text": "irrelevant for the consolidator",
    "sections": [
        {
            "title": "사업 개요",
            "content": "BEMS 시스템 구축 및 통합 관리 플랫폼 개발",
        },
        {
            "title": "기술 요구사항",
            "content": "에너지 최적화 알고리즘 + IoT 게이트웨이 연동 + 실시간 모니터링",
        },
        {
            "title": "제출 서류",
            "content": "기술제안서, 가격제안서, 회사소개서",
        },
    ],
    "detected_fields": {
        "발주처": "○○공단",
        "제출 기한": "2026-06-30",
    },
}


def test_build_requirements_ledger_creates_one_entry_per_section():
    ledger = pd.build_requirements_ledger(_SAMPLE_EXTRACTED)
    assert len(ledger.entries) == 3
    titles = [e.source_section for e in ledger.entries]
    assert titles == ["사업 개요", "기술 요구사항", "제출 서류"]
    texts = [e.requirement_text for e in ledger.entries]
    assert "BEMS" in texts[0]
    assert "IoT 게이트웨이" in texts[1]


def test_build_requirements_ledger_req_ids_are_deterministic_and_unique():
    a = pd.build_requirements_ledger(_SAMPLE_EXTRACTED)
    b = pd.build_requirements_ledger(_SAMPLE_EXTRACTED)
    ids_a = [e.req_id for e in a.entries]
    ids_b = [e.req_id for e in b.entries]
    # Same input → same ids (deterministic).
    assert ids_a == ids_b
    # All ids unique within a ledger.
    assert len(set(ids_a)) == len(ids_a)
    # Ids follow REQ-<hex> shape (8-char hash suffix).
    for rid in ids_a:
        assert rid.startswith("REQ-")
        assert len(rid) == len("REQ-") + 8


def test_build_requirements_ledger_different_content_yields_different_id():
    other = {
        "full_text": "",
        "sections": [{"title": "사업 개요", "content": "전혀 다른 내용"}],
        "detected_fields": {},
    }
    base = pd.build_requirements_ledger(_SAMPLE_EXTRACTED)
    alt = pd.build_requirements_ledger(other)
    # Same title, different content → different req_id.
    assert base.entries[0].req_id != alt.entries[0].req_id


def test_build_requirements_ledger_empty_section_content_defaults_to_placeholder():
    extracted = {
        "full_text": "",
        "sections": [
            {"title": "기술 요구사항", "content": ""},
            {"title": "제출 기한"},  # no 'content' key at all
        ],
        "detected_fields": {},
    }
    ledger = pd.build_requirements_ledger(extracted)
    assert len(ledger.entries) == 2
    assert ledger.entries[0].requirement_text == _MISSING
    assert ledger.entries[1].requirement_text == _MISSING


def test_build_requirements_ledger_applies_weights_from_dict():
    weights = {"기술 요구사항": 0.5, "사업 개요": 0.3}
    ledger = pd.build_requirements_ledger(_SAMPLE_EXTRACTED, weights=weights)
    by_title = {e.source_section: e for e in ledger.entries}
    assert by_title["사업 개요"].weight == 0.3
    assert by_title["기술 요구사항"].weight == 0.5
    # Title not in weights → defaults to 0.0.
    assert by_title["제출 서류"].weight == 0.0


def test_build_requirements_ledger_carries_detected_fields_and_required_sections():
    ledger = pd.build_requirements_ledger(
        _SAMPLE_EXTRACTED,
        required_sections=["사업이해", "기술제안", "수행계획"],
    )
    assert ledger.detected_fields["발주처"] == "○○공단"
    assert ledger.detected_fields["제출 기한"] == "2026-06-30"
    assert ledger.required_sections == ["사업이해", "기술제안", "수행계획"]


def test_build_requirements_ledger_handles_malformed_input_gracefully():
    """Missing/wrong-type top-level keys should not crash — degrade to empty."""
    ledger = pd.build_requirements_ledger({})
    assert ledger.entries == []
    assert ledger.detected_fields == {}
    assert ledger.required_sections == []

    ledger2 = pd.build_requirements_ledger({"sections": "not a list"})
    assert ledger2.entries == []


def test_build_requirements_ledger_skips_non_dict_section_items():
    """A parser glitch yielding a non-dict in sections must be skipped, not crash."""
    extracted = {
        "sections": [
            {"title": "사업 개요", "content": "ok"},
            "garbage",
            None,
            {"title": "기술 요구사항", "content": "ok2"},
        ],
        "detected_fields": {},
    }
    ledger = pd.build_requirements_ledger(extracted)
    assert len(ledger.entries) == 2
    assert ledger.entries[0].source_section == "사업 개요"
    assert ledger.entries[1].source_section == "기술 요구사항"
