"""Tests for services.agent_router.classify — keyword-based agent selection."""

import pytest

from services.agent_router import classify


@pytest.mark.parametrize("text", [
    "Figma 파일 검토 부탁드립니다",
    "로고 디자인 시안 만들어줘",
    "UI 컴포넌트 정리해줘",
    "포스터 디자인 의견 부탁",
    "design system 검토",
    "디자인 가이드라인 만들어줘",
    "와이어프레임 봐줘",
    "UX 흐름 검토",
    "mockup 만들어줘",
    # Korean Figma transliteration must route to design — previously
    # missed and fell through to planning (which has notion_create_page).
    "피그마 파일 만들어줘",
    "피그마에 시안 올려줘",
    # Presentation deliverables — visual, not document drafts.
    "PPT 만들어줘",
    "발표자료 슬라이드 작성해줘",
    "프레젠테이션 디자인 검토",
    # Visual / graphic deliverables.
    "인포그래픽 만들어줘",
    "배너 디자인 부탁",
    "브로슈어 시안 검토",
    "일러스트 추가해줘",
])
def test_design_keywords_route_to_design(text):
    assert classify(text) == "design"


@pytest.mark.parametrize("text", [
    "경쟁사 조사해줘",
    "경쟁사 분석 부탁",
    "이 입찰 경쟁 구도 알려줘",
    "삼성SDS 기업 조사해줘",
    "LG CNS 회사 조사 부탁드립니다",
    "경쟁업체 동향 정리해줘",
    "competitor research 부탁",
    "competitive analysis 해줘",
    "이 분야 벤치마킹 좀",
    "유사 공고 낙찰 이력 조사",
])
def test_competitor_keywords_route_to_competitor(text):
    assert classify(text) == "competitor"


@pytest.mark.parametrize("text", [
    "EMS 제안서 초안 작성해줘",
    "오늘 입찰공고 알려줘",
    "Notion 페이지 찾아줘",
    "정부 과제 검색",
    "회의록 작성",
    "안녕",
    "도움말",
])
def test_non_design_non_competitor_routes_to_planning(text):
    assert classify(text) == "planning"


def test_design_wins_over_competitor_when_both_present():
    """Order is design → competitor → planning: a message naming a visual
    deliverable routes to design even if it also mentions a competitor."""
    assert classify("경쟁사 비교 발표자료 만들어줘") == "design"
    assert classify("경쟁사 인포그래픽 작성") == "design"


def test_empty_text_routes_to_planning():
    assert classify("") == "planning"


def test_case_insensitive():
    assert classify("FIGMA 파일") == "design"
    assert classify("DESIGN 시스템") == "design"
    assert classify("COMPETITOR 조사") == "competitor"
