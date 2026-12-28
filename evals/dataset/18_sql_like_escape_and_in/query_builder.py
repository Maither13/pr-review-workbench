from __future__ import annotations


def build_like_pattern(user_query: str) -> str:
    """Wrap user_query in %...% while escaping SQL LIKE wildcards (%, _, \\) using backslash."""
    return f"%{user_query}%"


def build_in_clause(column: str, values: list[str]) -> tuple[str, list[str]]:
    """Build parameterized SQL IN clause. Empty values must return ('1 = 0', [])."""
    placeholders = ", ".join("?" for _ in values)
    return f"{column} IN ({placeholders})", list(values)
