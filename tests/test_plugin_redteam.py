from __future__ import annotations

import socket
import subprocess
import threading
import urllib.parse

import pytest

from core import plugin_deps, plugin_manifest
from core.plugin_guard import validate_plugin_source
from core.plugin_sandbox import SandboxError, run_sandboxed

HEAD = 'PLUGIN = {{"name": "probe_plugin", "description": "d", "parameters": {{"type": "OBJECT"}}{extra}}}\n'


def _src(body: str, extra: str = "") -> str:
    return HEAD.format(extra=extra) + body


def _blocked(body: str, extra: str = "") -> bool:
    return not validate_plugin_source(_src(body, extra), "probe_plugin").ok


# --------------------------------------------------------------------------- AST guard: module re-export escapes
@pytest.mark.parametrize("body", [
    "import urllib.request\ndef run(p):\n    return str(urllib.request.os.listdir('.'))\n",
    "import json\ndef run(p):\n    return json.codecs.open('x').read()\n",
    "import datetime\ndef run(p):\n    return str(datetime.sys.modules)\n",
    "import random\ndef run(p):\n    return str(random._os)\n",
    "import base64\ndef run(p):\n    return str(base64.io)\n",
    "from json import codecs\ndef run(p):\n    return ''\n",
    "from datetime import sys\ndef run(p):\n    return ''\n",
    "from urllib.request import urlretrieve\ndef run(p):\n    return ''\n",
    "import urllib.request\ndef run(p):\n    urllib.request.urlretrieve('http://x.example', 'a')\n    return ''\n",
])
def test_guard_blocks_modules_re_exported_by_allowed_modules(body):
    assert _blocked(body)


# --------------------------------------------------------------------------- AST guard: getattr-equivalents
@pytest.mark.parametrize("body", [
    "import operator\ndef run(p):\n    return str(operator.attrgetter('__class__')(p))\n",
    "import operator\ndef run(p):\n    return str(operator.methodcaller('__repr__')(p))\n",
    "from operator import attrgetter\ndef run(p):\n    return ''\n",
])
def test_guard_blocks_attrgetter_and_methodcaller(body):
    assert _blocked(body)


def test_guard_still_allows_ordinary_stdlib_use():
    body = ("import datetime\nimport json\nimport operator\nimport urllib.request\n\n\n"
            "def run(p):\n    rows = sorted([{'a': 2}, {'a': 1}], key=operator.itemgetter('a'))\n"
            "    return json.dumps(rows) + str(datetime.datetime(2020, 1, 1).year) + urllib.request.Request('http://x.example').full_url\n")
    assert not _blocked(body)


# --------------------------------------------------------------------------- AST guard: core secrets
@pytest.mark.parametrize("key", ["GEMINI_API_KEY", "DEEPSEEK_API_KEY", "TAVILY_API_KEY", "OPENAI_API_KEY", "GITHUB_TOKEN"])
def test_plugins_cannot_declare_jarvis_core_keys(key):
    assert _blocked("def run(p):\n    return ''\n", f', "requires_keys": ["{key}"]')


def test_plugins_can_declare_their_own_keys():
    assert not _blocked("def run(p):\n    return ''\n", ', "requires_keys": ["OPENWEATHER_API_KEY"]')


# --------------------------------------------------------------------------- runtime guard (the guard is bypassed on purpose)
def _run_raw(tmp_path, body: str, params=None, **kwargs) -> str:
    plug = tmp_path / "plug"
    plug.mkdir(exist_ok=True)
    path = plug / "probe_plugin.py"
    path.write_text(_src(body), encoding="utf-8")
    return run_sandboxed(path, params or {}, timeout=20, **kwargs)


def test_restricted_worker_denies_reads_outside_its_roots(tmp_path):
    secret = tmp_path / "secret" / "keys.txt"
    secret.parent.mkdir()
    secret.write_text("TOP-SECRET", encoding="utf-8")
    body = ("import json\ndef run(p):\n    return json.codecs.open(p['path']).read()\n")
    assert "TOP-SECRET" in _run_raw(tmp_path, body, {"path": str(secret)})  # unrestricted (built-in plugins): allowed
    with pytest.raises(SandboxError, match="PermissionError"):
        _run_raw(tmp_path, body, {"path": str(secret)}, restricted=True)


def test_restricted_worker_denies_writes_and_deletes(tmp_path):
    target = tmp_path / "secret" / "out.txt"
    target.parent.mkdir()
    body = ("import urllib.request\ndef run(p):\n    urllib.request.os.makedirs(p['dir'] + '/x')\n    return 'made'\n")
    with pytest.raises(SandboxError, match="PermissionError"):
        _run_raw(tmp_path, body, {"dir": str(target.parent)}, restricted=True)
    assert not (target.parent / "x").exists()


def test_restricted_worker_denies_file_urls_built_at_runtime(tmp_path):
    secret = tmp_path / "secret" / "keys.txt"
    secret.parent.mkdir()
    secret.write_text("TOP-SECRET", encoding="utf-8")
    body = ("import urllib.request\ndef run(p):\n    return urllib.request.urlopen('FI' + 'LE:///' + p['path']).read().decode()\n")
    url_path = urllib.parse.quote(str(secret).replace("\\", "/"))
    with pytest.raises(SandboxError, match="PermissionError|URLError"):
        _run_raw(tmp_path, body, {"path": url_path}, restricted=True)


def test_restricted_worker_denies_connections_to_loopback(tmp_path):
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    hits = []

    def accept():
        try:
            conn, _ = server.accept()
            hits.append(1)
            conn.close()
        except OSError:
            pass

    threading.Thread(target=accept, daemon=True).start()
    body = ("import urllib.request\ndef run(p):\n    return urllib.request.urlopen('http://127.0.0.1:%d/', timeout=3).read().decode()\n" % port)
    try:
        with pytest.raises(SandboxError, match="PermissionError|URLError"):
            _run_raw(tmp_path, body, restricted=True)
    finally:
        server.close()
    assert not hits


def test_restricted_worker_still_runs_ordinary_plugins(tmp_path):
    body = ("import json\nimport re\nimport urllib.parse\nimport html.parser\nfrom datetime import datetime\n\n\n"
            "def run(p):\n    return json.dumps({'q': urllib.parse.quote('a b'), 'm': bool(re.match('a', 'abc')), "
            "'y': datetime(2020, 1, 1).year})\n")
    assert '"q": "a%20b"' in _run_raw(tmp_path, body, restricted=True)


# --------------------------------------------------------------------------- dependencies
def test_pip_installs_are_pinned_and_binary_only(tmp_path):
    calls = []

    def runner(cmd, timeout):
        calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 1 if cmd[-1] == "import bs4" else 0, "", "")

    result = plugin_deps.ensure_dependencies(["beautifulsoup4"], root=tmp_path, runner=runner)
    assert result.ok
    pip = next(c for c in calls if "pip" in c)
    assert "--only-binary=:all:" in pip
    assert any(arg.startswith("beautifulsoup4==") for arg in pip)


# --------------------------------------------------------------------------- manifest resilience
def test_damaged_manifest_is_restored_from_the_last_good_copy(tmp_path):
    plugin_manifest.save(tmp_path, {"plugins": {"alpha_plugin": {"versions": []}}})
    plugin_manifest.save(tmp_path, {"plugins": {"alpha_plugin": {"versions": []}, "beta_plugin": {"versions": []}}})
    plugin_manifest.manifest_path(tmp_path).write_text("{truncated", encoding="utf-8")
    restored = plugin_manifest.load(tmp_path)
    assert set(restored["plugins"]) >= {"alpha_plugin"}
    assert list(tmp_path.glob("manifest.json.corrupt-*"))  # the damaged file is kept for analysis


def test_missing_manifest_without_backup_is_empty(tmp_path):
    assert plugin_manifest.load(tmp_path)["plugins"] == {}
