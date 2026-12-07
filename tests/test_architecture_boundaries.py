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


def test_no_cross_workspace_python_imports():
    forbidden = ("jarvis_hud_react", "my_prompt_library", "gods_eye_view_main")
    prod_dirs = (
        "actions",
        "adapters",
        "agents",
        "capabilities",
        "core",
        "dashboard",
        "kernel",
        "memory",
        "orchestrator",
        "plugins",
        "providers",
        "runtime",
        "server",
        "ui_components",
        "tests",
    )
    py_files = [
        *(ROOT / name for name in ("main.py", "ui.py", "diagnostics.py") if (ROOT / name).is_file()),
        *(p for folder in prod_dirs if (ROOT / folder).is_dir() for p in sorted((ROOT / folder).rglob("*.py"))),
    ]
    for py_file in py_files:
        for mod in _imported_roots(py_file):
            root_pkg = mod.split(".", 1)[0]
            assert root_pkg not in forbidden, (
                f"{py_file.relative_to(ROOT)} must not import workspace {root_pkg!r}"
            )


def test_headless_hexagonal_layers_never_import_qt_ui_or_main():
    forbidden_roots = {"PyQt6", "ui", "ui_components", "main"}
    for layer in ("kernel", "capabilities", "orchestrator", "adapters", "server"):
        layer_dir = ROOT / layer
        if not layer_dir.is_dir():
            continue
        for py_file in sorted(layer_dir.rglob("*.py")):
            for mod in _imported_roots(py_file):
                root_pkg = mod.split(".", 1)[0]
                assert root_pkg not in forbidden_roots, (
                    f"{py_file.relative_to(ROOT)} must remain headless (found {mod!r})"
                )
