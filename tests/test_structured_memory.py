"""Structured memory: provenance, confidence ranking, verifiable forgetting."""

import pytest

from memory.structured_memory import StructuredMemory


@pytest.fixture
def mem(tmp_path):
    memory = StructuredMemory(tmp_path / "m.db")
    yield memory
    memory.close()


def test_user_fact_outranks_agent_inference(mem):
    mem.remember("deploy target is azure", source="agent")
    mem.remember("deploy target is hetzner", source="user")
    hits = mem.recall("deploy target")
    assert [h["source"] for h in hits][0] == "user"
    assert hits[0]["confidence"] > hits[1]["confidence"]


def test_duplicate_is_reinforced_not_duplicated(mem):
    first = mem.remember("python is 3.13", source="agent")
    second = mem.remember("python is 3.13", source="user")
    assert first == second
    item = mem.get(first)
    assert item["source"] == "user" and item["confidence"] > 0.9 - 1e-9


def test_confidence_adjustment_and_min_filter(mem):
    item_id = mem.remember("the api is stable", source="agent")
    assert mem.contradict(item_id, 0.3) == pytest.approx(0.2)
    assert mem.recall("api stable", min_confidence=0.4) == []
    assert mem.recall("api stable")


def test_forget_wipes_content_and_is_verifiable(mem):
    item_id = mem.remember("the secret plan is pineapple", source="user")
    assert mem.forget(item_id, "user asked")
    assert mem.recall("pineapple") == []
    assert mem.get(item_id)["content"] == ""
    assert mem.verify_forgotten(item_id)
    assert not mem.verify_forgotten(mem.remember("still here"))
    assert not mem.forget(item_id)


def test_episodic_and_procedural_kinds(mem):
    mem.record_episode("ran pytest", "3 failures", context={"cmd": "pytest"})
    mem.learn_procedure("release", ["bump version", "tag", "publish"])
    assert mem.recall("pytest", kind="episodic")[0]["context"] == {"cmd": "pytest"}
    assert mem.recall("release", kind="procedural")[0]["context"]["steps"][1] == "tag"
    assert mem.recall("release", kind="episodic") == []


def test_context_for_shows_provenance_and_validates_input(mem):
    mem.remember("prefers dark theme", source="user")
    text = mem.context_for("dark theme")
    assert "source=user" in text and "confidence=0.90" in text
    assert mem.context_for("nothing matches zzz") == ""
    with pytest.raises(ValueError):
        mem.remember("x", source="bot")
