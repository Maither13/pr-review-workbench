from config_merge import deep_merge


def test_recursive_merge_does_not_mutate_inputs():
    base = {"db": {"host": "localhost", "port": 5432}, "tags": ["a"]}
    override = {"db": {"port": 5433, "ssl": True}, "tags": ["b"]}
    merged = deep_merge(base, override)

    assert merged == {"db": {"host": "localhost", "port": 5433, "ssl": True}, "tags": ["b"]}
    assert base == {"db": {"host": "localhost", "port": 5432}, "tags": ["a"]}
    merged["db"]["host"] = "changed"
    merged["tags"].append("c")
    assert base["db"]["host"] == "localhost"
    assert override["tags"] == ["b"]
