import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from actions import (
    idea_delete,
    idea_list,
    idea_remind,
    idea_research,
    idea_save,
    idea_update,
)
from core.idea_incubator import IdeaIncubator

_ACTIONS = (
    idea_save,
    idea_list,
    idea_update,
    idea_delete,
    idea_remind,
    idea_research,
)


@pytest.mark.parametrize("module", _ACTIONS)
def test_idea_actions_are_disabled_by_default(monkeypatch, module):
    monkeypatch.delenv(module.FEATURE_FLAG, raising=False)

    result = json.loads(module.run({
        "text": "contenuto privato",
        "idea_id": "id",
        "when": "3d",
        "consent": True,
    }))

    assert result == {"ok": False, "error": "disabled"}


@pytest.mark.parametrize("module", _ACTIONS)
def test_idea_actions_require_consent_before_access(monkeypatch, module):
    monkeypatch.setenv(module.FEATURE_FLAG, "1")
    monkeypatch.setattr(
        "actions._idea_common.get_idea_store",
        lambda: pytest.fail("unconsented action must not access the store"),
    )

    result = json.loads(module.run({
        "text": "contenuto privato",
        "idea_id": "id",
        "when": "3d",
        "consent": False,
    }))

    assert result == {"ok": False, "error": "explicit_consent_required"}


def test_discovery_registers_idea_actions_only_when_flag_is_enabled(monkeypatch):
    from core.action_loader import discover_actions

    actions_dir = Path(__file__).resolve().parents[1] / "actions"
    monkeypatch.delenv("JARVIS_IDEA_INCUBATOR", raising=False)
    disabled = discover_actions(actions_dir, logger=lambda _message: None)
    assert not (disabled.names() & {module.TOOL["name"] for module in _ACTIONS})

    monkeypatch.setenv("JARVIS_IDEA_INCUBATOR", "1")
    enabled = discover_actions(actions_dir, logger=lambda _message: None)
    assert {module.TOOL["name"] for module in _ACTIONS} <= enabled.names()
    assert enabled.risk_class("idea_list") == "read"
    assert enabled.risk_class("idea_save") == "write"


def test_save_list_update_and_delete_flow(monkeypatch, tmp_path):
    from actions import _idea_common

    monkeypatch.setenv("JARVIS_IDEA_INCUBATOR", "1")
    store = IdeaIncubator(tmp_path / "ideas.json")
    monkeypatch.setattr(_idea_common, "get_idea_store", lambda: store)

    saved = json.loads(idea_save.run({
        "text": "App per accessibilità",
        "consent": True,
    }))
    assert saved["ok"] is True
    assert saved["category"] == "tech"

    listed = json.loads(idea_list.run({"consent": True}))
    assert listed == [{
        "id": saved["id"],
        "text": "App per accessibilità",
        "category": "tech",
        "created_at": store.get(saved["id"])["created_at"],
        "remind_at": None,
    }]

    updated = json.loads(idea_update.run({
        "idea_id": saved["id"],
        "text": "App accessibile",
        "category": "tech-accessibility",
        "consent": True,
    }))
    assert updated == {
        "ok": True,
        "id": saved["id"],
        "category": "tech-accessibility",
        "status": "active",
    }

    deleted = json.loads(idea_delete.run({
        "idea_id": saved["id"],
        "consent": True,
    }))
    assert deleted == {"ok": True}
    assert store.get(saved["id"]) is None


def test_remind_accepts_date_only_and_sets_local_morning(monkeypatch, tmp_path):
    from actions import _idea_common

    monkeypatch.setenv("JARVIS_IDEA_INCUBATOR", "1")
    store = IdeaIncubator(tmp_path / "ideas.json")
    idea = store.save("Da ricordare")
    monkeypatch.setattr(_idea_common, "get_idea_store", lambda: store)

    result = json.loads(idea_remind.run({
        "idea_id": idea["id"],
        "when": "2026-11-20",
        "consent": True,
    }))

    assert result["ok"] is True
    reminder = datetime.fromisoformat(result["remind_at"])
    assert reminder.date().isoformat() == "2026-11-20"
    assert reminder.hour == 9


def test_remind_rejects_invalid_date(monkeypatch):
    monkeypatch.setenv("JARVIS_IDEA_INCUBATOR", "1")
    with pytest.raises(ValueError, match="when deve essere"):
        idea_remind.run({
            "idea_id": "id",
            "when": "sometime",
            "consent": True,
        })


def test_remind_relative_dates_keep_local_wall_clock():
    from actions._idea_common import parse_reminder_when

    now = datetime(2026, 11, 20, 10, tzinfo=timezone.utc)
    local_now = now.astimezone()

    tomorrow = datetime.fromisoformat(parse_reminder_when("tomorrow", now))
    in_three_days = datetime.fromisoformat(parse_reminder_when("3d", now))

    assert tomorrow.date() == (local_now + timedelta(days=1)).date()
    assert tomorrow.hour == local_now.hour
    assert in_three_days.date() == (local_now + timedelta(days=3)).date()
    assert in_three_days.hour == local_now.hour


def test_research_uses_mocked_provider_and_does_not_save_results(
    monkeypatch, tmp_path
):
    from actions import _idea_common, web_search

    monkeypatch.setenv("JARVIS_IDEA_INCUBATOR", "1")
    store = IdeaIncubator(tmp_path / "ideas.json")
    idea = store.save("App di segni", category="tech")
    monkeypatch.setattr(_idea_common, "get_idea_store", lambda: store)
    calls = []

    def fake_search(query, *, max_results, redact_errors):
        calls.append((query, max_results))
        assert redact_errors is True
        return [
            {"title": "Articolo", "url": "https://example.test/article"},
            {"title": "URL non sicuro", "url": "javascript:alert(1)"},
        ]

    monkeypatch.setattr(web_search, "_ddg_search", fake_search)
    monkeypatch.setattr(
        web_search,
        "_run_bounded",
        lambda fn, **_kwargs: fn(),
    )

    result = json.loads(idea_research.run({
        "idea_id": idea["id"],
        "consent": True,
    }))

    assert calls == [("App di segni tech", 5)]
    assert result == {
        "ok": True,
        "sources": [{"title": "Articolo", "url": "https://example.test/article"}],
    }
    assert store.get(idea["id"]) == idea


def test_idea_tool_logs_redact_idea_text_and_list_results():
    from main import _tool_arguments_for_log, _tool_result_for_log

    private_text = "testo riservato da non registrare"
    arguments = {
        "idea_id": "idea-123",
        "category": "tech",
        "text": private_text,
        "consent": True,
    }

    safe_arguments = _tool_arguments_for_log("idea_update", arguments)
    safe_result = _tool_result_for_log(
        "idea_list",
        json.dumps([{"text": private_text}]),
    )

    assert safe_arguments == {
        "idea_id": "idea-123",
        "category": "tech",
        "consent": True,
    }
    assert private_text not in str(safe_arguments)
    assert safe_result == "[REDACTED]"


def test_research_provider_errors_do_not_log_the_idea_text(monkeypatch, capsys):
    from actions import web_search

    private_text = "idea con contenuto privato"

    class FakeDDGS:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def text(self, *_args, **_kwargs):
            raise RuntimeError(f"request failed for {private_text}")

    monkeypatch.setattr(web_search, "_get_ddgs", lambda: FakeDDGS)

    assert web_search._ddg_search(
        private_text,
        max_results=5,
        redact_errors=True,
    ) == []
    assert private_text not in capsys.readouterr().out
