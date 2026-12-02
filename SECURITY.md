# Checklist di sicurezza — JARVIS VII

## Segreti
- [x] Nessun segreto in chiaro nel repo (scansione pattern api_key/sk-/ghp-/AIza/JWT/AWS/Bearer/github_pat: 0 occorrenze).
- [x] Chiavi solo in **DPAPI SecretStore** (`config/secrets.json`), per-utente Windows.
- [x] `config/api_keys.json`, `config/n8n.json`, `config/certs/`, `*.pem`, `*.key` in `.gitignore`.
- [x] Redaction di token/secret in `audit_log` e `guardrails.redact_sensitive` (estesa: JWT, AWS, Bearer, GitHub PAT).

## Esecuzione comandi
- [x] `guardrails.validate_command`: whitelist eseguibili, shell disabilitata, metacaratteri bloccati, comandi pericolosi rifiutati.
- [x] File policy `regole e vincoli/regole e vincoli.md` **obbligatorio all'avvio**.

## Automazione desktop
- [x] `computer_use`: allowlist processi (default notepad/chrome/msedge/firefox/code) + **emergency stop Ctrl+Alt+Esc**.
- [x] `agent_loop`: passi limitati (default 10, max 50, timeout 30 s/passo).
- [x] `confirm.py`: gate di conferma emesso **dalla UI**, non falsificabile dal modello (timeout 90 s) per azioni `destructive`.
- [x] `undo.py` per operazioni reversibili.

## Plugin
- [x] Discovery con validazione e collision detection; errori non abbattono la scansione.
- [x] **Sandbox opt-in + Job Object OS** (`PLUGIN["sandboxed"]=True`, default su `gemini_chat` impostato a `False` solo per Qt in-process esplicito): `run()` in sottoprocesso con `install_subprocess_guards()`, Windows Job Object (`ActiveProcessLimit=4`, `JobMemoryLimit=512MB`, `KILL_ON_JOB_CLOSE`), IPC JSON, timeout e cap output.
- [ ] **Confinamento avanzato**: il sottoprocesso gira ancora con i privilegi dell'utente corrente (AppContainer / token low-rights platform-specific **DA VALIDARE LIVE**).

## Rete
- [x] `ws_server`: solo loopback 127.0.0.1:8765, auth HMAC.
- [x] `dashboard`: HTTPS + cifratura AES-256-GCM, header di sicurezza HTTP (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `CSP`), upload anti-TOCTOU con `os.open(..., O_CREAT | O_EXCL, 0o600)`.
- [x] `core/tool_server.py`: esposte solo azioni `read` di default (`JARVIS_TOOL_SERVER_ALLOW_WRITE=1` opt-in, denylist esplicita).
- [x] `server/app.py`: porta dedicata `8768` e middleware token bearer opzionale (`JARVIS_SERVER_TOKEN` / `api_token`).
- [x] `core/guardrails.py`: whitelist sottocomandi `gh`, `append_rule(..., confirmed=True)`, `resolve_safe_path()` blocca file sensibili (`.ssh`, `.aws`, `.gnupg`, `memory/long_term.json`, `*.key/*.pem/*.pfx/*.p12`), `redact_sensitive` attivo anche su `audit_log` e SQLite `MemoryStore`/KG.
- [x] **Prompt injection**: `outcome.untrusted` applicato in `n8n_bridge` e nei tool esterni via `runtime/tool_dispatcher.py`, con regole `SECURITY BOUNDARY` in `core/prompt.txt`.
- [x] `file_processor(action="run")` e `dev_agent`: gate di conferma umana e `trusted_internal_subprocess()`.

## Note
- Tutte le suite di sicurezza non-live e i gate statici Ruff (`F821,B023,B008,B904,SIM115,RUF006,S108,S602`) risultano verdi dopo le Wave A–E.
- I test end-to-end contro istanza n8n reale, microfono/GPU reale e QtWebEngine desktop restano **DA VALIDARE LIVE**.
