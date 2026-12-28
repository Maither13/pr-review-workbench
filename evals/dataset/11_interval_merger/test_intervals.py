from intervals import merge_intervals


def test_unsorted_touching_and_nested_intervals():
    assert merge_intervals([(5, 7), (1, 5), (2, 3), (10, 12)]) == [(1, 7), (10, 12)]
    assert merge_intervals([]) == []
    assert merge_intervals([(1, 10), (2, 4), (5, 6)]) == [(1, 10)]
