"""Tests for services.question_blocks Block Kit builder.

Regression for the production bug surfaced 2026-05-19 in the bot test session:
every ask_user_question Slack post failed with
  'action_id "akq_option" already exists [json-pointer:/blocks/1/elements/1/action_id]'
because all N option buttons shared the same action_id. Slack requires
action_id to be unique within the containing block.
"""

import re

import pytest

from services import question_blocks as qb


def test_each_option_button_has_unique_action_id():
    """Slack rejects duplicate action_ids inside the same block."""
    blocks = qb.build_question_blocks(
        qid="abc123",
        question="어느 옵션을 선택하시겠습니까?",
        options=["선택지 A", "선택지 B", "선택지 C"],
    )
    actions_block = blocks[1]
    assert actions_block["type"] == "actions"
    action_ids = [el["action_id"] for el in actions_block["elements"]]
    assert len(action_ids) == len(set(action_ids)), (
        f"action_ids must be unique within a block; got {action_ids}"
    )


def test_option_action_ids_match_handler_regex():
    """The Bolt handler matches action_ids via regex — the builder must
    emit ids the handler will route. If either side changes, this test
    fails and forces the other to follow."""
    blocks = qb.build_question_blocks(
        qid="x", question="q", options=["a", "b", "c"],
    )
    elements = blocks[1]["elements"]
    option_pattern = re.compile(qb.OPTION_ACTION_ID_RE)
    for el in elements[:-1]:  # last element is the 'Other' button
        assert option_pattern.match(el["action_id"]), el["action_id"]
    assert elements[-1]["action_id"] == "akq_other"


def test_option_button_value_still_carries_qid_and_index():
    """The handler parses idx from value, not action_id — preserving that
    contract means the action_id rename doesn't ripple into the handler's
    selection logic."""
    blocks = qb.build_question_blocks(
        qid="qid42", question="q", options=["alpha", "beta"],
    )
    elements = blocks[1]["elements"]
    assert elements[0]["value"] == "qid42:0"
    assert elements[1]["value"] == "qid42:1"


def test_single_option_still_renders_without_collision():
    """Edge case: one option + one Other button. Two action_ids total."""
    blocks = qb.build_question_blocks(
        qid="z", question="q", options=["only"],
    )
    action_ids = [el["action_id"] for el in blocks[1]["elements"]]
    assert len(action_ids) == 2
    assert len(set(action_ids)) == 2


def test_max_options_cap_does_not_break_uniqueness():
    """Cap is 8 options + 1 Other = 9 unique action_ids."""
    blocks = qb.build_question_blocks(
        qid="q", question="q", options=[f"opt-{i}" for i in range(20)],
    )
    action_ids = [el["action_id"] for el in blocks[1]["elements"]]
    assert len(action_ids) == 9  # 8 options + 1 Other
    assert len(set(action_ids)) == 9
