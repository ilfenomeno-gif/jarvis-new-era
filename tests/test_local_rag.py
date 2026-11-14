import json

import pytest

from core.local_rag import LocalRAG


def _rag(tmp_path, root):
    allowlist = tmp_path / "allowlist.json"
    allowlist.write_text(
        json.dumps({"roots": {"docs": str(root)}}),
        encoding="utf-8",
    )
    return LocalRAG(
        allowlist_path=allowlist,
        index_path=tmp_path / "index.sqlite3",
    )


def test_index_and_search_return_file_and_line_citations(tmp_path):
    root = tmp_path / "authorized"
    root.mkdir()
    (root / "guide.md").write_text(
        "Heading\n\nUse local retrieval for this feature.\n",
        encoding="utf-8",
    )
    (root / "ignored.bin").write_bytes(b"not text")
    (root / ".hidden.md").write_text("private hidden phrase", encoding="utf-8")
    secret_dir = root / "secrets"
    secret_dir.mkdir()
    (secret_dir / "credentials.md").write_text(
        "private secret phrase",
        encoding="utf-8",
    )
    rag = _rag(tmp_path, root)

    indexed = rag.index_root("docs")
    results = rag.search("local retrieval", root_id="docs")

    assert indexed["indexed_files"] == 1
    assert indexed["indexed_chunks"] == 1
    assert results == [{
        "root_id": "docs",
        "relative_path": "guide.md",
        "start_line": 1,
        "end_line": 3,
        "excerpt": "Heading\nUse local retrieval for this feature.",
    }]


def test_reindex_replaces_stale_content_and_removal_clears_document(tmp_path):
    root = tmp_path / "authorized"
    root.mkdir()
    document = root / "notes.txt"
    document.write_text("obsolete zebra phrase", encoding="utf-8")
    rag = _rag(tmp_path, root)
    rag.index_root("docs")

    document.write_text("current cactus phrase", encoding="utf-8")
    rag.index_root("docs")
    assert rag.search("zebra", root_id="docs") == []
    assert len(rag.search("cactus", root_id="docs")) == 1

    removed = rag.remove("docs", "notes.txt")

    assert removed["removed_chunks"] == 1
    assert document.is_file()
    assert rag.search("cactus", root_id="docs") == []


def test_reindex_removes_documents_deleted_from_the_authorized_folder(tmp_path):
    root = tmp_path / "authorized"
    root.mkdir()
    document = root / "obsolete.md"
    document.write_text("obsolete comet phrase", encoding="utf-8")
    rag = _rag(tmp_path, root)
    rag.index_root("docs")

    document.unlink()
    refreshed = rag.index_root("docs")

    assert refreshed["indexed_files"] == 0
    assert rag.search("comet", root_id="docs") == []


def test_remove_all_clears_root_and_can_clean_index_for_missing_root(tmp_path):
    root = tmp_path / "authorized"
    root.mkdir()
    (root / "notes.txt").write_text("cleanup phrase", encoding="utf-8")
    rag = _rag(tmp_path, root)
    rag.index_root("docs")
    root.rename(tmp_path / "unavailable")

    removed = rag.remove("docs")

    assert removed["removed_chunks"] == 1


def test_allowlist_is_required_for_index_and_search(tmp_path):
    root = tmp_path / "authorized"
    root.mkdir()
    rag = _rag(tmp_path, root)

    with pytest.raises(PermissionError, match="non autorizzata"):
        rag.index_root("other")
    with pytest.raises(PermissionError, match="non autorizzata"):
        rag.search("private", root_id="other")


def test_search_requires_at_least_one_configured_root(tmp_path):
    root = tmp_path / "authorized"
    root.mkdir()
    rag = _rag(tmp_path, root)
    rag.allowlist_path.write_text('{"roots":{}}', encoding="utf-8")

    with pytest.raises(PermissionError, match="Nessuna cartella configurata"):
        rag.search("private")


def test_index_skips_reparse_entries(tmp_path, monkeypatch):
    root = tmp_path / "authorized"
    root.mkdir()
    (root / "normal.txt").write_text("ordinary phrase", encoding="utf-8")
    (root / "linked.txt").write_text("linked secret phrase", encoding="utf-8")
    rag = _rag(tmp_path, root)
    monkeypatch.setattr(
        rag,
        "_is_reparse_point",
        lambda path: path.name == "linked.txt",
    )

    result = rag.index_root("docs")

    assert result["indexed_files"] == 1
    assert len(rag.search("ordinary", root_id="docs")) == 1
    assert rag.search("linked", root_id="docs") == []


@pytest.mark.parametrize("relative_path", ["../outside.txt", "/absolute.txt", ""])
def test_remove_rejects_paths_outside_the_root(tmp_path, relative_path):
    root = tmp_path / "authorized"
    root.mkdir()
    rag = _rag(tmp_path, root)

    with pytest.raises(ValueError, match="relative_path"):
        rag.remove("docs", relative_path)


@pytest.mark.parametrize(
    ("query", "limit"),
    [("", 5), ("***", 5), ("valid", 0), ("valid", True), ("x" * 201, 5)],
)
def test_search_rejects_empty_or_unbounded_input(tmp_path, query, limit):
    root = tmp_path / "authorized"
    root.mkdir()
    rag = _rag(tmp_path, root)

    with pytest.raises(ValueError):
        rag.search(query, root_id="docs", limit=limit)


def test_reindex_aborts_without_discarding_old_data_when_scan_fails(tmp_path, monkeypatch):
    root = tmp_path / "authorized"
    root.mkdir()
    (root / "notes.txt").write_text("preserved phrase", encoding="utf-8")
    rag = _rag(tmp_path, root)
    rag.index_root("docs")
    monkeypatch.setattr(
        rag,
        "_scan",
        lambda _root: (_ for _ in ()).throw(RuntimeError("scan failed")),
    )

    with pytest.raises(RuntimeError, match="scan failed"):
        rag.index_root("docs")
    assert len(rag.search("preserved", root_id="docs")) == 1
