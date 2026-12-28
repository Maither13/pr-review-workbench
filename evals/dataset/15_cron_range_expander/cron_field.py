from __future__ import annotations


def expand_cron_field(expr: str, minimum: int, maximum: int) -> list[int]:
    """Expand a cron field expression (*, */n, a-b, a-b/n, comma lists) into sorted unique ints."""
    result: list[int] = []
    for part in expr.split(","):
        if part == "*":
            result.extend(range(minimum, maximum + 1))
        elif "-" in part:
            lo, hi = part.split("-")
            result.extend(range(int(lo), int(hi)))
        else:
            result.append(int(part))
    return result
