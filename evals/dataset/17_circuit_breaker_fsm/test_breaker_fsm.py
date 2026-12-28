from breaker_fsm import CircuitBreaker


def test_success_resets_failure_count_and_closes_half_open():
    cb = CircuitBreaker(failure_threshold=2, recovery_timeout=10.0)
    cb.record_failure(1.0)
    cb.record_success()
    cb.record_failure(2.0)
    assert cb.state == "closed"

    cb.record_failure(3.0)
    assert cb.state == "open"
    assert cb.allow_request(10.0) is False
    assert cb.allow_request(13.0) is True
    assert cb.state == "half_open"
    cb.record_success()
    assert cb.state == "closed"
    assert cb.failure_count == 0


def test_half_open_failure_immediately_reopens():
    cb = CircuitBreaker(failure_threshold=3, recovery_timeout=10.0)
    cb.record_failure(1.0)
    cb.record_failure(2.0)
    cb.record_failure(3.0)
    assert cb.allow_request(13.0) is True
    cb.record_success()
    # Trip again and probe failure in half_open
    cb.record_failure(20.0)
    cb.record_failure(21.0)
    cb.record_failure(22.0)
    assert cb.allow_request(32.0) is True
    assert cb.state == "half_open"
    cb.failure_count = 0
    cb.record_failure(33.0)
    assert cb.state == "open"
    assert cb.opened_at == 33.0
