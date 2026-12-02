"""AST boundary checks ensuring architectural layering stays acyclic."""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _imported_roots(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    roots: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                roots.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            roots.add(node.module)
    return roots


def test_capabilities_never_import_providers_ui_or_main():
    cap_dir = ROOT / "capabilities"
    for py_file in sorted(cap_dir.glob("*.py")):
        imports = _imported_roots(py_file)
        for mod in imports:
            assert not mod.startswith("providers"), (
                f"{py_file.name} must not import provider implementation {mod!r}"
            )
            assert mod != "ui" and not mod.startswith("ui."), (
                f"{py_file.name} must not import UI module {mod!r}"
            )
            assert mod != "main", f"{py_file.name} must not import main"


def test_providers_base_reexports_canonical_capability_protocols():
    from capabilities import providers as cap
    from providers import base

    assert base.LLM is cap.LLM
    assert base.STT is cap.STT
    assert base.TTS is cap.TTS
    assert base.Engine is cap.Engine
    assert base.FunctionCall is cap.FunctionCall
    assert base.Msg is cap.Msg
