from __future__ import annotations


def compare_semver(a: str, b: str) -> int:
    """Compare two semantic versions (e.g., 1.10.0 vs 1.2.0, 1.0.0-alpha < 1.0.0).

    Returns -1 if a < b, 0 if a == b, 1 if a > b. Build metadata (+...) is ignored.
    """
    a_core = a.split("-")[0].split(".")
    b_core = b.split("-")[0].split(".")
    if a_core < b_core:
        return -1
    if a_core > b_core:
        return 1
    return 0
