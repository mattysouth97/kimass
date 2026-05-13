"""End-to-end smoke test: router selects right agent based on user text."""

from unittest.mock import MagicMock, patch

from services import agent as agent_mod


def _ok_response():
    resp = MagicMock()
    resp.content = [MagicMock(type="text", text="ok")]
    resp.stop_reason = "end_turn"
    return resp


def test_e2e_planning_message_uses_planning_profile():
    captured = {"system": None, "tools": None}

    def capture(**kwargs):
        captured["system"] = kwargs["system"]
        captured["tools"] = kwargs.get("tools")
        return _ok_response()

    with patch.object(agent_mod, "_client") as mock_client:
        mock_client.messages.create.side_effect = capture
        agent_mod.run(user_text="EMS 제안서 작성", thread_ts="T_planning")

    assert "Notion" in captured["system"] or "notion" in captured["system"]
    tool_names = {t["name"] for t in captured["tools"]}
    assert "g2b_search_bids" in tool_names
    assert "notion_archive_page" in tool_names


def test_e2e_design_message_uses_design_profile():
    captured = {"system": None, "tools": None}

    def capture(**kwargs):
        captured["system"] = kwargs["system"]
        captured["tools"] = kwargs.get("tools")
        return _ok_response()

    with patch.object(agent_mod, "_client") as mock_client:
        mock_client.messages.create.side_effect = capture
        agent_mod.run(user_text="Figma 디자인 시안 검토", thread_ts="T_design")

    assert "디자인" in captured["system"]
    assert "Figma" in captured["system"]
    tool_names = {t["name"] for t in captured["tools"]}
    assert tool_names == {"ask_user_question", "web_search", "web_fetch"}
