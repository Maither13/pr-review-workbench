from rate_limiter import SlidingWindowLimiter


def test_enforces_exact_quota():
    limiter = SlidingWindowLimiter(max_requests=2, window_seconds=10.0)
    assert limiter.allow("u1", 100.0) is True
    assert limiter.allow("u1", 101.0) is True
    assert limiter.allow("u1", 102.0) is False


def test_expires_exactly_at_window_edge():
    limiter = SlidingWindowLimiter(max_requests=1, window_seconds=10.0)
    assert limiter.allow("u1", 100.0) is True
    assert limiter.allow("u1", 109.9) is False
    # At t=110.0, hit at 100.0 is outside (now - 10.0 == 100.0) and must expire.
    assert limiter.allow("u1", 110.0) is True
