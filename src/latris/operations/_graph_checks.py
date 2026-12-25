"""Shared graph-structure checks (pure functions, no I/O)."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from typing import Protocol


class _HasDirection(Protocol):
    @property
    def from_id(self) -> str: ...

    @property
    def to_id(self) -> str: ...


def find_cycle(edges: Sequence[_HasDirection]) -> tuple[bool, str | None]:
    """DFS cycle detection. Returns ``(True, first_cyclic_node_id)`` or ``(False, None)``."""
    adj: dict[str, list[str]] = defaultdict(list)
    for e in edges:
        adj[e.from_id].append(e.to_id)

    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[str, int] = defaultdict(int)

    def dfs(node: str) -> bool:
        color[node] = GRAY
        for neighbour in adj.get(node, []):
            if color[neighbour] == GRAY:
                return True
            if color[neighbour] == WHITE and dfs(neighbour):
                return True
        color[node] = BLACK
        return False

    # In the links' order, never a set's: which factor a cycle is reported at is then the same on every run.
    all_nodes: dict[str, None] = {}
    for e in edges:
        all_nodes[e.from_id] = None
        all_nodes[e.to_id] = None

    for node in all_nodes:
        if color[node] == WHITE and dfs(node):
            return True, node
    return False, None
