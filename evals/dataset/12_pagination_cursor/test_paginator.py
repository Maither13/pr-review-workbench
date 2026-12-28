from paginator import paginate


def test_exact_multiple_and_first_page():
    res = paginate([1, 2, 3, 4], page=1, page_size=2)
    assert res["items"] == [1, 2]
    assert res["total_pages"] == 2
    assert res["has_next"] is True
    assert res["has_prev"] is False


def test_last_page_and_empty_collection():
    last = paginate([1, 2, 3, 4], page=2, page_size=2)
    assert last["items"] == [3, 4]
    assert last["has_next"] is False
    assert last["has_prev"] is True

    empty = paginate([], page=1, page_size=10)
    assert empty["items"] == []
    assert empty["total_pages"] == 0
    assert empty["has_next"] is False
