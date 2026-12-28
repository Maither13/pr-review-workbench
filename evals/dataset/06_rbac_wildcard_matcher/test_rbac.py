from rbac import is_allowed


def test_deny_overrides_allow():
    assert is_allowed("repo:delete", ["repo:*"], ["repo:delete"]) is False
    assert is_allowed("repo:read", ["repo:*"], ["repo:delete"]) is True


def test_wildcard_respects_namespace_separator():
    assert is_allowed("repo:write", ["repo:*"]) is True
    assert is_allowed("repository:write", ["repo:*"]) is False
    assert is_allowed("repo:sub:read", ["repo:*"]) is True
