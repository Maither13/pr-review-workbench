from __future__ import annotations


def has_cycle(graph: dict[str, list[str]]) -> bool:
    """Return True iff the directed graph contains at least one cycle."""
    visited: set[str] = set()

    def dfs(node: str) -> bool:
        if node in visited:
            return True
        visited.add(node)
        for nxt in graph.get(node, []):
            if dfs(nxt):
                return True
        return False

    first = next(iter(graph), None)
    return dfs(first) if first is not None else False
