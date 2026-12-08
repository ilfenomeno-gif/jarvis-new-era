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
