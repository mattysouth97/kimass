"""Tests for services.proposal_l1_strategist (Phase D — W1 L0–L4, Task T2)."""

import pytest

from tests._rfp_mode import rfp_mode_skipif

pytestmark = rfp_mode_skipif


class _FakeAnthropic:
    """Stand-in Anthropic client whose messages.create() returns a fixed text
    block. Lets tests exercise the strategist's JSON-parsing path without a
    network call. Mirrors the helper in test_deep_research.py."""

    def __init__(self, text):
        self._text = text
        self.messages = self

    def create(self, **kwargs):
        block = type("Block", (), {"text": self._text})()
        return type("Resp", (), {"content": [block]})()


def _sample_ledger():
    from services.proposal_data import build_requirements_ledger
    return build_requirements_ledger({
        "sections": [
            {"title": "사업 개요", "content": "BEMS 시스템 구축"},
            {"title": "기술 요구사항", "content": "IoT 게이트웨이 연동"},
        ],
        "detected_fields": {"발주처": "○○공단"},
    })


def test_strategize_happy_path_returns_typed_output(monkeypatch):
    from services import proposal_l1_strategist as l1
    payload = (
        '{"win_themes": ['
        '{"name": "에너지 효율 극대화", "rationale": "TheKIE의 BEMS 역량을 활용해 운영비 30% 절감",'
        ' "linked_req_ids": ["REQ-aaaaaaaa", "REQ-bbbbbbbb"]},'
        '{"name": "검증된 IoT 게이트웨이", "rationale": "100+ 사이트 운영 실적",'
        ' "linked_req_ids": ["REQ-cccccccc"]}],'
        '"section_outlines": ['
        '{"section_slug": "사업이해", "headings": ["배경", "목표", "범위"]},'
        '{"section_slug": "기술제안", "headings": ["아키텍처", "통합 방안", "보안"]},'
        '{"section_slug": "수행계획", "headings": ["단계별 일정", "투입인력"]},'
        '{"section_slug": "관리방안", "headings": ["품질관리", "리스크", "커뮤니케이션"]},'
        '{"section_slug": "회사역량", "headings": ["주요 실적", "조직"]}]}'
    )
    client = _FakeAnthropic(payload)
    out = l1.strategize(_sample_ledger(), "회사 요약", client=client)

    assert len(out.win_themes) == 2
    assert out.win_themes[0].name == "에너지 효율 극대화"
    assert out.win_themes[0].linked_req_ids == ["REQ-aaaaaaaa", "REQ-bbbbbbbb"]
    assert len(out.section_outlines) == 5
    by_slug = {s.section_slug: s for s in out.section_outlines}
    assert set(by_slug.keys()) == set(l1.W1_SECTIONS)
    assert by_slug["기술제안"].headings == ["아키텍처", "통합 방안", "보안"]


def test_strategize_tolerates_markdown_fenced_json(monkeypatch):
    from services import proposal_l1_strategist as l1
    fenced = (
        '```json\n'
        '{"win_themes": [{"name": "n", "rationale": "r", "linked_req_ids": []}],'
        ' "section_outlines": [{"section_slug": "사업이해", "headings": ["h"]}]}\n'
        '```'
    )
    client = _FakeAnthropic(fenced)
    out = l1.strategize(_sample_ledger(), "회사 요약", client=client)
    assert len(out.win_themes) == 1
    assert out.win_themes[0].name == "n"


def test_strategize_unknown_section_slug_filtered():
    from services import proposal_l1_strategist as l1
    payload = (
        '{"win_themes": [],'
        '"section_outlines": ['
        '{"section_slug": "사업이해", "headings": ["ok"]},'
        '{"section_slug": "잘못된섹션", "headings": ["bad"]}]}'
    )
    out = l1.strategize(_sample_ledger(), "회사 요약", client=_FakeAnthropic(payload))
    assert len(out.section_outlines) == 1
    assert out.section_outlines[0].section_slug == "사업이해"


def test_strategize_malformed_json_returns_empty_output_no_crash():
    from services import proposal_l1_strategist as l1
    out = l1.strategize(_sample_ledger(), "회사 요약", client=_FakeAnthropic("not json"))
    assert out.win_themes == []
    assert out.section_outlines == []


def test_strategize_llm_infra_error_returns_empty_output():
    from services import proposal_l1_strategist as l1

    class _Boom:
        @property
        def messages(self):
            return self
        def create(self, **kw):
            raise RuntimeError("network down")

    out = l1.strategize(_sample_ledger(), "회사 요약", client=_Boom())
    assert out.win_themes == []
    assert out.section_outlines == []


def test_strategize_tolerates_non_list_top_level_fields():
    from services import proposal_l1_strategist as l1
    payload = '{"win_themes": "not a list", "section_outlines": null}'
    out = l1.strategize(_sample_ledger(), "회사 요약", client=_FakeAnthropic(payload))
    assert out.win_themes == []
    assert out.section_outlines == []


def test_strategize_skips_non_dict_theme_items():
    from services import proposal_l1_strategist as l1
    payload = (
        '{"win_themes": ['
        '{"name": "good", "rationale": "r", "linked_req_ids": []},'
        '"garbage",'
        'null,'
        '{"name": "also good", "rationale": "r2", "linked_req_ids": ["REQ-aa"]}],'
        '"section_outlines": []}'
    )
    out = l1.strategize(_sample_ledger(), "회사 요약", client=_FakeAnthropic(payload))
    assert len(out.win_themes) == 2
    assert out.win_themes[0].name == "good"
    assert out.win_themes[1].name == "also good"


def test_w1_sections_constant_matches_phase_d_spec():
    """Phase D plan §3 + D1: 5 sections — 사업이해, 기술제안, 수행계획, 관리방안, 회사역량."""
    from services.proposal_l1_strategist import W1_SECTIONS
    assert W1_SECTIONS == ("사업이해", "기술제안", "수행계획", "관리방안", "회사역량")
