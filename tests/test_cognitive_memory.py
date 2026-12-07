"""Fase 6 CI gates: cognitive hierarchical memory, lazy TF-IDF semantic index, consolidation & PromptContextBuilder."""
from __future__ import annotations

import time
from pathlib import Path

from memory import (
    HierarchicalMemory,
    PromptContextBuilder,
    SemanticMemory,
    WorkingMemory,
)


def test_working_memory_attend_demotes_zero_relevance_recent_items() -> None:
    """WorkingMemory.attend() ranks relevant items above more recent zero-relevance items."""
    wm = WorkingMemory(maxlen=10)
    wm.push("audio", "Configura microfono USB per acquisizione vocale", tags=("audio", "mic"))
    wm.push("weather", "Controlla previsioni meteo weekend", tags=("meteo",))
    wm.push("chat", "Saluto serale generico senza contesto tecnico", tags=("chat",))
    wm.push("chat", "Buonanotte e grazie mille", tags=("chat",))

    ranked = wm.attend("microfono acquisizione vocale", limit=4)
    assert len(ranked) == 4
    top_item, top_weight = ranked[0]
    assert top_item.topic == "audio"
    assert top_weight > ranked[1][1]
    assert ranked[-1][1] <= 0.05


def test_semantic_memory_lazy_build_and_corpus_tfidf_scoring() -> None:
    """SemanticMemory remains lazy until first query() and scores using corpus TF-IDF."""
    sem = SemanticMemory()
    # Common term "sistema" appears in all docs; rare term "kasa" / "termostato" distinguishes doc_target
    sem.add("doc_common_1", "Controllo sistema generale rete locale monitor")
    sem.add("doc_common_2", "Controllo sistema disco memoria cpu processo")
    sem.add("doc_common_3", "Controllo sistema audio uscita altoparlanti")
    sem.add("doc_target", "Controllo termostato kasa cucina temperatura")
    assert sem.is_built is False

    hits = sem.query("sistema termostato kasa", top_k=4)
    assert sem.is_built is True
    assert hits and hits[0][0] == "doc_target"

    # Adding a new doc invalidates lazy index until next query()
    sem.add("doc_extra", "Nuovo promemoria dentistico martedi")
    assert sem.is_built is False
    hits2 = sem.query("dentistico", top_k=2)
    assert sem.is_built is True
    assert hits2 and hits2[0][0] == "doc_extra"


def test_auto_consolidation_compaction_pruning_and_restart_cursor(tmp_path: Path) -> None:
    """Auto-consolidate every 100 episodes, compact <= max_rows, prune SemanticMemory & persist cursor."""
    db_path = tmp_path / "cognitive.db"
    mem = HierarchicalMemory(
        db_path=db_path,
        working_size=8,
        retention_days=30.0,
        max_episodic_rows=60,
        consolidation_interval=100,
    )
    try:
        for i in range(99):
            mem.remember("log", f"Evento operativo numero {i} su modulo core", persist=True)
        assert mem._consolidated_up_to_id == 0
        assert mem.episodic.count() == 99

        # 100th persisted episode triggers auto-consolidation + compact(max_rows=60)
        mem.remember("log", "Evento critico audio jitter finale 99", persist=True)
        assert mem._consolidated_up_to_id >= 100
        assert mem.episodic.count() <= 60
        assert mem.semantic.is_built is False  # stays lazy until queried

        # Old deleted episodes (e.g. id=1) must be pruned from SemanticMemory and never cited
        old_hits = mem.semantic.query("numero 0", top_k=10)
        assert all(doc_id != "ep:1" for doc_id, _txt, _sim in old_hits)
        assert mem.episodic.get_meta("consolidated_up_to_id") == str(mem._consolidated_up_to_id)
        cursor_before_restart = mem._consolidated_up_to_id
    finally:
        mem.close()

    # Restart on same SQLite DB: cursor persists cleanly and unconsolidated rows load lazily
    mem2 = HierarchicalMemory(
        db_path=db_path,
        working_size=8,
        retention_days=30.0,
        max_episodic_rows=60,
        consolidation_interval=100,
    )
    try:
        assert mem2._consolidated_up_to_id == cursor_before_restart
        assert mem2.semantic.is_built is False
        mem2.remember("deploy", "Nuovo deploy post riavvio completato", persist=True)
        mem2.compact()
        assert mem2.episodic.count() <= 60
        ctx = mem2.build_prompt_context("audio jitter", max_chars=500)
        assert "jitter" in ctx.casefold()
    finally:
        mem2.close()


def test_prompt_context_builder_strict_budgets_and_citations(tmp_path: Path) -> None:
    """PromptContextBuilder strictly respects max_chars across edge budgets and includes [ep:<id>] citations."""
    mem = HierarchicalMemory(db_path=tmp_path / "budget.db", working_size=6)
    try:
        ep_id = mem.episodic.append(
            "database",
            "Ottimizzazione query SQLite WAL per ridurre latenza disco durante boot",
            tags=("sqlite", "wal"),
        )
        mem.remember(
            "audio",
            "Buffer audio impostato a 256 campioni per bassa latenza",
            persist=True,
            index_semantic=True,
        )
        builder = PromptContextBuilder(mem)

        budgets = (0, 1, 2, 3, 4, 25, 120, 1800)
        for budget in budgets:
            out = builder.build("ottimizzazione query sqlite wal latenza", max_chars=budget)
            assert len(out) <= budget, f"Budget {budget} exceeded: len={len(out)}"
            if budget == 0:
                assert out == ""

        full = builder.build("ottimizzazione query sqlite wal", max_chars=1800)
        assert f"[ep:{ep_id}]" in full
    finally:
        mem.close()


def test_20_query_retrieval_relevance_benchmark(tmp_path: Path) -> None:
    """20-query retrieval relevance benchmark achieves >= 70% top-K relevance."""
    corpus: list[tuple[str, str, str]] = [
        ("audio", "Configurato microfono Shure MV7 su canale ingresso 48kHz", "microfono ingresso 48kHz"),
        ("calendar", "Riunione architettura software fissata per giovedi mattina", "riunione architettura giovedi"),
        ("network", "Tunnel WireGuard VPN attivo su interfaccia aziendale", "wireguard vpn interfaccia"),
        ("storage", "Backup incrementale NAS Synology completato alle 03:00", "backup nas synology"),
        ("database", "Indice SQLite WAL compattato per velocizzare le query", "sqlite wal query"),
        ("finance", "Fattura elettricita Enel pagata con scadenza mensile", "fattura elettricita enel"),
        ("travel", "Volo Milano Roma prenotato per lunedi con posto finestrino", "volo milano roma"),
        ("health", "Visita dentistica di controllo programmata venerdi pomeriggio", "visita dentistica venerdi"),
        ("smart_home", "Lampada soggiorno Philips Hue impostata a luce calda", "lampada soggiorno philips"),
        ("music", "Playlist focus strumentale avviata su Spotify desktop", "playlist spotify strumentale"),
        ("code", "Refactor router neurale con decay esponenziale a sette giorni", "refactor router decay"),
        ("security", "Rotazione chiavi SSH ed25519 completata su server produzione", "chiavi ssh ed25519"),
        ("printer", "Stampa 3D modello supporto cuffie in PLA nero avviata", "stampa 3d pla cuffie"),
        ("weather", "Previsioni pioggia intensa prevista per domani pomeriggio", "previsioni pioggia domani"),
        ("fitness", "Sessione corsa dieci chilometri completata al parco nord", "corsa chilometri parco"),
        ("cooking", "Ricetta risotto ai funghi porcini salvata nei preferiti", "ricetta risotto porcini"),
        ("reading", "Capitolo quattro libro sistemi distribuiti annotato", "libro sistemi distribuiti"),
        ("gpu", "Temperatura GPU NVIDIA RTX monitorata sotto carico ML", "temperatura gpu nvidia"),
        ("browser", "Scheda documentazione FastAPI bloccata nel workspace Chrome", "documentazione fastapi chrome"),
        ("docker", "Container Redis riavviato con limite memoria 512MB", "container redis memoria"),
    ]

    mem = HierarchicalMemory(db_path=tmp_path / "bench20.db", working_size=4, max_episodic_rows=100)
    try:
        base_ts = time.time() - 1000.0
        for idx, (topic, content, _kw) in enumerate(corpus):
            ep_id = mem.episodic.append(topic, content, ts=base_ts + idx)
            mem.semantic.add(f"ep:{ep_id}", f"[{topic}] {content}")

        relevant_hits = 0
        for topic, _content, query in corpus:
            ctx = mem.build_prompt_context(query, max_chars=900)
            # Consider query relevant if top context recalls the matching topic or key query token
            q_tokens = [tok for tok in query.casefold().split() if len(tok) >= 4]
            if f"({topic})" in ctx or "[sem:ep:" in ctx and any(tok in ctx.casefold() for tok in q_tokens):
                relevant_hits += 1

        relevance_ratio = relevant_hits / len(corpus)
        assert relevance_ratio >= 0.70, f"Retrieval relevance too low: {relevant_hits}/{len(corpus)} = {relevance_ratio:.1%}"
    finally:
        mem.close()
