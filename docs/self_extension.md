# Auto-Extension (`self_extension`)

Jarvis can write a missing tool as a Python plugin, validate it and load it without restarting.

## Flow
1. Gemini calls `self_extension` with `action="create_plugin"`, `plugin_name`, `description`, `code` (the complete plugin file).
2. `core/plugin_guard.py` parses the code with `ast` (never runs it). It is rejected if it imports anything outside a small stdlib allowlist (`os`, `subprocess`, `sys`, `shutil`, `socket`, `pathlib`, `io`, `requests`... are blocked), uses `eval`, `exec`, `compile`, `__import__`, `open`, `getattr`/`setattr`, dunder attributes or `file:` URLs, lacks a literal `PLUGIN = {...}` (name equal to `plugin_name`, `parameters.type == "OBJECT"`, never `"sandboxed": False`) or a plain `def run(parameters)`. Errors are returned so the model can fix and retry.
3. The file is saved as `plugins/auto_generated/<plugin_name>.py` (git-ignored; built-in plugin and core tool names cannot be replaced) and the live registry is reloaded (`reload_all_auto_generated()`). Files are re-validated at every load, including at startup (`load_auto_generated()`), so an edited file cannot bypass the gate.
4. Auto-generated plugins always run in the subprocess sandbox (`core/plugin_sandbox.py`: scrubbed environment, 30 s timeout, output cap), never inside the Jarvis process.
5. Jarvis tells the user by voice ("Signore, ho creato un nuovo plugin…") and appends a JSON line to `workspace/.audit/plugins.log` (`created`, `loaded`, `rejected`, `called`, `removed`, with SHA-256 of the code).

## Using the new tool
The Live API reads tool schemas once per connection, so the new plugin becomes a native tool at the next session reconnect (`tool_slim` keeps every auto-generated tool). Meanwhile it works at once through `self_extension` `action="call_plugin"` (`plugin_name`, `arguments_json`), which only accepts auto-generated plugins. Other actions: `list_plugins`, `reload`, `remove_plugin`.

The sub-agent role `plugin_writer` (`prompts/agents/plugin_writer.md`, tool `self_extension.create_plugin`) can be used through `run_swarm`/`subagents` for larger plugins.

## Example: weather from wttr.in
```python
"""Current weather from wttr.in (standard library only)."""
import json
import urllib.parse
import urllib.request

PLUGIN = {
    "name": "wttr_weather",
    "description": "Current weather for a city, read from wttr.in.",
    "parameters": {"type": "OBJECT", "properties": {"city": {"type": "STRING", "description": "City name"}}, "required": ["city"]},
}


def run(parameters):
    city = str(parameters.get("city") or "").strip()
    if not city:
        return "Specify a city."
    url = "https://wttr.in/" + urllib.parse.quote(city) + "?format=j1"
    try:
        with urllib.request.urlopen(url, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        now = data["current_condition"][0]
        return f"{city}: {now['temp_C']} C, {now['weatherDesc'][0]['value']}, humidity {now['humidity']}%"
    except Exception as exc:
        return "Weather unavailable: " + type(exc).__name__
```
Tests: `.venv\Scripts\python.exe -m pytest tests\test_self_extension.py`.
