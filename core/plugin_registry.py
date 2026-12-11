"""Central registry: which tools each agent role may use, and whether the hardware allows parallel tasks.

- The role -> tools map is read from ``prompts/agents/<role>.md`` (the ``## Tools`` section), the single source of
  truth also used by the supervisor, so there is one place that says what a role can do.
- ``parallel_workers`` guards against Out-Of-Memory: when the free RAM is below ``MIN_FREE_RAM_GB`` the swarm is
  forced to run its tasks one at a time (sequentially) instead of in parallel.
"""

from __future__ import annotations

import os
from pathlib import Path

from core.paths import get_base_path

ROLES_DIR = get_base_path() / "prompts" / "agents"
MIN_FREE_RAM_ENV = "JARVIS_MIN_FREE_RAM_GB"
DEFAULT_MIN_FREE_RAM_GB = 2.0
_GB = 1024 ** 3


def role_tools(directory: Path | None = None) -> dict[str, tuple[str, ...]]:
    """``{role: (tool, ...)}`` from the role markdown files; a tool that is not listed is denied."""
    directory = Path(directory) if directory is not None else ROLES_DIR
    registry: dict[str, tuple[str, ...]] = {}
    if not directory.is_dir():
        return registry
    for path in sorted(directory.glob("*.md")):
        tools: list[str] = []
        in_tools = False
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("## "):
                in_tools = line[3:].strip().lower() == "tools"
            elif in_tools and line.lstrip().startswith("- "):
                tools.append(line.lstrip()[2:].strip().strip("`"))
        registry[path.stem] = tuple(tools)
    return registry


def tools_for_role(role: str, directory: Path | None = None) -> tuple[str, ...]:
    return role_tools(directory).get(role, ())


def is_tool_allowed(role: str, tool: str, directory: Path | None = None) -> bool:
    return tool in tools_for_role(role, directory)


def min_free_ram_gb() -> float:
    try:
        return max(0.0, float(os.environ.get(MIN_FREE_RAM_ENV, DEFAULT_MIN_FREE_RAM_GB)))
    except ValueError:
        return DEFAULT_MIN_FREE_RAM_GB


def free_ram_gb() -> float | None:
    """Available RAM in GB, or None when it cannot be measured (psutil missing): then nothing is blocked."""
    try:
        import psutil
        return psutil.virtual_memory().available / _GB
    except Exception:  # noqa: BLE001 - a failing probe must never stop the swarm
        return None


def parallel_allowed() -> tuple[bool, str]:
    """(allowed, reason). Parallel tasks are blocked while the free RAM is under the threshold."""
    free, floor = free_ram_gb(), min_free_ram_gb()
    if free is not None and free < floor:
        return False, f"free RAM {free:.1f} GB below {floor:.1f} GB: tasks forced to run sequentially"
    return True, ""


def parallel_workers(requested: int) -> tuple[int, str]:
    """Worker count to use for ``requested`` parallel workers, plus the reason when it was reduced to 1."""
    allowed, reason = parallel_allowed()
    return (max(1, int(requested)), "") if allowed else (1, reason)
