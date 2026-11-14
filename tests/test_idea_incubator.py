import json
from datetime import datetime, timedelta, timezone

import pytest

from core.idea_incubator import IdeaIncubator, IdeaIncubatorError


def test_save_get_and_auto_category(tmp_path):
    store = IdeaIncubator(tmp_path / "ideas.json")

    idea = store.save("App per tradurre il linguaggio dei segni")

    assert idea["category"] == "tech"
    assert idea["status"] == "active"
    assert idea["remind_at"] is None
    assert store.get(idea["id"]) == idea


def test_list_filters_by_status(tmp_path):
    store = IdeaIncubator(tmp_path / "ideas.json")
    active = store.save("Pianificare una passeggiata")
    archived = store.save("Organizzare documenti")
    store.update(archived["id"], status="archived")

    assert [idea["id"] for idea in store.list()] == [active["id"]]
    assert [idea["id"] for idea in store.list("archived")] == [archived["id"]]


def test_update_changes_text_category_and_reminder(tmp_path):
    store = IdeaIncubator(tmp_path / "ideas.json")
    idea = store.save("Idea iniziale")
    remind_at = "2026-11-20T09:00:00+00:00"

    updated = store.update(
        idea["id"],
        text="Nuova idea",
        category="tech-accessibility",
        remind_at=remind_at,
    )

    assert updated["text"] == "Nuova idea"
    assert updated["category"] == "tech-accessibility"
    assert datetime.fromisoformat(updated["remind_at"]) == datetime.fromisoformat(
        remind_at
    )
    assert updated["updated_at"] >= idea["updated_at"]


def test_delete_returns_false_for_missing_idea(tmp_path):
    store = IdeaIncubator(tmp_path / "ideas.json")
    idea = store.save("Eliminare questa idea")

    assert store.delete(idea["id"]) is True
    assert store.delete(idea["id"]) is False
    assert store.get(idea["id"]) is None


def test_due_for_reminder_observes_24_hour_cooldown(tmp_path):
    now = datetime(2026, 11, 20, 10, tzinfo=timezone.utc)
    store = IdeaIncubator(tmp_path / "ideas.json", clock=lambda: now)
    idea = store.save("Idea da ricordare")
    store.update(idea["id"], remind_at=(now - timedelta(minutes=1)).isoformat())

    assert [item["id"] for item in store.due_for_reminder(now)] == [idea["id"]]
    store.mark_reminded(idea["id"])
    assert store.due_for_reminder(now + timedelta(hours=23, minutes=59)) == []
    assert [item["id"] for item in store.due_for_reminder(
        now + timedelta(hours=24)
    )] == [idea["id"]]


def test_sanitization_rejects_long_text_and_removes_control_characters(tmp_path):
    store = IdeaIncubator(tmp_path / "ideas.json")

    with pytest.raises(ValueError, match="2000 caratteri"):
        store.save("x" * 2001)

    idea = store.save("  Idea\x00 con\tcontrolli\r\n ")
    assert idea["text"] == "Idea concontrolli"


def test_corrupt_storage_raises_explicit_error(tmp_path):
    path = tmp_path / "ideas.json"
    path.write_text("{not-json", encoding="utf-8")
    store = IdeaIncubator(path)

    with pytest.raises(IdeaIncubatorError, match="JSON non valido"):
        store.list()


def test_save_persists_across_instances(tmp_path):
    path = tmp_path / "ideas.json"
    saved = IdeaIncubator(path).save("Un'idea persistente")

    assert IdeaIncubator(path).get(saved["id"]) == saved
    assert json.loads(path.read_text(encoding="utf-8"))["ideas"] == [saved]


def test_invalid_document_shape_is_rejected(tmp_path):
    path = tmp_path / "ideas.json"
    path.write_text('{"ideas": {}}', encoding="utf-8")

    with pytest.raises(IdeaIncubatorError, match="lista 'ideas'"):
        IdeaIncubator(path).list()
