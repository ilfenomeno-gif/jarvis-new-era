import json

import pytest

from actions import local_rag_index, local_rag_remove, local_rag_search


@pytest.mark.parametrize(
    "module",
    [local_rag_index, local_rag_search, local_rag_remove],
)
def test_local_rag_actions_are_disabled_by_default(monkeypatch, module):
    monkeypatch.delenv(module.FEATURE_FLAG, raising=False)

    result = json.loads(module.run({
        "root_id": "docs",
        "query": "local text",
        "consent": True,
    }))

    assert result == {"ok": False, "error": "disabled"}


def test_index_action_requires_consent_before_accessing_index(monkeypatch):
    monkeypatch.setenv(local_rag_index.FEATURE_FLAG, "1")
    monkeypatch.setattr(
        local_rag_index,
        "LocalRAG",
        lambda: pytest.fail("unconsented indexing must not access the database"),
    )

    result = json.loads(local_rag_index.run({"root_id": "docs", "consent": False}))

    assert result["error"] == "explicit_consent_required"


def test_search_shows_citations_locally_and_returns_no_document_text(monkeypatch):
    monkeypatch.setenv(local_rag_search.FEATURE_FLAG, "1")
    private_output = []

    class FakeRAG:
        def search(self, query, *, root_id, limit):
            assert (query, root_id, limit) == ("local phrase", "docs", 3)
            return [{
                "root_id": "docs",
                "relative_path": "notes.md",
                "start_line": 4,
                "end_line": 5,
                "excerpt": "private document snippet",
            }]

    monkeypatch.setattr(local_rag_search, "LocalRAG", FakeRAG)
    result = json.loads(local_rag_search.run(
        {
            "query": "local phrase",
            "root_id": "docs",
            "limit": 3,
            "consent": True,
        },
        show_private_local=private_output.append,
    ))

    assert "private document snippet" in private_output[0]
    assert "notes.md:4-5" in private_output[0]
    assert result == {
        "ok": True,
        "result_count": 1,
        "displayed_locally": True,
        "message": "Risultati e citazioni mostrati solo nella HUD locale.",
    }
    assert "private document snippet" not in str(result)


def test_search_fails_closed_when_private_local_display_is_unavailable(monkeypatch):
    monkeypatch.setenv(local_rag_search.FEATURE_FLAG, "1")
    monkeypatch.setattr(
        local_rag_search,
        "LocalRAG",
        lambda: pytest.fail("search must not run without a private display"),
    )

    with pytest.raises(RuntimeError, match="ricerca non eseguita"):
        local_rag_search.run({
            "query": "local phrase",
            "consent": True,
        })


def test_remove_action_requires_consent_before_index_mutation(monkeypatch):
    monkeypatch.setenv(local_rag_remove.FEATURE_FLAG, "1")
    monkeypatch.setattr(
        local_rag_remove,
        "LocalRAG",
        lambda: pytest.fail("unconsented removal must not access the database"),
    )

    result = json.loads(local_rag_remove.run({
        "root_id": "docs",
        "consent": False,
    }))

    assert result["error"] == "explicit_consent_required"
