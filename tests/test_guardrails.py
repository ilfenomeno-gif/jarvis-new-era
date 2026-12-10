"""Tests for the command execution security policy."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.guardrails import validate_command


@pytest.mark.parametrize(
    "command",
    [
        ["git", "status"],
        ["gh", "copilot", "suggest", "Explain this code"],
        ["pytest", "tests", "-q"],
        ["code", "--version"],
    ],
)
def test_development_commands_are_allowed(command):
    validate_command(command)


@pytest.mark.parametrize(
    "command",
    [
        ["python", "-V"],
        ["python3", "-V"],
        ["pip", "--version"],
        ["node", "--version"],
        ["npm", "--version"],
        ["npx", "--version"],
        ["C:\\Program Files\\nodejs\\npx.CMD", "--version"],
        ["schtasks", "/query"],
        ["pkexec", "id"],
        ["iptables", "-L"],
    ],
)
def test_interpreters_and_privileged_tools_rejected_for_user_commands(command):
    with pytest.raises(PermissionError, match="not whitelisted"):
        validate_command(command)


def test_string_commands_are_rejected():
    with pytest.raises(PermissionError, match="string commands are not allowed"):
        validate_command("git status")


@pytest.mark.parametrize(
    "command",
    [
        ["python", "-V"],
        ["python3", "-V"],
        ["pip", "--version"],
        ["node", "--version"],
        ["npm", "--version"],
        ["npx", "--version"],
        ["C:\\Program Files\\nodejs\\npx.CMD", "--version"],
    ],
)
def test_interpreters_remain_available_to_internal_actions(command):
    validate_command(command, internal=True)


@pytest.mark.parametrize(
    "command",
    [
        ["rm", "-rf", "folder"],
        ["del", "/f", "file.txt"],
        ["format", "C:"],
        ["shutdown", "/s"],
        ["taskkill", "/f", "/im", "app.exe"],
        ["reg", "delete", "HKCU\\Software\\Example"],
        ["sudo", "python", "script.py"],
        ["powershell", "-Command", "Remove-Item file.txt"],
    ],
)
def test_destructive_commands_are_rejected(command):
    with pytest.raises(PermissionError, match="dangerous command"):
        validate_command(command)


@pytest.mark.parametrize(
    "command",
    [
        ["git", "status", "|", "more"],
        ["python", "-m", "pytest", ">", "test.log"],
        ["git", "status", "&&", "git", "log"],
        ["python", "-c", "print('one'); print('two')"],
        ["python", "-c", "`whoami`"],
        ["python", "-c", "$(whoami)"],
        ["git", "status", "<", "input.txt"],
    ],
)
def test_shell_metacharacters_are_rejected(command):
    with pytest.raises(PermissionError, match="shell metacharacters"):
        validate_command(command)


def test_unlisted_executables_remain_rejected():
    with pytest.raises(PermissionError, match="not whitelisted"):
        validate_command(["unknown_tool", "--version"])


def test_shell_execution_remains_rejected_even_for_allowed_executable():
    with pytest.raises(PermissionError, match="shell execution is disabled"):
        validate_command(["git", "status"], shell=True)


@pytest.mark.parametrize(
    "command",
    [
        ["cmd", "/c", "dir"],
        ["powershell", "-Command", "Get-Process"],
        ["sh", "-c", "ls"],
    ],
)
def test_shell_executables_are_not_allowed_for_user_commands(command):
    with pytest.raises(PermissionError, match="not whitelisted"):
        validate_command(command)


@pytest.mark.parametrize(
    "command",
    [
        ["cmd", "/c", "dir"],
        ["powershell", "-Command", "Get-Process"],
    ],
)
def test_shell_executables_remain_available_to_internal_actions(command):
    validate_command(command, internal=True)


def test_internal_shell_commands_can_contain_sequencing_syntax():
    validate_command(
        ["powershell", "-Command", "first-command; second-command"],
        internal=True,
    )


def test_chrome_is_allowed_only_for_internal_browser_startup(tmp_path):
    chrome = tmp_path / "chrome.exe"
    chrome.touch()

    validate_command([str(chrome), "https://example.org"], internal=True)

    with pytest.raises(PermissionError, match="not whitelisted"):
        validate_command([str(chrome), "https://example.org"])


def test_magnifier_is_allowed_only_for_internal_startup():
    validate_command(["magnify.exe"], internal=True)

    with pytest.raises(PermissionError, match="not whitelisted"):
        validate_command(["magnify.exe"])


def test_only_isolated_internal_docker_commands_are_allowed():
    name = "jarvis-sandbox-" + "a" * 32
    create = [
        "docker", "create", "--name", name, "--pull=never", "--network=none",
        "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
        "--pids-limit=32", "--memory=256m", "--cpus=0.5",
        "--user=65534:65534", "--tmpfs=/tmp:rw,noexec,nosuid,size=16m",
        "-i", "python:3.11-slim", "python", "-I", "-",
    ]
    for command in (create, ["docker", "start", "-a", "-i", name],
                    ["docker", "rm", "-f", name]):
        validate_command(command, internal=True)
        with pytest.raises(PermissionError, match="restricted"):
            validate_command(command)
    unsafe = [
        ["docker", "run", "--privileged", "-v", "C:\\:C:\\host", "image"],
        ["docker", "rm", "-f", "other-container"],
        ["docker", "start", "-a", "-i", "other-container"],
        [*create[:5], "--network=host", *create[6:]],
        [*create[:-4], "python:3.11-slim", "sh", "-c", "whoami"],
        '"C:\\Program Files\\Docker\\docker.exe" run --privileged image',
    ]
    for command in unsafe:
        with pytest.raises(PermissionError, match="restricted"):
            validate_command(command, internal=True)
    with pytest.raises(PermissionError, match="shell execution"):
        validate_command(create, internal=True, shell=True)


def test_guarded_popen_starts_internal_chrome(monkeypatch, tmp_path):
    import subprocess

    from core import guardrails

    chrome = tmp_path / "chrome.exe"
    chrome.touch()
    calls = []

    monkeypatch.setattr(
        subprocess,
        "_original_popen",
        lambda command, **kwargs: calls.append((command, kwargs)) or "started",
        raising=False,
    )

    with pytest.raises(PermissionError, match="not whitelisted"):
        guardrails.guarded_popen(
            [str(chrome), "https://example.org"],
            stdout=subprocess.DEVNULL,
        )

    with guardrails.trusted_internal_subprocess():
        result = guardrails.guarded_popen(
            [str(chrome), "https://example.org"],
            stdout=subprocess.DEVNULL,
        )
    assert result == "started"
    assert calls == [
        ([str(chrome), "https://example.org"], {"stdout": subprocess.DEVNULL})
    ]
