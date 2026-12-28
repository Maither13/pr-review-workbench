import pytest
from cron_field import expand_cron_field


def test_ranges_steps_and_dedup_sorting():
    assert expand_cron_field("1-5", 0, 59) == [1, 2, 3, 4, 5]
    assert expand_cron_field("*/15", 0, 59) == [0, 15, 30, 45]
    assert expand_cron_field("1-10/3,2,1", 0, 59) == [1, 2, 4, 7, 10]


def test_rejects_out_of_range_and_invalid_step():
    with pytest.raises(ValueError):
        expand_cron_field("60", 0, 59)
    with pytest.raises(ValueError):
        expand_cron_field("5-2", 0, 59)
    with pytest.raises(ValueError):
        expand_cron_field("*/0", 0, 59)
