"""Opt-in asynchronous DAG task execution engine with cycle detection."""
from __future__ import annotations

import asyncio
import inspect
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any


class DAGError(RuntimeError):
    """Base error for DAG validation and execution failures."""


class DAGCycleError(DAGError):
    """Raised when a task dependency graph contains a cycle."""


class DAGExecutionError(DAGError):
    """Raised when one or more DAG nodes fail during execution."""

    def __init__(self, errors: dict[str, BaseException], completed: dict[str, Any]) -> None:
        self.errors = dict(errors)
        self.completed = dict(completed)
        failed = ", ".join(sorted(self.errors))
        super().__init__(f"DAG failed on node(s): {failed}")


@dataclass(frozen=True, slots=True)
class DAGNode:
    node_id: str
    fn: Callable[[dict[str, Any]], Awaitable[Any] | Any]
    deps: tuple[str, ...] = ()
    timeout_seconds: float | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.node_id, str) or not self.node_id.strip():
            raise ValueError("node_id must not be empty.")
        if not callable(self.fn):
            raise TypeError("DAGNode fn must be callable.")
        if any(not isinstance(dep, str) or not dep.strip() for dep in self.deps):
            raise ValueError("DAG dependencies must be non-empty node IDs.")


class DAGTaskEngine:
    """Executes dependency-ordered tasks concurrently up to bounded concurrency."""

    def __init__(self) -> None:
        self._nodes: dict[str, DAGNode] = {}

    def add_node(
        self,
        node_id: str,
        fn: Callable[[dict[str, Any]], Awaitable[Any] | Any],
        *,
        deps: tuple[str, ...] | list[str] = (),
        timeout_seconds: float | None = None,
    ) -> DAGNode:
        norm_id = str(node_id).strip()
        if norm_id in self._nodes:
            raise ValueError(f"Duplicate DAG node {norm_id!r}.")
        node = DAGNode(
            node_id=norm_id,
            fn=fn,
            deps=tuple(str(d).strip() for d in deps),
            timeout_seconds=timeout_seconds,
        )
        self._nodes[norm_id] = node
        return node

    def validate(self) -> list[str]:
        """Validate dependencies and return a deterministic topological order."""
        for node in self._nodes.values():
            for dep in node.deps:
                if dep not in self._nodes:
                    raise ValueError(f"Node {node.node_id!r} depends on unknown node {dep!r}.")
        indegree = {nid: len(set(node.deps)) for nid, node in self._nodes.items()}
        children: dict[str, list[str]] = {nid: [] for nid in self._nodes}
        for node in self._nodes.values():
            for dep in set(node.deps):
                children[dep].append(node.node_id)

        ready = sorted(nid for nid, deg in indegree.items() if deg == 0)
        order: list[str] = []
        while ready:
            nid = ready.pop(0)
            order.append(nid)
            for child in sorted(children[nid]):
                indegree[child] -= 1
                if indegree[child] == 0:
                    ready.append(child)
            ready.sort()

        if len(order) != len(self._nodes):
            raise DAGCycleError("Cycle detected in DAG dependencies.")
        return order

    async def run(
        self,
        *,
        max_concurrency: int = 4,
    ) -> dict[str, Any]:
        """Execute ready DAG nodes in parallel batches until completion or failure."""
        if max_concurrency < 1:
            raise ValueError("max_concurrency must be >= 1.")
        self.validate()
        pending = set(self._nodes)
        results: dict[str, Any] = {}
        errors: dict[str, BaseException] = {}
        semaphore = asyncio.Semaphore(max_concurrency)

        async def _run_node(node: DAGNode) -> Any:
            dep_results = {dep: results[dep] for dep in node.deps}
            async with semaphore:
                if inspect.iscoroutinefunction(node.fn) or inspect.iscoroutinefunction(
                    type(node.fn).__call__
                ):
                    coro = node.fn(dep_results)
                else:

                    async def _invoke_sync() -> Any:
                        outcome = await asyncio.to_thread(node.fn, dep_results)
                        if inspect.isawaitable(outcome):
                            return await outcome
                        return outcome

                    coro = _invoke_sync()
                if node.timeout_seconds is not None:
                    return await asyncio.wait_for(coro, timeout=node.timeout_seconds)
                return await coro

        while pending:
            ready = sorted(
                nid
                for nid in pending
                if all(dep in results for dep in self._nodes[nid].deps)
                and not any(dep in errors for dep in self._nodes[nid].deps)
            )
            if not ready:
                break
            batch = await asyncio.gather(
                *(_run_node(self._nodes[nid]) for nid in ready),
                return_exceptions=True,
            )
            for nid, outcome in zip(ready, batch, strict=True):
                pending.discard(nid)
                if isinstance(outcome, BaseException):
                    errors[nid] = outcome
                else:
                    results[nid] = outcome

        if errors:
            raise DAGExecutionError(errors, results)
        return results
