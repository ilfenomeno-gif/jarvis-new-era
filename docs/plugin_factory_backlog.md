# Plugin Factory — backlog dopo la red-team (solo severità Media/Bassa o troppo complessi)

Fonte: `docs/plugin_factory_adversarial_analysis.md`. I fix Critici/Alti sono già implementati
(guard AST, runtime guard, chiavi core, pin pip, backup manifest).

| Pri | Voce | Perché non ora | Approccio |
| --- | --- | --- | --- |
| P1 | **Auto-deprecazione dopo N crash consecutivi** (`_call_plugin`) | Serve stato persistente per plugin nel manifest | Contatore `failures` in manifest, reset al successo; a 3 → `deprecate` + audit log |
| P1 | **Azione `retest`** per bozze con smoke fallito | Nuova superficie API + UX vocale | Rilancia smoke sull'ultima `draft_<ts>.py`; se passa, promuove ad `active` |
| P1 | **Controllo dei dipendenti in `deprecate`/`remove`** | Richiede indice di import fra plugin generati | Scansione AST di `plugins.auto_generated.*`; rifiuto con elenco dei dipendenti |
| P1 | **Allowlist di rete per plugin** (esfiltrazione DNS/HTTP verso host pubblici) | Richiede modello di consenso utente | `PLUGIN["allowed_hosts"]` approvato dall'utente, applicato dall'audit hook dopo la risoluzione |
| P2 | **Limite memoria su POSIX** (`RLIMIT_AS`) | Su Windows è già coperto dal Job Object | `resource.setrlimit` nel worker prima di caricare il plugin |
| P2 | **Hash-pinning delle dipendenze transitive** (`--require-hashes`) | Serve file requirements con hash per ogni piattaforma | File `plugin_requirements.txt` generato con `pip-compile --generate-hashes` |
| P2 | **Autoriparazione del venv** (`python -c pass` fallisce → ricrea) | Raro; oggi l'errore è esplicito | Controllo in `ensure_dependencies` prima di installare |
| P2 | **Consenso per le chiavi già esistenti** | Oggi sono bloccate le chiavi core; chiavi di terzi sono concesse a chi le dichiara | Chiedere conferma vocale/UI la prima volta che un plugin usa una chiave già salvata |
| P2 | **Test end-to-end della composizione** | Il sandbox fissa la root del progetto | Parametro `project_root` configurabile in `run_sandboxed` e test in cartella temporanea |
| P3 | **Rotazione di `workspace/.audit/plugins.log`** | 120 KB per 105 plugin, crescita lenta | `RotatingFileHandler` o troncamento a 1 MB |
| P3 | **Rivalidazione AST all'esecuzione** (TOCTOU) | Richiede già scrittura nella cartella plugin | Hash del file registrato nel manifest e verificato dal loader |
| P3 | **Avviso se un plugin omonimo cambia scopo** | Solo UX | Confronto fra descrizioni vecchia/nuova prima dell'upgrade |
| P3 | **Reload incrementale** oltre ~500 plugin | 105 plugin → 0,08 s | Reload per mtime |
