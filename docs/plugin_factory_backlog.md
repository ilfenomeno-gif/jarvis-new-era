# Plugin Factory — backlog dopo la red-team (solo severità Media/Bassa o troppo complessi)

Fonte: `docs/plugin_factory_adversarial_analysis.md`. I fix Critici/Alti sono già implementati
(guard AST, runtime guard, chiavi core, pin pip, backup manifest). Le 4 voci P1 sono state chiuse
(`tests/test_plugin_p1.py`): auto-deprecazione dopo 3 crash consecutivi, azione `retest`, controllo dei
dipendenti in `deprecate`/`remove_plugin` (`force=true` per forzare), allowlist di rete `PLUGIN["allowed_hosts"]`
(obbligatoria per i nuovi plugin che usano `urllib.request`, applicata dal runtime guard; i plugin legacy
senza dichiarazione restano in modalità "qualsiasi host pubblico").

| Pri | Voce | Perché non ora | Approccio |
| --- | --- | --- | --- |
| P2 | **Consenso utente per `allowed_hosts`** | L'elenco è dichiarato dal plugin (scritto dall'LLM): è contenimento, non consenso | Mostrare gli host in UI/voce e chiedere conferma prima dell'attivazione |
| P2 | **Limite memoria su POSIX** (`RLIMIT_AS`) | Su Windows è già coperto dal Job Object | `resource.setrlimit` nel worker prima di caricare il plugin |
| P2 | **Hash-pinning delle dipendenze transitive** (`--require-hashes`) | Serve file requirements con hash per ogni piattaforma | File `plugin_requirements.txt` generato con `pip-compile --generate-hashes` |
| P2 | **Autoriparazione del venv** (`python -c pass` fallisce → ricrea) | Raro; oggi l'errore è esplicito | Controllo in `ensure_dependencies` prima di installare |
| P2 | **Consenso per le chiavi già esistenti** | Oggi sono bloccate le chiavi core; chiavi di terzi sono concesse a chi le dichiara | Chiedere conferma vocale/UI la prima volta che un plugin usa una chiave già salvata |
| P2 | **Test end-to-end della composizione** | Il sandbox fissa la root del progetto | Parametro `project_root` configurabile in `run_sandboxed` e test in cartella temporanea |
| P3 | **Rotazione di `workspace/.audit/plugins.log`** | 120 KB per 105 plugin, crescita lenta | `RotatingFileHandler` o troncamento a 1 MB |
| P3 | **Rivalidazione AST all'esecuzione** (TOCTOU) | Richiede già scrittura nella cartella plugin | Hash del file registrato nel manifest e verificato dal loader |
| P3 | **Avviso se un plugin omonimo cambia scopo** | Solo UX | Confronto fra descrizioni vecchia/nuova prima dell'upgrade |
| P3 | **Reload incrementale** oltre ~500 plugin | 105 plugin → 0,08 s | Reload per mtime |
