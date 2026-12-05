from __future__ import annotations

import json

from actions.terminal_assistant import terminal_assistant
from core import terminal_helper


def test_is_destructive_command_flags_dangerous_patterns_only():
    assert terminal_helper.is_destructive_command("Get-ChildItem -Name")[0] is False
    assert terminal_helper.is_destructive_command("python --version")[0] is False

    for dangerous in (
        "rm -rf C:/temp/test",
        "del /s /q foo.txt",
        "Remove-Item -Recurse -Force ./build",
        "format C:",
        "shutdown /s /t 0",
        "reg delete HKCU\\Software\\Test",
    ):
        flagged, reason = terminal_helper.is_destructive_command(dangerous)
        assert flagged is True, dangerous
        assert reason


def test_find_files_and_find_executable(tmp_path):
    (tmp_path / "app.py").write_text("print('hi')\n", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("hello", encoding="utf-8")
    ignored = tmp_path / ".git"
    ignored.mkdir()
    (ignored / "secret.py").write_text("x = 1", encoding="utf-8")

    res = json.loads(
        terminal_assistant(
            {
                "action": "find_files",
                "pattern": "*.py",
                "root": str(tmp_path),
            }
        )
    )
    assert res["ok"] is True
    assert res["count"] == 1
    assert res["files"][0]["name"] == "app.py"

    exe = json.loads(terminal_assistant({"action": "find_executable", "name": "python"}))
    assert exe["ok"] is True
    assert exe["paths"]


def test_create_and_run_python_program_and_syntax_guard(tmp_path):
    bad = json.loads(
        terminal_assistant(
            {
                "action": "create_python",
                "filename": "broken.py",
                "directory": str(tmp_path),
                "code": "def f(:\n    pass\n",
            }
        )
    )
    assert bad["ok"] is False
    assert "syntax error" in bad["error"].lower()

    good = json.loads(
        terminal_assistant(
            {
                "action": "create_python",
                "filename": "primes",
                "directory": str(tmp_path),
                "code": "import sys\nprint('OK', sys.argv[1])\n",
                "run_after": True,
                "args": ["jarvis"],
            }
        )
    )
    assert good["ok"] is True
    assert good["path"].endswith("primes.py")
    assert good["execution"]["returncode"] == 0
    assert "OK jarvis" in good["execution"]["stdout"]

    paused = json.loads(
        terminal_assistant(
            {
                "action": "create_python",
                "filename": "paused",
                "directory": str(tmp_path),
                "code": "print('done')\ninput('Premi INVIO per chiudere...')\n",
                "run_after": True,
            }
        )
    )
    assert paused["ok"] is True and "EOFError" not in paused["execution"]["stderr"]

def test_destructive_quick_command_blocked_without_confirmation(tmp_path):
    blocked = json.loads(
        terminal_assistant(
            {
                "action": "quick_command",
                "command": "Remove-Item foo.txt",
                "cwd": str(tmp_path),
            }
        )
    )
    assert blocked["ok"] is False
    assert blocked["error"] == "explicit_confirmation_required"


def test_quick_command_redacts_secrets_from_stdout(tmp_path):
    res = json.loads(
        terminal_assistant(
            {
                "action": "quick_command",
                "command": 'Write-Output "api_key=sk-1234567890abcdefghijklmnop"',
                "cwd": str(tmp_path),
            }
        )
    )
    assert res["ok"] is True
    assert "sk-1234567890" not in res["stdout"]
    assert "[REDACTED]" in res["stdout"]
