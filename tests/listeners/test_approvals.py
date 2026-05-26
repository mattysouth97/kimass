"""listeners/approvals.py 유닛 테스트."""

import logging
from unittest.mock import MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# 헬퍼: register_approvals 핸들러를 캡처하는 fake app
# ---------------------------------------------------------------------------

def _make_mock_app():
    """fake app.action 데코레이터로 핸들러를 registered dict에 수집합니다."""
    registered: dict = {}

    def fake_action(action_id):
        def deco(fn):
            registered[action_id] = fn
            return fn
        return deco

    mock_app = MagicMock()
    mock_app.action = fake_action
    return mock_app, registered


def _make_body(approval_id: str) -> dict:
    """최소한의 Bolt action body를 구성합니다."""
    return {
        "actions": [{"value": approval_id}],
        "channel": {"id": "C123"},
        "message": {"ts": "111.222", "thread_ts": "111.222"},
    }


def _make_mock_client():
    return MagicMock()


def _make_mock_logger():
    return MagicMock(spec=logging.Logger)


# ---------------------------------------------------------------------------
# 모듈 import — _PENDING을 각 테스트 전에 초기화
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def clear_pending():
    """각 테스트 전후로 _PENDING을 비웁니다."""
    import listeners.approvals as approvals_mod
    approvals_mod._PENDING.clear()
    yield
    approvals_mod._PENDING.clear()


# ---------------------------------------------------------------------------
# register_pending 테스트
# ---------------------------------------------------------------------------

class TestRegisterPending:
    def test_stores_operation(self):
        from listeners.approvals import register_pending, _PENDING
        op = {"kind": "create_project", "args": {"intake": {}},
              "thread_ts": "ts1", "channel_id": "C1"}
        register_pending("aid-1", op)
        assert _PENDING["aid-1"] is op

    def test_second_call_overwrites(self):
        from listeners.approvals import register_pending, _PENDING
        op1 = {"kind": "create_project", "args": {}, "thread_ts": "ts1", "channel_id": "C1"}
        op2 = {"kind": "update_status", "args": {}, "thread_ts": "ts2", "channel_id": "C2"}
        register_pending("aid-dup", op1)
        register_pending("aid-dup", op2)
        assert _PENDING["aid-dup"] is op2


# ---------------------------------------------------------------------------
# build_approval_blocks 테스트
# ---------------------------------------------------------------------------

class TestBuildApprovalBlocks:
    def setup_method(self):
        from listeners.approvals import build_approval_blocks
        self.blocks = build_approval_blocks("test-id-99", "테스트 요약입니다.")

    def test_returns_two_blocks(self):
        assert len(self.blocks) == 2

    def test_section_has_summary(self):
        section = self.blocks[0]
        assert section["type"] == "section"
        assert "테스트 요약입니다." in section["text"]["text"]

    def test_actions_block_has_three_buttons(self):
        actions = self.blocks[1]
        assert actions["type"] == "actions"
        assert len(actions["elements"]) == 3

    def test_action_ids(self):
        elements = self.blocks[1]["elements"]
        ids = [e["action_id"] for e in elements]
        assert "kb_approve" in ids
        assert "kb_edit" in ids
        assert "kb_skip" in ids

    def test_approval_id_in_each_button_value(self):
        elements = self.blocks[1]["elements"]
        for elem in elements:
            assert elem["value"] == "test-id-99"

    def test_approve_button_is_primary(self):
        elements = self.blocks[1]["elements"]
        approve = next(e for e in elements if e["action_id"] == "kb_approve")
        assert approve.get("style") == "primary"

    def test_other_buttons_have_no_primary_style(self):
        elements = self.blocks[1]["elements"]
        for elem in elements:
            if elem["action_id"] != "kb_approve":
                assert elem.get("style") != "primary"


# ---------------------------------------------------------------------------
# kb_approve 핸들러 테스트
# ---------------------------------------------------------------------------

class TestKbApprove:
    def _setup(self):
        mock_app, registered = _make_mock_app()
        with patch("listeners.approvals.projects") as mock_projects:
            from listeners.approvals import register_approvals
            register_approvals(mock_app)
        # 핸들러가 등록된 후 projects mock은 모듈 수준에서 교체해야 함
        return registered

    def test_create_project_calls_service_and_posts_success(self):
        import listeners.approvals as mod
        mock_app, registered = _make_mock_app()

        with patch.object(mod, "projects") as mock_projects:
            mod.register_approvals(mock_app)
            intake = {"project_name": "테스트 프로젝트"}
            mod.register_pending("aid-cp", {
                "kind": "create_project",
                "args": {"intake": intake},
                "thread_ts": "111.222",
                "channel_id": "C123",
            })
            client = _make_mock_client()
            ack = MagicMock()
            body = _make_body("aid-cp")
            registered["kb_approve"](ack=ack, body=body, client=client, logger=_make_mock_logger())

        ack.assert_called_once()
        mock_projects.create_project_page.assert_called_once_with(intake)
        client.chat_postMessage.assert_called_once()
        call_kwargs = client.chat_postMessage.call_args[1]
        assert "✅" in call_kwargs["text"]
        assert "aid-cp" not in mod._PENDING

    def test_update_status_calls_service_with_correct_args(self):
        import listeners.approvals as mod
        mock_app, registered = _make_mock_app()

        with patch.object(mod, "projects") as mock_projects:
            mod.register_approvals(mock_app)
            mod.register_pending("aid-us", {
                "kind": "update_status",
                "args": {"page_id": "page-xyz", "status": "✅ 완료"},
                "thread_ts": "111.222",
                "channel_id": "C123",
            })
            client = _make_mock_client()
            registered["kb_approve"](ack=MagicMock(), body=_make_body("aid-us"),
                                     client=client, logger=_make_mock_logger())

        mock_projects.update_project_status.assert_called_once_with("page-xyz", "✅ 완료")

    def test_unknown_approval_id_posts_expired_message(self):
        import listeners.approvals as mod
        mock_app, registered = _make_mock_app()

        with patch.object(mod, "projects"):
            mod.register_approvals(mock_app)
            client = _make_mock_client()
            body = _make_body("nonexistent-id")
            registered["kb_approve"](ack=MagicMock(), body=body,
                                     client=client, logger=_make_mock_logger())

        client.chat_postMessage.assert_called_once()
        call_kwargs = client.chat_postMessage.call_args[1]
        assert "이미 처리되었거나 만료된" in call_kwargs["text"]

    def test_approval_id_removed_after_approve(self):
        import listeners.approvals as mod
        mock_app, registered = _make_mock_app()

        with patch.object(mod, "projects"):
            mod.register_approvals(mock_app)
            mod.register_pending("aid-rm", {
                "kind": "create_project",
                "args": {"intake": {}},
                "thread_ts": "111.222",
                "channel_id": "C123",
            })
            registered["kb_approve"](ack=MagicMock(), body=_make_body("aid-rm"),
                                     client=_make_mock_client(), logger=_make_mock_logger())

        assert "aid-rm" not in mod._PENDING

    def test_projects_exception_is_swallowed_and_error_posted(self):
        import listeners.approvals as mod
        mock_app, registered = _make_mock_app()

        with patch.object(mod, "projects") as mock_projects:
            mock_projects.create_project_page.side_effect = RuntimeError("Notion 장애")
            mod.register_approvals(mock_app)
            mod.register_pending("aid-err", {
                "kind": "create_project",
                "args": {"intake": {}},
                "thread_ts": "111.222",
                "channel_id": "C123",
            })
            client = _make_mock_client()
            logger = _make_mock_logger()
            # 예외가 핸들러 밖으로 나오지 않아야 합니다
            registered["kb_approve"](ack=MagicMock(), body=_make_body("aid-err"),
                                     client=client, logger=logger)

        logger.exception.assert_called()
        client.chat_postMessage.assert_called()


# ---------------------------------------------------------------------------
# kb_edit 핸들러 테스트
# ---------------------------------------------------------------------------

class TestKbEdit:
    def test_keeps_pending_op_and_sets_edit_pending(self):
        import listeners.approvals as mod
        mock_app, registered = _make_mock_app()

        with patch.object(mod, "projects"):
            mod.register_approvals(mock_app)
            mod.register_pending("aid-ed", {
                "kind": "create_project",
                "args": {"intake": {}},
                "thread_ts": "111.222",
                "channel_id": "C123",
            })
            registered["kb_edit"](ack=MagicMock(), body=_make_body("aid-ed"),
                                  client=_make_mock_client(), logger=_make_mock_logger())

        assert "aid-ed" in mod._PENDING
        assert mod._PENDING["aid-ed"]["edit_pending"] is True

    def test_posts_edit_prompt_message(self):
        import listeners.approvals as mod
        mock_app, registered = _make_mock_app()

        with patch.object(mod, "projects"):
            mod.register_approvals(mock_app)
            mod.register_pending("aid-ed2", {
                "kind": "create_project",
                "args": {"intake": {}},
                "thread_ts": "111.222",
                "channel_id": "C123",
            })
            client = _make_mock_client()
            registered["kb_edit"](ack=MagicMock(), body=_make_body("aid-ed2"),
                                  client=client, logger=_make_mock_logger())

        client.chat_postMessage.assert_called_once()
        call_kwargs = client.chat_postMessage.call_args[1]
        assert "무엇을 수정할까요" in call_kwargs["text"]

    def test_edit_exception_is_swallowed(self):
        import listeners.approvals as mod
        mock_app, registered = _make_mock_app()

        with patch.object(mod, "projects"):
            mod.register_approvals(mock_app)
            mod.register_pending("aid-ed3", {
                "kind": "create_project",
                "args": {"intake": {}},
                "thread_ts": "111.222",
                "channel_id": "C123",
            })
            client = _make_mock_client()
            client.chat_postMessage.side_effect = RuntimeError("Slack 오류")
            logger = _make_mock_logger()
            # 예외가 핸들러 밖으로 나오지 않아야 합니다
            registered["kb_edit"](ack=MagicMock(), body=_make_body("aid-ed3"),
                                  client=client, logger=logger)

        logger.exception.assert_called()


# ---------------------------------------------------------------------------
# kb_skip 핸들러 테스트
# ---------------------------------------------------------------------------

class TestKbSkip:
    def test_removes_from_pending(self):
        import listeners.approvals as mod
        mock_app, registered = _make_mock_app()

        with patch.object(mod, "projects"):
            mod.register_approvals(mock_app)
            mod.register_pending("aid-sk", {
                "kind": "create_project",
                "args": {"intake": {}},
                "thread_ts": "111.222",
                "channel_id": "C123",
            })
            registered["kb_skip"](ack=MagicMock(), body=_make_body("aid-sk"),
                                  client=_make_mock_client(), logger=_make_mock_logger())

        assert "aid-sk" not in mod._PENDING

    def test_posts_skip_message(self):
        import listeners.approvals as mod
        mock_app, registered = _make_mock_app()

        with patch.object(mod, "projects"):
            mod.register_approvals(mock_app)
            mod.register_pending("aid-sk2", {
                "kind": "create_project",
                "args": {"intake": {}},
                "thread_ts": "111.222",
                "channel_id": "C123",
            })
            client = _make_mock_client()
            registered["kb_skip"](ack=MagicMock(), body=_make_body("aid-sk2"),
                                  client=client, logger=_make_mock_logger())

        client.chat_postMessage.assert_called_once()
        call_kwargs = client.chat_postMessage.call_args[1]
        assert "건너뛰었습니다" in call_kwargs["text"]
        assert "Notion에 저장하지 않았습니다" in call_kwargs["text"]

    def test_skip_exception_is_swallowed(self):
        import listeners.approvals as mod
        mock_app, registered = _make_mock_app()

        with patch.object(mod, "projects"):
            mod.register_approvals(mock_app)
            mod.register_pending("aid-sk3", {
                "kind": "create_project",
                "args": {"intake": {}},
                "thread_ts": "111.222",
                "channel_id": "C123",
            })
            client = _make_mock_client()
            client.chat_postMessage.side_effect = RuntimeError("Slack 오류")
            logger = _make_mock_logger()
            registered["kb_skip"](ack=MagicMock(), body=_make_body("aid-sk3"),
                                  client=client, logger=logger)

        logger.exception.assert_called()


# ---------------------------------------------------------------------------
# W1 RFP gate-override (Phase D — Task T8)
# ---------------------------------------------------------------------------


class TestBuildW1GateBlockedBlocks:
    def test_returns_section_plus_actions_with_two_buttons(self):
        from listeners.approvals import build_w1_gate_blocked_blocks
        blocks = build_w1_gate_blocked_blocks("aid-w1-1",
                                              ["REQ-aa: 누락", "weak 가격"])
        assert len(blocks) == 2
        assert blocks[0]["type"] == "section"
        assert blocks[1]["type"] == "actions"
        elements = blocks[1]["elements"]
        assert len(elements) == 2
        action_ids = {e["action_id"] for e in elements}
        assert action_ids == {"w1_force_proceed", "w1_request_edit"}
        # Both buttons carry the approval_id in their value.
        for e in elements:
            assert e["value"] == "aid-w1-1"
        # The 강제 진행 button is styled primary.
        force_btn = next(e for e in elements if e["action_id"] == "w1_force_proceed")
        assert force_btn.get("style") == "primary"

    def test_renders_failures_into_section_text(self):
        from listeners.approvals import build_w1_gate_blocked_blocks
        blocks = build_w1_gate_blocked_blocks("aid", ["fail one", "fail two"])
        text = blocks[0]["text"]["text"]
        assert "fail one" in text and "fail two" in text

    def test_caps_rendered_failures_at_ten_with_truncation_note(self):
        from listeners.approvals import build_w1_gate_blocked_blocks
        many = [f"fail {i}" for i in range(15)]
        text = build_w1_gate_blocked_blocks("aid", many)[0]["text"]["text"]
        assert "fail 0" in text
        assert "fail 9" in text
        assert "fail 10" not in text  # truncated
        assert "5건 생략" in text or "외 5건" in text


class TestHandleW1ForceProceed:
    def test_pops_pending_op_and_calls_orchestrator_with_gate_override(self):
        import listeners.approvals as approvals
        approvals._PENDING["aid-fp1"] = {
            "kind": "w1_rfp_gate_blocked",
            "args": {"intake": {"sections": []}, "company_deck_summary": "deck"},
            "thread_ts": "111.222",
            "channel_id": "C1",
        }

        captured = {}

        def fake_orch(intake, *, company_deck_summary, gate_override):
            captured["intake"] = intake
            captured["deck"] = company_deck_summary
            captured["override"] = gate_override
            return {"blocked": False, "gate_overrides": ["compliance"]}

        posts = []
        result = approvals.handle_w1_force_proceed(
            "aid-fp1",
            post_message=lambda ch, ts, text: posts.append((ch, ts, text)),
            orchestrator=fake_orch,
        )
        assert captured["override"] is True
        assert captured["deck"] == "deck"
        assert result["blocked"] is False
        # Pending op has been popped — not retryable.
        assert "aid-fp1" not in approvals._PENDING
        # User got a success message mentioning the overridden gate.
        assert len(posts) == 1
        assert "강제 진행" in posts[0][2]
        assert "compliance" in posts[0][2]

    def test_expired_approval_returns_None_without_posting(self):
        import listeners.approvals as approvals
        posts = []
        result = approvals.handle_w1_force_proceed(
            "missing",
            post_message=lambda ch, ts, text: posts.append((ch, ts, text)),
            orchestrator=lambda *a, **kw: {},
        )
        assert result is None
        assert posts == []

    def test_rerun_still_blocked_posts_block_message(self):
        import listeners.approvals as approvals
        approvals._PENDING["aid-fp2"] = {
            "args": {"intake": {}}, "thread_ts": "1", "channel_id": "C",
        }
        posts = []
        approvals.handle_w1_force_proceed(
            "aid-fp2",
            post_message=lambda ch, ts, text: posts.append(text),
            orchestrator=lambda intake, **kw: {"blocked": True, "gate_overrides": []},
        )
        assert any("차단" in t for t in posts)

    def test_orchestrator_exception_posts_error_and_returns_None(self):
        import listeners.approvals as approvals
        approvals._PENDING["aid-fp3"] = {
            "args": {"intake": {}}, "thread_ts": "1", "channel_id": "C",
        }
        posts = []

        def boom(*a, **kw):
            raise RuntimeError("network down")

        result = approvals.handle_w1_force_proceed(
            "aid-fp3",
            post_message=lambda ch, ts, text: posts.append(text),
            orchestrator=boom,
        )
        assert result is None
        assert any("network down" in t for t in posts)


class TestHandleW1RequestEdit:
    def test_sets_edit_pending_flag_and_prompts_user(self):
        import listeners.approvals as approvals
        approvals._PENDING["aid-edit1"] = {
            "args": {"intake": {}}, "thread_ts": "1", "channel_id": "C",
        }
        posts = []
        result = approvals.handle_w1_request_edit(
            "aid-edit1",
            post_message=lambda ch, ts, text: posts.append(text),
        )
        # Op remains pending (not popped) and is now flagged for edit.
        assert "aid-edit1" in approvals._PENDING
        assert approvals._PENDING["aid-edit1"]["w1_edit_pending"] is True
        assert result is approvals._PENDING["aid-edit1"]
        # User got a prompt.
        assert len(posts) == 1
        assert "수정" in posts[0]

    def test_expired_approval_returns_None_without_posting(self):
        import listeners.approvals as approvals
        posts = []
        result = approvals.handle_w1_request_edit(
            "missing",
            post_message=lambda ch, ts, text: posts.append(text),
        )
        assert result is None
        assert posts == []


class TestRegisterApprovalsRegistersW1Actions:
    def test_w1_force_proceed_action_is_registered(self):
        from listeners.approvals import register_approvals
        mock_app, registered = _make_mock_app()
        register_approvals(mock_app)
        assert "w1_force_proceed" in registered
        assert "w1_request_edit" in registered

    def test_w1_force_proceed_handler_dispatches_to_module_helper(self, monkeypatch):
        from listeners import approvals
        # Replace the orchestrator with a fake that records the call.
        called = {}
        monkeypatch.setattr(
            approvals, "handle_w1_force_proceed",
            lambda aid, *, post_message, orchestrator=None: called.setdefault("aid", aid),
        )
        mock_app, registered = _make_mock_app()
        approvals.register_approvals(mock_app)
        registered["w1_force_proceed"](
            ack=MagicMock(), body=_make_body("aid-rt"),
            client=_make_mock_client(), logger=_make_mock_logger(),
        )
        assert called["aid"] == "aid-rt"
