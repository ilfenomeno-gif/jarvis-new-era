"""Long-term memory (RAG): indexing, search, clear, and injection into sub-agent prompts (no model download)."""

import json

import pytest

pytest.importorskip("chromadb")

from plugins import memory_rag, run_swarm, subagents  # noqa: E402
from plugins.fs_sandbox import FsSandbox  # noqa: E402


@pytest.fixture(autouse=True)
def local_embedder():
    memory_rag.set_embedder(memory_rag.HASH_EMBEDDER)  # deterministic, offline
    yield
    memory_rag.set_embedder(None)
    memory_rag.reset_clients()


@pytest.fixture
def ws(tmp_path):
    root = tmp_path / "workspace"
    (root / "Projects" / "2025-01-01_crypto").mkdir(parents=True)
    (root / ".reports").mkdir()
    (root / "Projects" / "2025-01-01_crypto" / "bitcoin.md").write_text(
        "# Bitcoin analysis\n\nBitcoin halving reduces miner rewards and historically precedes price rallies.\n",
        encoding="utf-8")
    (root / "Projects" / "2025-01-01_crypto" / "cooking.md").write_text(
        "# Ricetta\n\nPer la carbonara servono guanciale, pecorino romano, uova e pepe nero.\n", encoding="utf-8")
    (root / ".reports" / "report.md").write_text("Final report about ethereum staking yields.\n", encoding="utf-8")
    return root


def test_chunking_overlaps_long_paragraphs():
    chunks = memory_rag.chunk_text("word " * 600, size=500, overlap=50)
    assert len(chunks) > 3 and all(len(c) <= 500 for c in chunks)
    assert memory_rag.chunk_text("a\n\nb") == ["a\n\nb"]


def test_secrets_are_redacted_before_indexing(ws):
    (ws / "Projects" / "2025-01-01_crypto" / "notes.md").write_text(
        'config api_key = sk-ABCDEFGHIJKLMNOPQRSTUV\n"password": "hunter2"\nAuthorization: Bearer abcdef123456789\n',
        encoding="utf-8")
    (ws / "Projects" / ".env").write_text("TOKEN=abc", encoding="utf-8")
    assert memory_rag.index(workspace=ws)["ok"]
    res = memory_rag.search("password api key bearer", workspace=ws, max_distance=2)
    blob = json.dumps(res)
    assert "hunter2" not in blob and "ABCDEFGHIJKLMNOPQRSTUV" not in blob and "abcdef123456789" not in blob
    assert ".env" not in blob


def test_index_and_search_returns_file_references(ws):
    out = memory_rag.index(workspace=ws)
    assert out["ok"] and out["indexed_files"] == 3 and out["total_chunks"] >= 3
    assert (ws / ".memory").is_dir()
    res = memory_rag.search("bitcoin halving miner rewards", limit=2, workspace=ws)
    assert res["ok"] and res["results"]
    top = res["results"][0]
    assert top["path"] == "Projects/2025-01-01_crypto/bitcoin.md" and "halving" in top["text"]
    assert len(memory_rag.search("bitcoin", limit=1, workspace=ws, max_distance=2)["results"]) == 1


def test_unrelated_query_returns_nothing(ws):
    memory_rag.index(workspace=ws)
    assert memory_rag.search("zzqx quantum xylophone", workspace=ws)["results"] == []


def test_index_is_incremental_and_drops_deleted_files(ws):
    memory_rag.index(workspace=ws)
    again = memory_rag.index(workspace=ws)
    assert again["indexed_files"] == 0 and again["unchanged_files"] == 3
    (ws / ".reports" / "report.md").write_text("Totally new report on solar panels.\n", encoding="utf-8")
    (ws / "Projects" / "2025-01-01_crypto" / "cooking.md").unlink()
    third = memory_rag.index(workspace=ws)
    assert third["indexed_files"] == 1 and third["removed_files"] == 1
    paths = {h["path"] for h in memory_rag.search("carbonara solar panels", workspace=ws, max_distance=2, limit=10)["results"]}
    assert ".reports/report.md" in paths and not any("cooking" in p for p in paths)


def test_clear_empties_memory(ws):
    memory_rag.index(workspace=ws)
    assert memory_rag.clear(workspace=ws)["ok"]
    assert memory_rag.search("bitcoin", workspace=ws)["results"] == []


def test_plugin_run_entry_point(ws, monkeypatch):
    monkeypatch.setattr(memory_rag, "WORKSPACE", ws)
    assert json.loads(memory_rag.run({"action": "index"}))["ok"]
    res = json.loads(memory_rag.run({"action": "search", "query": "ethereum staking yields", "limit": 3}))
    assert res["ok"] and res["results"][0]["path"] == ".reports/report.md"
    assert json.loads(memory_rag.run({"action": "search"}))["ok"] is False
    assert json.loads(memory_rag.run({"action": "nope"}))["ok"] is False
    assert json.loads(memory_rag.run({"action": "clear"}))["ok"]


def test_run_swarm_index_reindexes_memory(ws, monkeypatch):
    monkeypatch.setattr(run_swarm, "FsSandbox", lambda: FsSandbox(allowed_roots=[str(ws)], config_path=ws / "none.json"))
    out = json.loads(run_swarm.run({"action": "index"}))
    assert out["ok"] and out["memory"]["ok"] and out["memory"]["indexed_files"] == 3


class _Provider:
    def __init__(self):
        self.seen = []

    def chat(self, messages, max_tokens=2048):
        self.seen.append(messages)
        return "done"


def _supervisor(ws, tmp_path, **kwargs):
    provider = _Provider()
    sup = subagents.Supervisor(
        sandbox=FsSandbox(allowed_roots=[str(ws)], config_path=tmp_path / "none.json"),
        config={}, provider_factory=lambda name, cfg, model=None: provider, max_retries=1, **kwargs)
    return sup, provider


def _prompt_text(provider):
    return "\n".join(m["content"] for msgs in provider.seen for m in msgs)


def test_past_memory_is_injected_into_subagent_context(ws, tmp_path):
    memory_rag.index(workspace=ws)
    sup, provider = _supervisor(ws, tmp_path)
    assert sup.delegate("researcher", "bitcoin halving miner rewards", project="p")["ok"]
    text = _prompt_text(provider)
    assert "Memoria passata" in text and "Projects/2025-01-01_crypto/bitcoin.md" in text
    assert "carbonara" not in text


def test_no_injection_when_memory_missing_irrelevant_or_disabled(ws, tmp_path):
    sup, provider = _supervisor(ws, tmp_path)  # nothing indexed yet
    sup.delegate("researcher", "bitcoin halving", project="p")
    assert "Memoria passata" not in _prompt_text(provider)

    memory_rag.index(workspace=ws)
    sup, provider = _supervisor(ws, tmp_path)
    sup.delegate("researcher", "zzqx quantum xylophone", project="q")
    assert "Memoria passata" not in _prompt_text(provider)

    sup, provider = _supervisor(ws, tmp_path, rag_memory=False)
    sup.delegate("researcher", "bitcoin halving miner rewards", project="r")
    assert "Memoria passata" not in _prompt_text(provider)


def test_broken_memory_never_fails_the_task(ws, tmp_path, monkeypatch):
    memory_rag.index(workspace=ws)

    def boom(*a, **k):
        raise RuntimeError("chroma exploded")

    monkeypatch.setattr(memory_rag, "_client", boom)
    sup, provider = _supervisor(ws, tmp_path)
    assert sup.delegate("researcher", "bitcoin halving miner rewards", project="p")["ok"]
    assert "Memoria passata" not in _prompt_text(provider)
    assert memory_rag.search("bitcoin", workspace=ws)["ok"] is False
