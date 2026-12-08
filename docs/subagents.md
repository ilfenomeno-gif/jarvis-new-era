# Sub-agents, web research and DeepSeek

## Enable providers (environment only, never in JSON)

```powershell
setx TAVILY_API_KEY "tvly-..."      # web_research.search; without it the plugin answers "not configured"
setx DEEPSEEK_API_KEY "sk-..."      # sub-agent model; without it the provider is disabled, startup is unaffected
```

Open a new terminal afterwards: Windows only injects user variables into new processes.

## Optional local config (git-ignored)

`config/subagents.json`:

```json
{
  "default_provider": "deepseek",
  "providers": {"deepseek": {"model": "deepseek-flash"}},
  "roles": {
    "reviewer": {"provider": "deepseek", "model": "deepseek-v4-pro"},
    "supervisor": {"provider": "deepseek"}
  }
}
```

Any OpenAI-compatible provider can be added under `providers` with `base_url`, `model`, `api_key_env`.

Built-in presets: `deepseek` (default, `DEEPSEEK_API_KEY`) and `gemini` (`GEMINI_API_KEY`, model `gemini-4-hydrogen`, endpoint `https://generativelanguage.googleapis.com/v1beta/openai/`, [docs](https://ai.google.dev/gemini-api/docs/openai)). The code default stays DeepSeek; to use Gemini set `"default_provider": "gemini"` or map single roles, e.g. `"roles": {"reviewer": {"provider": "gemini"}}`. A provider whose key is missing is disabled, never an error at startup.

`config/fs_sandbox.json` can only **add** blocked patterns or change limits/roots; the default root is `workspace/`.

## Provider Ollama (locale)

Preset `ollama`: endpoint `http://localhost:11434/v1` ([docs](https://docs.ollama.com/api/openai-compatibility)), default model `qwen3`. No account or key is needed: the client requires a key, so `OLLAMA_API_KEY` defaults to `ollama` and Ollama ignores it. Set the variable only if you put a proxy with auth in front.

```powershell
ollama pull qwen3        # or: ollama pull gpt-oss:20b
ollama serve             # if the service is not already running
```

Select it in the local `config/subagents.json`:

```json
{"default_provider": "ollama", "model": "gpt-oss:20b", "timeout": 600}
```

Local models are slow on long prompts: raise `timeout` (default 120s per request). If the server is down you get `provider 'ollama' unreachable: ConnectionRefusedError`. Tool use works through JSON in the reply text (and native `tool_calls`, converted automatically), but small models follow the JSON format less reliably than hosted ones.

## Provider OpenRouter

Preset `openrouter`: endpoint `https://openrouter.ai/api/v1`, key from `OPENROUTER_API_KEY` (environment only), default model `minimax/minimax-m2.5:free`. Select it in the local `config/subagents.json`:

```json
{"default_provider": "openrouter", "model": "google/gemma-4-31b-it:free", "timeout": 180}
```

`model` can be set globally (applies to the default provider) or per role (`"roles": {"reviewer": {"provider": "openrouter", "model": "..."}}`). The supervisor reads JSON tool calls from the reply text; native `tool_calls` are converted automatically.

Free-model limits (per OpenRouter docs, may change): about 20 requests/minute and 50/day (1000/day after buying credits). A long sub-agent run can exhaust the daily quota. HTTP 429 is retried with backoff (up to 5 attempts, ~15s total), which does not help once the daily quota is gone: the run then fails with `provider 'openrouter' returned HTTP 429`. Verify model names against the OpenRouter catalogue; free variants come and go.

## Verificato con API reali

- **Data:** 08/12/2026
- **Provider:** Ollama (locale, `http://localhost:11434/v1`), modello `qwen3`. Tavily non è stato verificato in questa sezione: le fonti del report provengono dalla ricerca web del ruolo researcher.
- **Task:** goal predefinito del demo (CLI todo in Python con ricerca web), ruoli researcher e implementer.
- **Esito:** completato; creato `workspace/demo/x/todo.py` (281 byte), report in `workspace/.reports/`. Nessuna chiave API trovata in report, artifact, plan o audit.
- **Limiti osservati:**
  - il modello locale ha generato codice molto breve (un `argparse` che stampa l'argomento, senza persistenza);
  - il sandbox blocca la sovrascrittura di file esistenti: il run ripetuto non ha riscritto `todo.py` e il report diceva "none". Ora il report ha la sezione "Files skipped (already exist)";
  - una fonte nel report aveva un URL riscritto male dal modello (`argpareg`); il ruolo researcher ora deve copiare gli URL esattamente come restituiti dalla ricerca.

## Usage

- `subagents` actions: `roles`, `delegate` (role, task, context_refs, project), `plan`, `start` (task = goal, max_steps, max_model_calls), `resume`, `stop`.
- State: `workspace/.plan/<project>.json`, `workspace/.artifacts/<project>/`, final report `workspace/.reports/<timestamp>.md`, audit `workspace/.audit/fs.log`.
- Demo: `.venv\Scripts\python.exe scripts/demo_subagents.py` (scripted, offline) or add `--real`.

## MCP gateway runs in-process

`plugins/mcp_gateway.py` declares `"sandboxed": False` (same manifest form as `gemini_chat`, `web_research`, `subagents`). Without it, `core/plugin_loader.py` runs the plugin through `core/plugin_sandbox.run_sandboxed`: a fresh subprocess per call with a scrubbed environment, so MCP sessions were lost on every call and `GHIDRA_INSTALL_DIR`, `JAVA_HOME` and API keys were invisible.

- In-process, the gateway and the MCP server processes it spawns inherit the full Jarvis environment (user variables set before Jarvis started).
- The effective security boundary is the per-server `enabled` flag and `allowed_tools` allowlist in `config/mcp_servers.json`; keep it narrow.
- Verified by `tests/test_mcp_gateway_loader_live.py` (opt-in: `JARVIS_LIVE_TESTS=1`, `GHIDRA_INSTALL_DIR`, `rea` enabled), which drives open_binary, binary_overview, status and close_binary through `discover_plugins`.

## Adding or changing a role

Create `prompts/agents/<name>.md` with sections `## Task`, `## Constraints`, `## Output format`, `## Directives` and `## Tools`.
`## Tools` is a bullet list of allowed tools (`web_research.search`, `web_research.fetch`, `fs_sandbox.mkdir|write_file|append_file|read_file|list_dir|move|copy`); anything not listed is denied. File access always goes through `fs_sandbox`.

## Eseguibile Windows (PyInstaller)

Build: `powershell -ExecutionPolicy Bypass -File build_exe.ps1` (usa `jarvis.spec`, modalita onedir) -> `dist\Jarvis\Jarvis.exe`.

- Plugin, prompt e config di esempio sono inclusi nel bundle; `workspace/`, `config/subagents.json` e i log vengono creati accanto all'exe.
- `config/api_keys.json` non e incluso: le chiavi vanno impostate come variabili d'ambiente.
- Con Ollama, il servizio deve essere in esecuzione (`ollama serve`) con il modello scaricato.
- I plugin sandboxed richiedono Python nel PATH o `JARVIS_SANDBOX_PYTHON`.
- Verifica: `dist\Jarvis\Jarvis.exe --check-plugins`.

