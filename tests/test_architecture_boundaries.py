"""Architectural boundary and top-level acyclic package dependency checks."""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOP_PACKAGES = ("core", "actions", "memory", "plugins", "providers")


def _is_type_checking_guard(node: ast.stmt) -> bool:
    if not isinstance(node, ast.If):
        return False
    test = node.test
    return (isinstance(test, ast.Name) and test.id == "TYPE_CHECKING") or (
        isinstance(test, ast.Attribute) and test.attr == "TYPE_CHECKING"
    )


def _iter_module_level_imports(tree: ast.Module):
    for node in tree.body:
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            yield node
        elif isinstance(node, ast.If) and not _is_type_checking_guard(node):
            for sub in (*node.body, *node.orelse):
                if isinstance(sub, (ast.Import, ast.ImportFrom)):
                    yield sub
        elif isinstance(node, ast.Try):
            containers = [*node.body, *node.orelse, *node.finalbody]
            for handler in node.handlers:
                containers.extend(handler.body)
            for sub in containers:
                if isinstance(sub, (ast.Import, ast.ImportFrom)):
                    yield sub


def _package_dependency_graph() -> dict[str, set[str]]:
    graph: dict[str, set[str]] = {pkg: set() for pkg in TOP_PACKAGES}
    for pkg in TOP_PACKAGES:
        pkg_dir = ROOT / pkg
        if not pkg_dir.is_dir():
            continue
        for py_file in pkg_dir.rglob("*.py"):
            if "__pycache__" in py_file.parts:
                continue
            tree = ast.parse(py_file.read_text(encoding="utf-8", errors="replace"), filename=str(py_file))
            for stmt in _iter_module_level_imports(tree):
                if isinstance(stmt, ast.Import):
                    targets = [alias.name.split(".")[0] for alias in stmt.names]
                elif stmt.level == 0 and stmt.module:
                    targets = [stmt.module.split(".")[0]]
                else:
                    continue
                for target in targets:
                    if target in TOP_PACKAGES and target != pkg:
                        graph[pkg].add(target)
    return graph


def test_no_cycles_between_top_level_packages():
    graph = _package_dependency_graph()
    cycles: list[list[str]] = []
    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done

    def dfs(node: str, stack: list[str]) -> None:
        state[node] = 1
        stack.append(node)
        for nxt in sorted(graph.get(node, ())):
            if state.get(nxt, 0) == 1:
                idx = stack.index(nxt)
                cycles.append([*stack[idx:], nxt])
            elif state.get(nxt, 0) == 0:
                dfs(nxt, stack)
        stack.pop()
        state[node] = 2

    for pkg in TOP_PACKAGES:
        if state.get(pkg, 0) == 0:
            dfs(pkg, [])

    assert cycles == [], f"Unexpected top-level package cycles: {cycles}"


def test_providers_package_never_imports_ui():
    providers_dir = ROOT / "providers"
    offending: list[str] = []
    for py_file in providers_dir.rglob("*.py"):
        if "__pycache__" in py_file.parts:
            continue
        tree = ast.parse(py_file.read_text(encoding="utf-8", errors="replace"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                if any(alias.name == "ui" or alias.name.startswith("ui.") for alias in node.names):
                    offending.append(f"{py_file.name}:{node.lineno}")
            elif (
                isinstance(node, ast.ImportFrom)
                and node.level == 0
                and node.module
                and (node.module == "ui" or node.module.startswith("ui."))
            ):
                offending.append(f"{py_file.name}:{node.lineno}")
    assert offending == [], f"providers/ must not import ui: {offending}"


def test_top_level_package_edges_are_acyclic_snapshot():
    graph = _package_dependency_graph()
    bidirectional = [
        (src, dst)
        for src, dsts in graph.items()
        for dst in dsts
        if src in graph.get(dst, set()) and src < dst
    ]
    assert bidirectional == []
