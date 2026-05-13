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
])
def test_design_keywords_route_to_design(text):
    assert classify(text) == "design"


@pytest.mark.parametrize("text", [
    "EMS 제안서 초안 작성해줘",
    "오늘 입찰공고 알려줘",
    "Notion 페이지 찾아줘",
    "정부 과제 검색",
    "회의록 작성",
    "안녕",
    "도움말",
])
def test_non_design_routes_to_planning(text):
    assert classify(text) == "planning"


def test_empty_text_routes_to_planning():
    assert classify("") == "planning"


def test_case_insensitive():
    assert classify("FIGMA 파일") == "design"
    assert classify("DESIGN 시스템") == "design"
