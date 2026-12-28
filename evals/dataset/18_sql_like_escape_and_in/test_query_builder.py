from query_builder import build_in_clause, build_like_pattern


def test_escapes_like_wildcards_and_backslash():
    assert build_like_pattern("50%_off\\deal") == r"%50\%\_off\\deal%"


def test_in_clause_handles_empty_and_non_empty():
    sql, params = build_in_clause("status", [])
    assert sql == "1 = 0"
    assert params == []

    sql2, params2 = build_in_clause("status", ["open", "closed"])
    assert sql2 == "status IN (?, ?)"
    assert params2 == ["open", "closed"]
