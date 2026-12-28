from auth_guard import has_required_scopes, is_token_expired


def test_token_before_expiry():
    assert is_token_expired(exp=1700000100, now=1700000000) is False


def test_token_exact_expiry_boundary():
    assert is_token_expired(exp=1700000000, now=1700000000) is True


def test_scopes_require_all_and_allow_empty():
    assert has_required_scopes(["read", "write"], ["read"]) is False
    assert has_required_scopes(["read", "write"], ["read", "write", "admin"]) is True
    assert has_required_scopes([], ["read"]) is True
