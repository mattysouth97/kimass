"""Tests for services.proposal_l2_section_agents (Phase D — W1 L0–L4, Task T3)."""

import pytest

from tests._rfp_mode import rfp_mode_skipif

pytestmark = rfp_mode_skipif


class _FakeAnthropic:
    """Records every messages.create() call and returns a fixed text block.
    Third occurrence of this helper (after test_deep_research + test_proposal_
    l1_strategist) — extract to a shared module on the next use."""

    def __init__(self, text):
        self._text = text
        self.messages = self
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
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


def _sample_themes():
    from services.proposal_l1_strategist import WinTheme
    return [
        WinTheme(name="에너지 효율 극대화", rationale="BEMS 운영 노하우", linked_req_ids=["REQ-aaaa"]),
        WinTheme(name="검증된 IoT 연동", rationale="100+ 사이트 실적", linked_req_ids=["REQ-bbbb"]),
    ]


def test_section_agents_registry_has_five_entries_with_w1_slugs():
    from services.proposal_l2_section_agents import SECTION_AGENTS
    from services.proposal_l1_strategist import W1_SECTIONS
    assert set(SECTION_AGENTS.keys()) == set(W1_SECTIONS)
    assert len(SECTION_AGENTS) == 5


def test_section_agents_have_distinct_system_prompts():
    """Each section's prompt must specialize the model to write THAT section."""
    from services.proposal_l2_section_agents import SECTION_AGENTS
    prompts = {slug: ag.system_prompt for slug, ag in SECTION_AGENTS.items()}
    # Every prompt mentions its own slug.
    for slug, prompt in prompts.items():
        assert slug in prompt, f"{slug} not in its own prompt"
    # All prompts are distinct.
    assert len(set(prompts.values())) == 5


def test_draft_section_passes_section_specific_system_prompt_to_client():
    from services.proposal_l2_section_agents import draft_section, SECTION_AGENTS
    client = _FakeAnthropic("## 기술제안\n\n### 아키텍처\n본문...\n")
    draft_section("기술제안", _sample_ledger(), _sample_themes(), ["아키텍처", "통합"], client=client)
    assert len(client.calls) == 1
    assert client.calls[0]["system"] == SECTION_AGENTS["기술제안"].system_prompt


def test_draft_section_returns_model_markdown_unchanged():
    from services.proposal_l2_section_agents import draft_section
    text = "## 사업이해\n\n### 배경\n본문 단락 1.\n\n### 목표\n본문 단락 2.\n"
    out = draft_section("사업이해", _sample_ledger(), _sample_themes(), ["배경", "목표"],
                        client=_FakeAnthropic(text))
    assert out == text


def test_draft_section_serializes_themes_and_ledger_into_user_message():
    from services.proposal_l2_section_agents import draft_section
    client = _FakeAnthropic("ok")
    draft_section("수행계획", _sample_ledger(), _sample_themes(), ["일정", "인력"], client=client)
    user_msg = client.calls[0]["messages"][0]["content"]
    # Themes appear by name.
    assert "에너지 효율 극대화" in user_msg
    # Outline headings appear.
    assert "일정" in user_msg and "인력" in user_msg
    # Ledger entries appear with REQ- ids.
    assert "REQ-" in user_msg


def test_draft_section_unknown_slug_raises():
    from services.proposal_l2_section_agents import draft_section
    with pytest.raises(KeyError):
        draft_section("존재하지않는섹션", _sample_ledger(), _sample_themes(), [], client=_FakeAnthropic("x"))


def test_draft_all_sections_parallel_returns_dict_with_5_entries():
    from services.proposal_l1_strategist import StrategyOutput, SectionOutline
    from services.proposal_l2_section_agents import draft_all_sections_parallel
    strategy = StrategyOutput(
        win_themes=_sample_themes(),
        section_outlines=[
            SectionOutline(section_slug="사업이해", headings=["배경"]),
            SectionOutline(section_slug="기술제안", headings=["아키텍처"]),
            SectionOutline(section_slug="수행계획", headings=["일정"]),
            SectionOutline(section_slug="관리방안", headings=["품질"]),
            SectionOutline(section_slug="회사역량", headings=["실적"]),
        ],
    )
    client = _FakeAnthropic("## section markdown\nbody.\n")
    result = draft_all_sections_parallel(_sample_ledger(), strategy, client=client)
    assert set(result.keys()) == {"사업이해", "기술제안", "수행계획", "관리방안", "회사역량"}
    for slug, md in result.items():
        assert md.strip(), f"{slug} returned empty"


def test_draft_all_sections_parallel_isolates_per_section_errors(monkeypatch):
    """If one section's LLM call fails, the others still complete."""
    from services import proposal_l2_section_agents as l2
    from services.proposal_l1_strategist import StrategyOutput, SectionOutline

    call_count = {"n": 0}

    def flaky_draft(slug, ledger, themes, headings, *, client=None):
        call_count["n"] += 1
        if slug == "관리방안":
            raise RuntimeError("LLM down for this section")
        return f"## {slug}\nbody\n"

    monkeypatch.setattr(l2, "draft_section", flaky_draft)

    strategy = StrategyOutput(
        win_themes=[],
        section_outlines=[SectionOutline(section_slug=s, headings=["h"])
                          for s in ("사업이해", "기술제안", "수행계획", "관리방안", "회사역량")],
    )
    result = l2.draft_all_sections_parallel(_sample_ledger(), strategy, client=None)
    assert call_count["n"] == 5
    # The 4 healthy sections returned content.
    assert "사업이해" in result and result["사업이해"].strip()
    assert "기술제안" in result and result["기술제안"].strip()
    # The failed section is present with the [확인 필요] placeholder so the
    # orchestrator sees the gap explicitly rather than missing the key.
    assert "관리방안" in result
    assert "[확인 필요]" in result["관리방안"]


def test_draft_all_sections_parallel_falls_back_when_no_outlines_provided():
    """If StrategyOutput.section_outlines is empty (e.g. L1 returned empty),
    draft_all_sections_parallel must still produce all 5 sections using
    empty/default headings."""
    from services.proposal_l1_strategist import StrategyOutput
    from services.proposal_l2_section_agents import draft_all_sections_parallel
    client = _FakeAnthropic("## section\nbody\n")
    result = draft_all_sections_parallel(_sample_ledger(),
                                         StrategyOutput(win_themes=[], section_outlines=[]),
                                         client=client)
    assert set(result.keys()) == {"사업이해", "기술제안", "수행계획", "관리방안", "회사역량"}
