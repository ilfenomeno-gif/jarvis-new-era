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

## Orchestration patterns

All patterns live in `plugins/subagents.py` and are bounded by `max_steps` / `max_model_calls`.

- **Plan-and-Execute**: `start` asks the supervisor model for the whole plan first (roles the goal needs, others skipped) and persists it as a queue. Falls back to researcher > architect > implementer > reviewer.
- **Mandatory implementer**: if the goal asks to write/save/create a file (`scrivi`, `salva`, `crea un file`, `write`, `save`...), the planner cannot skip the `implementer`: it is inserted before the reviewer when missing. A supervisor-planned run is then `failed` unless the requested file(s) exist (the auto-generated `README.md` never counts); the report lists them under "Files created/modified" and "Requested outputs".
- **Reading the user's browser**: `researcher` and `implementer` have `chrome_reader.read_active_page` (the open Chrome tab) and are told to use it, not `web_research.search`, when the goal mentions the browser, the active page or Chrome.
- **Conditional routing**: a failed step is retried once with the error as feedback (`max_retries`); a reviewer `## Verdict` of `reject` sends the work back to the implementer and then to a new review (`max_revisions`, default 1). If it is still rejected the run fails with that reason.
- **Hierarchical supervisors**: the planner may emit `{"team": "code", "task": ...}`. The step is expanded by a sub-supervisor plan restricted to that team's roles (`TEAMS`: `research` = researcher + browser, `code` = architect + implementer + reviewer).
- **Reflexion** (opt-in, `reflexion=true`): researcher/architect/prompt_engineer critique their draft (JSON verdict) and rewrite it once if the critique finds issues.
- **Tree of Thoughts** (`delegate` with `branches=2..4`, read-only roles only): branches run with writing disabled, then a judge picks the best. Costs `branches + 1` model calls.

## Browser automation (Playwright MCP / browser-use)

Role `browser` drives `config/mcp_servers.json` > `playwright` through `mcp_gateway` with tool names `mcp.<server>.<tool>`; both the role's `## Tools` and the server's `allowed_tools` must list a tool. `browser_evaluate`, `browser_run_code` and `browser_file_upload` are deliberately not allowed.

**Required output files**: if a browser task names an output file (e.g. "save a screenshot to workspace/browser_test/hn.png"), the step only succeeds if that file exists and is non-empty, like the implementer's write check. The gateway keeps the image returned by screenshot tools (`take_last_image`, also falls back to a file path under the MCP working dir or temp dir); if the agent did not save it, the supervisor writes it to the requested path through `fs_sandbox` (exactly as asked, relative to the sandbox root: `workspace/browser_test/hn.png` becomes `<root>/browser_test/hn.png`, with no project folder added; the report lists it as `auto-saved by supervisor`) (so sandbox rules and audit apply). Otherwise the step fails and is retried with that error. `fs_sandbox.write_file`/`append_file` accept `"encoding": "base64"` for binary data.

`browser-use` ([mcp-browser-use](https://github.com/Saik0s/mcp-browser-use)) is configured but **disabled**: it runs an HTTP daemon, so start `uv run mcp-server-browser-use server` (port 8383, needs an LLM key such as `GEMINI_API_KEY`), then set `"enabled": true`. The gateway reaches it through the `mcp-remote` stdio proxy. Exposes `run_browser_agent` (confirmation required) and `run_deep_research`.

`chrome-devtools` is enabled and attaches to a Chrome you already started with `--remote-debugging-port=9222`; the `browser` role can also take whole-desktop screenshots with `screen_control.capture` (never click/type). See [screen_control.md](screen_control.md) for the Chrome launch commands and the human-in-the-loop model.
## Safety and observability

- **Untrusted content**: results of `web_research.*`, `mcp.*` and `fs_sandbox.read_file` are screened (instruction-like phrases such as "ignore previous instructions" or forged `{"tool": ...}` are removed) and fenced in `<untrusted_content>`; the system prompt says it is data. `mcp_gateway` screens its results the same way. This is defence in depth, not a guarantee.
- **Human-in-the-loop**: tools listed in a server's `confirm_tools` need `confirmed=true`. The gateway refuses otherwise; the supervisor calls its `approver(role, tool, args)` callback and denies when none is set (unattended runs). Currently: `playwright.browser_fill_form`, `browser-use.run_browser_agent`.
- **Tracing**: every model call, tool call, routing decision and step is appended to `workspace/.traces/<project>.jsonl` (redacted, with latency and `injection_flagged`); read it with `subagents` action `trace`.

## Structured memory

`memory/structured_memory.py` (SQLite + FTS5, `data/structured_memory.db`): items have a kind (`semantic`, `episodic`, `procedural`), a provenance (`user` / `agent` / `external`), an origin and a confidence. Recall ranks BM25 × confidence, so user statements outrank agent inferences; `reinforce`/`contradict` adjust confidence. `forget` wipes the content, keeps only a hash in the audit table, and `verify_forgotten` checks it is gone. The supervisor records each step as an episode, learns the role sequence of completed projects as a procedure, and injects recalled items (with provenance) into agent context. Vector/reranked hybrid retrieval is not implemented here.

## Usage

- `subagents` actions: `roles`, `delegate` (role, task, context_refs, project, branches, reflexion), `plan`, `trace`, `start` (task = goal, max_steps, max_model_calls, reflexion), `resume`, `stop`.
- State: `workspace/.plan/<project>.json`, `workspace/.artifacts/<project>/`, final report `workspace/.reports/<timestamp>.md`, audit `workspace/.audit/fs.log`; project files in `workspace/Projects/<date>_<project>/` (see "Workspace layout").
- Demo: `.venv\Scripts\python.exe scripts/demo_subagents.py` (scripted, offline) or add `--real`.

## `run_swarm` (Gemini Live entry point)

`plugins/run_swarm.py` exposes the `Supervisor` to the Live UI: `run_swarm(goal, project_name, roles?, max_steps?, max_model_calls?)` (default roles `researcher, implementer, reviewer`; unknown roles are refused). Valid roles are ONLY `researcher` (search), `implementer` (write files), `reviewer` (check), `architect` (design), `browser`, `prompt_engineer`: they are listed as an `enum` in the tool schema, in its description, and as an imperative list in `SWARM_POLICY` ("NON inventare altri ruoli come 'writer' o 'critic'"). As a safety net, common invented names are mapped (`ROLE_ALIASES`: writer/coder -> implementer, critic/tester -> reviewer, planner/designer -> architect, ...) instead of failing the call; any other unknown role is still refused with the `available` list. It starts `Supervisor.start()` in a daemon thread and returns at once (`{"ok": true, "started": ..., "message": "Task avviato in background con successo. Ti avviserò al termine."}`), so the Live tool call never times out; a project already running is refused and `subagents stop` can interrupt it. When the thread ends (success, failure or exception) it notifies the user through `player.request_say` (`JarvisLive.plugin_say`, which injects the text into the Live session via `send_client_content`, like the task-orchestrator notifications) with status and report path, and writes a `SYS:` line to the UI log; without an active Live session only the log line appears. The report is always saved under `workspace/.reports/`. The Live system instruction gets a `[SWARM / SUPERVISORE]` section (`SWARM_POLICY` in `main.py`; `core/prompt.txt` is protected and untouched), and `run_swarm`, `subagents`, `fs_sandbox`, `mcp_gateway` are in `core/tool_slim.KEEP_TOOLS` so Gemini can call them. Quick test: `.venv\Scripts\python.exe -c "from plugins import run_swarm; print(run_swarm.run({'goal':'...','project_name':'demo'}))"` (needs a configured provider; keep the process alive until the thread ends), or `pytest tests\test_run_swarm.py`. Extra parameters: `project_type` (`code` | `research`, default detected from the goal) and `action="index"` to rebuild `workspace/INDEX.md` on demand.

**Status monitor** — `run_swarm {"action": "status"}` returns JSON: `active_processes` (live threads in `subagents._RUNS`) and, per process, `project_name`, `elapsed_time` (seconds since the plan's `started` timestamp, written by `Supervisor.start`), `progress_percentage` (done steps / (done + queued) × 100; retries and revisions can grow the total), `steps_done`, `steps_total` and `current_step` (`"<role>: <task>"` of the head of the queue). With no active process it adds `recent`: the last 3 finished plans from `workspace/.plan/` (status, reason, report, time taken; a plan left `running` by a dead process is shown as `interrupted`). Example: `{"ok":true,"active_processes":1,"processes":[{"project_name":"demo","status":"running","elapsed_time":42.3,"progress_percentage":33.3,"steps_done":1,"steps_total":3,"current_step":"implementer: scrivi il file"}]}`. The UI log also gets `SYS: Swarm attivi: N` each time a swarm starts or finishes. `SWARM_POLICY` tells Gemini to use it when asked about task status. `{"action": "status", "include_recent": true}` also returns the last 3 finished plans while other tasks still run.

**Background Task Widget (inline in the chat)** — the chat of `NativeJarvisHud` is no longer a `QTextBrowser` (it cannot host widgets) but `ui_components/chat_stream.py::ChatStreamView`, a `QScrollArea` with a `QVBoxLayout` of `ChatMessageWidget` (one per user / Jarvis / system message: rich text + an area for inline widgets; the view keeps `toPlainText()` / `toHtml()` / `clear()` and always scrolls to the newest message). When `run_swarm` starts a task it calls `player.track_background_task(project)` (`JarvisUI`, thread-safe: it emits the native-HUD command signal, so everything is created on the Qt thread; `handle_command("track_task", project=...)`). The HUD then adds a Jarvis message "Task avviato in background: <project>" and `ui_components/background_tasks.py::BackgroundTaskTracker` (`hud.bg_tasks`) attaches a `TaskRow` **inside that message**: `QProgressBar` + percentage, elapsed time (`mm:ss`) and the current step (`"implementer: scrivi il file"`). There is no fixed panel any more. A `QTimer` (1 s, GUI thread) polls `run_swarm.run({"action": "status", "include_recent": true})` only while a tracked task is unfinished. When a task leaves `active_processes` the row stays in its message and freezes as **Completato** (green bar) / **Fallito** / **Interrotto** (amber) with an "Apri il report" link (opens only the `.md` report recorded in the plan) and a `×` to dismiss; the timer stops once every row is finished. Clearing the chat drops its rows. Tests: `pytest tests\test_background_tasks.py tests\test_run_swarm.py`.

**Smooth hand-off at the end of a task** — the worker waits `NOTIFY_DELAY_S` (1.5 s) before `player.request_say`; during that wait the task already counts as finished in `status` (so the widget turns to Completato/Fallito within one 1 s poll, before the voice). The widget applies the final update with repaints batched, and opens the report link 200 ms after the click. `JarvisLive.plugin_say` returns immediately and always injects through the original path (`asyncio.run_coroutine_threadsafe` → `_send_live("send_client_content", turn_complete=True)` on the Live loop), so the audio/WASAPI session is untouched. Plugin loading is serialised (`_LOAD_LOCK`) so parallel first calls (e.g. Gemini reacting to the notice while the swarm uses other plugins) never see a half-imported plugin ("Missing callable run(...)").

**Swarm mode (parallel tasks)** — `run_swarm {"action": "parallel", "goal": "...", "project_name": "...", "tasks": [{"role": "researcher", "task": "BTC"}, {"role": "researcher", "task": "ETH"}, {"role": "researcher", "task": "SOL"}]}` calls `Supervisor.start_parallel(goal, project, tasks)` in the same background thread/notification/UI flow as `start`. Up to 8 tasks (`role` defaults to `researcher`; bare strings are accepted; invented roles go through `ROLE_ALIASES`; `browser` is refused because it drives one shared browser/desktop). The sequential `start`/`resume` path is unchanged.
- **Threads**: a `ThreadPoolExecutor` (max 4 workers) runs one `delegate()` per task. Every task builds its own provider (`_provider()` creates a new client per call), its own `run` dict and its own temp file `workspace/.tmp/<project>/<index>.md` (1-based), so threads share no mutable output. The shared plan is updated under `Supervisor._plan_lock` (step ids stay unique; the counters use `_count_lock`). A failed task is retried once with the failure as feedback (`max_retries`), like a sequential step.
- **Rate limiting**: a global `threading.Semaphore(MAX_LLM_CONCURRENCY = 2)` (`subagents._LLM_SLOTS`) wraps every model call (`Supervisor._chat`). With 3 tasks, the third waits for a free slot instead of overloading Ollama or hitting HTTP 429; the wait is interruptible (`stop`). Tool calls (web, files) are not gated. Sequential runs pay nothing: a single thread never contends for the semaphore.
- **Synthesizer**: when all threads end, one extra step (role `architect`, else `implementer`; model chosen by that role's config) reads the temp files and its answer is merged with the detailed results into `<project folder>/final_report.md` (i.e. `workspace/Projects/<date>_<project>/final_report.md`; written by the supervisor through `fs_sandbox`, with the `.tmp` files removed afterwards). The file is always written from the temp files, so it exists even if the synthesis model fails (the "Synthesis" section then says so). If some tasks fail the final report still merges the rest and the run ends `failed` ("1/3 parallel task(s) failed"); if all fail the report is still written, with only the `## Task falliti` section (no model call, no synthesis). `.tmp` is a protected state dir (agents cannot write it through `fs_sandbox`).
- **Status / UI**: the plan carries `parallel.tasks[]` (`queued | running | done | failed | interrupted`); `run_swarm status` adds `parallel: {total, finished, running, tasks[], final_report}` and a `current_step` like `"1/3 completati - in corso: researcher: ETH"`; the combined `progress_percentage` counts the synthesis step too. In the chat, the task's `TaskRow` shows the combined bar plus one thin bar per thread (`·` queued, `▶` running at 50%, `✓` done, `✗` failed); when finished it links to the final report ("Apri il report finale").
- Tests: `pytest tests\test_subagents.py tests\test_run_swarm.py tests\test_background_tasks.py -k "parallel or semaphore or slot"`.
- **One caller at a time per MCP server**: `mcp_gateway` keeps a lock per server (`_server_locks`); `call` and `tools` (which can start the server) hold it while talking to the session, so three parallel tasks using `chrome-devtools` take turns instead of crashing the single browser session. Different servers do not block each other. A caller waits up to `QUEUE_TIMEOUT_S` (30 s; override per server with `"queue_timeout_seconds"` in `config/mcp_servers.json`) and then gets "MCP call failed: server '...' is busy with another task"; the lock is always released (`try/finally`), also after a crash. Keep `timeout_seconds` of slow servers in mind: a long call makes the next ones queue.
- **Failed tools never reach the report**: a researcher whose tool fails answers only `ERRORE: <message>` (`prompts/agents/researcher.md`). The supervisor treats that line (or a failed step) as a failed task: the Synthesizer model never sees its text, and `final_report.md` carries just `Task N fallito: <motivo>` under "Task falliti" (the architect prompt has the same rule). Synthesized lines citing placeholder domains (`example.com`) and model apologies (English/Italian) are dropped from the whole report, whatever the number of failed tasks. For a robust local setup, point `chrome-devtools` and `playwright` in the git-ignored `config/mcp_servers.json` at an absolute `node.exe` plus the package entry script (installed once with `npm install -g chrome-devtools-mcp @playwright/mcp`; entries: `node_modules\chrome-devtools-mcp\out\Default\gen\src\bin\chrome-devtools-mcp.js` and `node_modules\@playwright\mcp\cli.js`), so no `npx.cmd` is spawned at all. MCP servers launched through `npx` also work from any thread: `npx`/`npx.cmd` are in the internal-executable whitelist of `core/guardrails.py` (the gateway resolves `npx` to `npx.CMD` via PATH, and the "trusted internal" flag is set by the client in the calling thread).
- **Browser ban from the prompt**: if the goal or the task says "NON usare Chrome", "senza chrome", "no chrome" (also "do not use Chrome", "without Chrome") the agents lose `chrome_reader.*` and `mcp.chrome-devtools.*`; "senza browser" / "no browser" also drops `mcp.playwright.*` and `mcp.browser-use.*`. This is enforced in code by `restrict_role()` inside `Supervisor.delegate()` (so both `start` and `start_parallel`, per agent): the tools disappear from the catalog the model sees and `_exec_tool` denies them ("not declared for role"). The role prompt gets a note to use `web_research.search` and, if that fails too, to write `ERRORE: ...` and stop (same rule in `prompts/agents/researcher.md`).
- **Voice notices are serialized**: `JarvisLive.plugin_say` still hops onto the Live loop with `run_coroutine_threadsafe` and still calls `_send_live("send_client_content", ...)` directly, but now under an `asyncio.Lock` (FIFO) followed by a `PLUGIN_SAY_GAP_S` (0.5 s) pause. Several swarms finishing together therefore speak one after the other and never touch the WASAPI session concurrently.

## Workspace layout

`workspace/` is organised so a human can navigate it (helper: `plugins/_workspace_layout.py`; used by `subagents`, `run_swarm` and `fs_sandbox`):

```
workspace/
  INDEX.md                          # all projects: date, status, report link, folder
  Projects/
    2026-12-09_Ricerca_IA/          # <YYYY-MM-DD>_<project>
      README.md                     # name, date, type, goal, roles, folder explanation
      sources/  drafts/  final/     # research projects
    2026-12-09_Mio_Sito/
      README.md
      src/  docs/  assets/          # code projects
    Misc/                           # files written straight into workspace/
  .plan/  .reports/  .artifacts/  .traces/  .audit/   # supervisor state (unchanged)
```

- **New projects**: `Supervisor.start()` (and `delegate` on a brand-new project) creates `Projects/<date>_<project>/` through the sandbox, with a README and sub-folders by type. The type is `project_type` if given, else detected from the goal: "crea un sito", "scrivi codice", "codice", "app", "script"… → `code`; "ricerca", "report"… → `research` (code wins on a tie); otherwise `general` (README only). All agent file paths are relative to that folder; the folder is stored as `folder` in the plan.
- **Legacy projects** (already started in `workspace/<project>/`) keep their folder on `delegate`/`resume`; starting them again with `start` moves them to the new layout. Exact output paths requested for the `browser` role (e.g. `workspace/browser_test/hn.png`) are still honoured as written.
- **Root rule**: `fs_sandbox` `write_file`/`append_file` aimed directly at the `workspace/` root (no sub-folder) are redirected to `workspace/Projects/Misc/<name>`; the result and audit log carry `redirected_from`. Blocked names and escapes are still refused first.
- **INDEX.md**: rewritten (atomically) each time a report is written, i.e. after every finished task (completed, failed or stopped); it also lists folders under `Projects/` that have no plan. Rebuild manually with `run_swarm` `{"action": "index"}`.
- **Test**: `pytest tests\test_workspace_layout.py tests\test_fs_sandbox.py tests\test_subagents.py tests\test_run_swarm.py`.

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

