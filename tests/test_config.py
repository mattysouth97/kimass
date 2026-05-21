"""Tests for config.Config — the single behavior-config object."""
from __future__ import annotations

import pytest

from config import Config, PROPOSAL_MODES


def test_defaults_are_off_and_web_first():
    cfg = Config()
    assert cfg.proposal_mode == "off"
    assert cfg.kms_primary is False


def test_proposal_modes_constant():
    assert PROPOSAL_MODES == ("off", "autonomous", "interactive")


def test_load_reads_new_proposal_mode_var(monkeypatch):
    monkeypatch.setenv("SLACK_BOT_TOKEN", "x")
    monkeypatch.setenv("SLACK_APP_TOKEN", "x")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("NOTION_API_KEY", "x")
    monkeypatch.setenv("KIMBISEO_PROPOSAL_MODE", "interactive")
    assert Config.load().proposal_mode == "interactive"


def test_load_maps_legacy_rfp_flags(monkeypatch):
    for k in ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "ANTHROPIC_API_KEY", "NOTION_API_KEY"):
        monkeypatch.setenv(k, "x")
    monkeypatch.delenv("KIMBISEO_PROPOSAL_MODE", raising=False)
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_MODE", "1")
    monkeypatch.delenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", raising=False)
    assert Config.load().proposal_mode == "autonomous"


def test_load_rejects_both_legacy_flags(monkeypatch):
    for k in ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "ANTHROPIC_API_KEY", "NOTION_API_KEY"):
        monkeypatch.setenv(k, "x")
    monkeypatch.delenv("KIMBISEO_PROPOSAL_MODE", raising=False)
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_MODE", "1")
    monkeypatch.setenv("KIMBISEO_ENABLE_RFP_WRITER_MODE", "1")
    with pytest.raises(ValueError, match="proposal mode"):
        Config.load()


def test_load_fails_fast_on_missing_secret(monkeypatch):
    for k in ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "ANTHROPIC_API_KEY", "NOTION_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(SystemExit, match="NOTION_API_KEY|SLACK_BOT_TOKEN"):
        Config.load()


def test_load_rejects_invalid_proposal_mode(monkeypatch):
    for k in ("SLACK_BOT_TOKEN", "SLACK_APP_TOKEN", "ANTHROPIC_API_KEY", "NOTION_API_KEY"):
        monkeypatch.setenv(k, "x")
    monkeypatch.setenv("KIMBISEO_PROPOSAL_MODE", "batch")
    with pytest.raises(ValueError, match="KIMBISEO_PROPOSAL_MODE"):
        Config.load()
