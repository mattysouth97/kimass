import time
import pytest
from services.run_budget import (
    RunBudget,
    BudgetExceededError,
    FALLBACK_MSG_COMPOSE,
    FALLBACK_MSG_RESEARCH,
)


# ---------------------------------------------------------------------------
# BudgetExceededError attributes
# ---------------------------------------------------------------------------

def test_budget_exceeded_error_attributes():
    err = BudgetExceededError("research", 10.5, 8.0)
    assert err.phase == "research"
    assert err.elapsed_s == 10.5
    assert err.cap_s == 8.0
    assert "research budget exceeded" in str(err)
    assert "10s" in str(err)
    assert "8" in str(err)


def test_budget_exceeded_error_is_runtime_error():
    err = BudgetExceededError("draft", 5.0, 3.0)
    assert isinstance(err, RuntimeError)


# ---------------------------------------------------------------------------
# Fallback Korean constants
# ---------------------------------------------------------------------------

def test_fallback_msg_compose_is_defined():
    assert FALLBACK_MSG_COMPOSE
    assert "시간 예산 초과" in FALLBACK_MSG_COMPOSE
    assert "초안" in FALLBACK_MSG_COMPOSE


def test_fallback_msg_research_is_defined():
    assert FALLBACK_MSG_RESEARCH
    assert "외부 검색 시간 초과" in FALLBACK_MSG_RESEARCH
    assert "내부 자료" in FALLBACK_MSG_RESEARCH


# ---------------------------------------------------------------------------
# check() raises after cap exceeded — fast caps + tiny sleep
# ---------------------------------------------------------------------------

def test_check_research_raises_when_exceeded():
    budget = RunBudget(research_s=0)
    budget.start("research")
    time.sleep(0.01)
    with pytest.raises(BudgetExceededError) as exc_info:
        budget.check("research")
    assert exc_info.value.phase == "research"
    assert exc_info.value.cap_s == 0


def test_check_draft_raises_when_exceeded():
    budget = RunBudget(draft_s=0)
    budget.start("draft")
    time.sleep(0.01)
    with pytest.raises(BudgetExceededError) as exc_info:
        budget.check("draft")
    assert exc_info.value.phase == "draft"
    assert exc_info.value.cap_s == 0


def test_check_compose_raises_when_exceeded():
    budget = RunBudget(compose_s=0)
    budget.start("compose")
    time.sleep(0.01)
    with pytest.raises(BudgetExceededError) as exc_info:
        budget.check("compose")
    assert exc_info.value.phase == "compose"
    assert exc_info.value.cap_s == 0


def test_check_does_not_raise_within_cap():
    budget = RunBudget(research_s=60)
    budget.start("research")
    # Should not raise — we're well within the cap
    budget.check("research")


# ---------------------------------------------------------------------------
# elapsed_total_s()
# ---------------------------------------------------------------------------

def test_elapsed_total_s_is_positive_float():
    budget = RunBudget()
    elapsed = budget.elapsed_total_s()
    assert isinstance(elapsed, float)
    assert elapsed >= 0.0


def test_elapsed_total_s_increases_over_time():
    budget = RunBudget()
    t1 = budget.elapsed_total_s()
    time.sleep(0.01)
    t2 = budget.elapsed_total_s()
    assert t2 > t1


# ---------------------------------------------------------------------------
# start() idempotence / reset behaviour
# ---------------------------------------------------------------------------

def test_start_records_phase():
    budget = RunBudget(research_s=60)
    budget.start("research")
    assert "research" in budget._phase_started


def test_start_resets_phase_clock():
    budget = RunBudget(research_s=60)
    budget.start("research")
    first = budget._phase_started["research"]
    time.sleep(0.02)
    budget.start("research")
    second = budget._phase_started["research"]
    # Second start should be later than the first
    assert second > first


# ---------------------------------------------------------------------------
# Unknown phase raises AttributeError
# ---------------------------------------------------------------------------

def test_check_nonexistent_phase_raises_attribute_error():
    budget = RunBudget()
    budget.start("nonexistent")
    time.sleep(0.01)
    with pytest.raises(AttributeError):
        budget.check("nonexistent")
