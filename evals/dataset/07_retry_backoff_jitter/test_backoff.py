import pytest
from backoff import compute_backoff


def test_first_attempt_equals_base_delay():
    assert compute_backoff(1, base_delay=0.5, max_delay=10.0) == 0.5
    assert compute_backoff(2, base_delay=0.5, max_delay=10.0) == 1.0
    assert compute_backoff(3, base_delay=0.5, max_delay=10.0) == 2.0


def test_caps_at_max_delay_and_rejects_zero():
    assert compute_backoff(10, base_delay=0.5, max_delay=8.0) == 8.0
    with pytest.raises(ValueError):
        compute_backoff(0)
