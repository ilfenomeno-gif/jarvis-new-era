import json
import os

import pytest

from plugins import fs_sandbox
from plugins.fs_sandbox import FsSandbox


@pytest.fixture
def sandbox(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    return FsSandbox(
        allowed_roots=[str(root)],
        max_file_size_mb=0.001,  # ~1 KB
        max_files_per_call=3,
        config_path=tmp_path / "missing.json",
    )


def test_nested_write_and_read(sandbox):
    result = sandbox.execute("write_file", path="a/b/c.txt", content="hello")
    assert result["ok"] and result["bytes"] == 5
    read = sandbox.execute("read_file", path="a/b/c.txt")
    assert read["content"] == "hello"
    assert sandbox.execute("mkdir", path="x/y/z")["ok"]


def test_traversal_and_outside_root_refused(sandbox, tmp_path):
    assert not sandbox.execute("write_file", path="../evil.txt", content="x")["ok"]
    outside = tmp_path / "outside.txt"
    result = sandbox.execute("write_file", path=str(outside), content="x")
    assert not result["ok"] and "outside" in result["error"]
    assert not outside.exists()


def test_symlink_escape_refused(sandbox, tmp_path):
    target = tmp_path / "secret_dir"
    target.mkdir()
    link = tmp_path / "ws" / "link"
    try:
        os.symlink(target, link, target_is_directory=True)
    except (OSError, NotImplementedError):
        if os.name != "nt":
            pytest.skip("symlinks not permitted")
        import subprocess

        made = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True)
        if made.returncode != 0:
            pytest.skip("neither symlinks nor junctions available")
    result = sandbox.execute("write_file", path="link/f.txt", content="x")
    assert not result["ok"]
    assert not (target / "f.txt").exists()


@pytest.mark.parametrize("name", [".env", ".env.local", ".git/config", "node_modules/x.js", "id_rsa", "k.pem", "a.KEY"])
def test_blocked_patterns(sandbox, name):
    result = sandbox.execute("write_file", path=name, content="x")
    assert not result["ok"] and "blocked" in result["error"]


def test_audit_directory_is_not_writable_through_tool(sandbox):
    assert not sandbox.execute("write_file", path=".audit/fs.log", content="x")["ok"]


def test_size_limit_and_append_limit(sandbox):
    assert not sandbox.execute("write_file", path="big.txt", content="x" * 2000)["ok"]
    assert sandbox.execute("write_file", path="f.txt", content="x" * 900)["ok"]
    assert not sandbox.execute("append_file", path="f.txt", content="x" * 200)["ok"]


def test_overwrite_requires_flag_and_is_audited(sandbox):
    assert sandbox.execute("write_file", path="f.txt", content="one")["ok"]
    assert not sandbox.execute("write_file", path="f.txt", content="two")["ok"]
    assert sandbox.execute("write_file", path="f.txt", content="three", overwrite=True)["ok"]
    lines = [json.loads(line) for line in sandbox.audit_path.read_text(encoding="utf-8").splitlines()]
    replaced = [e for e in lines if e["ok"] and e.get("overwrite")]
    assert replaced and replaced[0]["size_before"] == 3 and replaced[0]["size_after"] == 5
    assert "ts" in replaced[0]


def test_copy_and_move_inside_root_and_refuse_outside(sandbox, tmp_path):
    sandbox.execute("write_file", path="src/a.txt", content="A")
    sandbox.execute("write_file", path="src/sub/b.txt", content="B")
    assert sandbox.execute("copy", src="src", dst="dup")["ok"]
    assert sandbox.execute("read_file", path="dup/sub/b.txt")["content"] == "B"
    assert sandbox.execute("move", src="dup/a.txt", dst="moved/a.txt")["ok"]
    assert not sandbox.execute("move", src="src/a.txt", dst=str(tmp_path / "out.txt"))["ok"]
    assert not sandbox.execute("copy", src=str(tmp_path / "ws"), dst="again")["ok"]
    assert not sandbox.execute("copy", src="src", dst="src/inside")["ok"]


def test_copy_directory_respects_file_limit(sandbox):
    for i in range(4):
        sandbox.execute("write_file", path=f"many/{i}.txt", content="x")
    result = sandbox.execute("copy", src="many", dst="many2")
    assert not result["ok"] and "files" in result["error"]


def test_no_delete_action(sandbox):
    result = sandbox.execute("delete", path="f.txt")
    assert not result["ok"] and "unknown action" in result["error"]


def test_config_adds_patterns_but_cannot_remove_defaults(tmp_path):
    root = tmp_path / "ws"
    root.mkdir()
    config = tmp_path / "cfg.json"
    config.write_text(
        json.dumps({"allowed_roots": [str(root)], "blocked_patterns": ["*.secret"], "max_files_per_call": 7}),
        encoding="utf-8",
    )
    sb = FsSandbox(config_path=config)
    assert sb.max_files == 7
    assert not sb.execute("write_file", path="a.secret", content="x")["ok"]
    assert not sb.execute("write_file", path=".env", content="x")["ok"]


def test_plugin_run_returns_structured_json(tmp_path, monkeypatch):
    monkeypatch.setattr(fs_sandbox, "CONFIG_PATH", tmp_path / "none.json")
    monkeypatch.setattr(fs_sandbox, "DEFAULT_ALLOWED_ROOTS", (tmp_path / "ws",))
    out = json.loads(fs_sandbox.run({"action": "write_file", "path": "n/f.txt", "content": "hi"}))
    assert out["ok"] and out["bytes"] == 2 and out["paths"]
    bad = json.loads(fs_sandbox.run({"action": "write_file", "path": "../x", "content": "hi", "bogus": 1}))
    assert not bad["ok"] and "unknown parameters" in bad["error"]


def test_root_level_files_are_redirected_to_projects_misc(sandbox, tmp_path):
    ws = tmp_path / "ws"
    out = sandbox.execute("write_file", path="note.txt", content="hi")
    assert out["ok"] and (ws / "Projects" / "Misc" / "note.txt").read_text() == "hi"
    assert out["redirected_from"] == "note.txt" and not (ws / "note.txt").exists()
    assert sandbox.execute("append_file", path="note.txt", content="!")["ok"]
    assert (ws / "Projects" / "Misc" / "note.txt").read_text() == "hi!"
    # files already inside a folder, and the blocked patterns, are unaffected
    nested = sandbox.execute("write_file", path="proj/a.txt", content="x")
    assert (ws / "proj" / "a.txt").exists() and "redirected_from" not in nested
    assert not sandbox.execute("write_file", path=".env", content="K=1")["ok"]
