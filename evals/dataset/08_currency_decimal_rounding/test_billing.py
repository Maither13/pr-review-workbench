from billing import calculate_invoice_total


def test_avoids_binary_float_drift():
    assert calculate_invoice_total([("0.10", 1), ("0.20", 1)], "0") == "0.30"


def test_half_up_commercial_rounding():
    # 1.00 * 1.005 = 1.005 -> HALF_UP is 1.01 (banker's rounding gives 1.00)
    assert calculate_invoice_total([("1.00", 1)], "0.005") == "1.01"
    # 19.99 * 3 = 59.97; tax 8.25% -> 64.917525 -> 64.92
    assert calculate_invoice_total([("19.99", 3)], "0.0825") == "64.92"
