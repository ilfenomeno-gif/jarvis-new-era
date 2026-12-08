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

`config/fs_sandbox.json` can only **add** blocked patterns or change limits/roots; the default root is `workspace/`.

## Usage

- `subagents` actions: `roles`, `delegate` (role, task, context_refs, project), `plan`, `start` (task = goal, max_steps, max_model_calls), `resume`, `stop`.
- State: `workspace/.plan/<project>.json`, `workspace/.artifacts/<project>/`, final report `workspace/.reports/<timestamp>.md`, audit `workspace/.audit/fs.log`.
- Demo: `.venv\Scripts\python.exe scripts/demo_subagents.py` (scripted, offline) or add `--real`.

## Adding or changing a role

Create `prompts/agents/<name>.md` with sections `## Task`, `## Constraints`, `## Output format`, `## Directives` and `## Tools`.
`## Tools` is a bullet list of allowed tools (`web_research.search`, `web_research.fetch`, `fs_sandbox.mkdir|write_file|append_file|read_file|list_dir|move|copy`); anything not listed is denied. File access always goes through `fs_sandbox`.
