from __future__ import annotations


def _matches(pattern: str, action: str) -> bool:
    if pattern == "*":
        return True
    if pattern.endswith("*"):
        return action.startswith(pattern[:-1])
    return pattern == action


def is_allowed(action: str, allow_rules: list[str], deny_rules: list[str] | None = None) -> bool:
    """Check if action is permitted. Explicit deny rules always override allow rules.

    Namespace wildcards like 'repo:*' match 'repo:read' and 'repo:write', NOT 'repository:read'.
    """
    for rule in allow_rules:
        if _matches(rule, action):
            return True
    for rule in deny_rules or []:
        if _matches(rule, action):
            return False
    return False
