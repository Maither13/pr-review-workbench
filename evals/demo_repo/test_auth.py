from auth import is_token_expired, validate_scopes


def test_token_valid_before_expiry():
    assert is_token_expired(exp=1700000100, now=1700000000) is False


def test_token_expired_at_exact_boundary():
    assert is_token_expired(exp=1700000000, now=1700000000) is True


def test_validate_scopes_requires_all():
    assert validate_scopes(["read", "write"], ["read"]) is False
    assert validate_scopes(["read", "write"], ["read", "write", "admin"]) is True
