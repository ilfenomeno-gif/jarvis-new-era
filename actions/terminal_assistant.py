"""Fast terminal helper, file/executable lookup, and Python script creator/runner."""

from __future__ import annotations

import json
import os
import platform
import sys
import time
from pathlib import Path
from typing import Any

from core import terminal_helper

_ACTIONS = {
    "find_files",
    "find_executable",
    "quick_command",
    "create_python",
    "run_python",
    "system_info",
}


def terminal_assistant(parameters: dict[str, Any] | None = None, **_context: Any) -> str:
    values = parameters or {}
    action = str(values.get("action", "")).strip().casefold()
    if action not in _ACTIONS:
        return json.dumps(
            {"ok": False, "error": f"Unsupported action {action!r}; use {', '.join(sorted(_ACTIONS))}."},
            ensure_ascii=False,
        )

    try:
        if action == "find_files":
            exts = values.get("extensions")
            if isinstance(exts, str):
                exts = [item.strip() for item in exts.split(",") if item.strip()]
            res = terminal_helper.find_files(
                pattern=str(values.get("pattern") or "*"),
                root=values.get("root") or values.get("cwd"),
                max_results=int(values.get("max_results", 50)),
                extensions=exts,
            )
            return json.dumps(res, ensure_ascii=False)

        if action == "find_executable":
            name = str(values.get("name") or values.get("executable") or "").strip()
            return json.dumps(terminal_helper.find_executable(name), ensure_ascii=False)

        if action == "quick_command":
            command = str(values.get("command") or "").strip()
            destructive, reason = terminal_helper.is_destructive_command(command)
            if destructive and values.get("confirmed") is not True:
                return json.dumps(
                    {
                        "ok": False,
                        "error": "explicit_confirmation_required",
                        "reason": reason,
                        "command": command,
                    },
                    ensure_ascii=False,
                )
            res = terminal_helper.run_terminal_command(
                command,
                cwd=values.get("cwd"),
                timeout=int(values.get("timeout", 60)),
                shell=str(values.get("shell") or "powershell"),
            )
            return json.dumps(res, ensure_ascii=False)

        if action == "create_python":
            res = terminal_helper.create_python_program(
                filename=str(values.get("filename") or f"script_{time.strftime('%Y%m%d_%H%M%S')}"),
                code=str(values.get("code") or ""),
                directory=values.get("directory") or values.get("cwd"),
                run_after=bool(values.get("run_after", False)),
                args=values.get("args"),
                timeout=int(values.get("timeout", 60)),
            )
            return json.dumps(res, ensure_ascii=False)

        if action == "run_python":
            res = terminal_helper.run_python_file(
                script_path=str(values.get("path") or values.get("filename") or ""),
                args=values.get("args"),
                cwd=values.get("cwd"),
                timeout=int(values.get("timeout", 60)),
            )
            return json.dumps(res, ensure_ascii=False)

        # system_info
        return json.dumps(
            {
                "ok": True,
                "os": platform.platform(),
                "python": sys.version.split()[0],
                "python_executable": sys.executable,
                "cwd": os.getcwd(),
                "default_workspace": str(terminal_helper.default_workspace_dir()),
                "home": str(Path.home()),
            },
            ensure_ascii=False,
        )
    except (OSError, PermissionError, RuntimeError, TypeError, ValueError, FileNotFoundError) as exc:
        return json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)


TOOL = {
    "name": "terminal_assistant",
    "description": (
        "Terminal productivity assistant across the PC: find_files by pattern/extension, "
        "find_executable (where/PATH/Program Files), run quick_command in PowerShell/CMD "
        "(destructive commands require confirmed=true), create_python script with syntax check "
        "(every script is saved in the project folder C:\\Users\\PC\\Desktop\\jarvis.py, also when the user says Desktop; directory may otherwise be Documenti/Downloads or a path), "
        "run_python, and system_info. To create a script you MUST write the full source in 'code' yourself "
        "(pick the filename if the user gave none, set run_after=true to run and verify it); never ask the user for code."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": sorted(_ACTIONS)},
            "pattern": {"type": "STRING", "description": "Filename glob or substring for find_files."},
            "root": {"type": "STRING", "description": "Root folder to search."},
            "extensions": {"type": "ARRAY", "items": {"type": "STRING"}},
            "max_results": {"type": "INTEGER", "default": 50},
            "name": {"type": "STRING", "description": "Executable name for find_executable."},
            "command": {"type": "STRING", "description": "Shell command for quick_command."},
            "cwd": {"type": "STRING", "description": "Working directory."},
            "shell": {"type": "STRING", "enum": ["powershell", "cmd"], "default": "powershell"},
            "timeout": {"type": "INTEGER", "default": 60},
            "filename": {"type": "STRING", "description": "Python script filename (e.g. prime_calc.py)."},
            "code": {"type": "STRING", "description": "Python source code."},
            "directory": {"type": "STRING", "description": "Target folder for created script."},
            "run_after": {"type": "BOOLEAN", "default": False},
            "args": {"type": "ARRAY", "items": {"type": "STRING"}},
            "path": {"type": "STRING", "description": "Existing .py file path for run_python."},
            "confirmed": {"type": "BOOLEAN", "description": "Required true for destructive quick_command."},
        },
        "required": ["action"],
    },
    "risk_class": "write",
    "handler": terminal_assistant,
}
