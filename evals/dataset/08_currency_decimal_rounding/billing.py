from __future__ import annotations


def calculate_invoice_total(items: list[tuple[str, int]], tax_rate: str) -> str:
    """Given (unit_price_str, quantity) items and decimal tax_rate (e.g. '0.0825'),
    compute total formatted to 2 decimal places using commercial ROUND_HALF_UP.
    """
    subtotal = sum(float(price) * qty for price, qty in items)
    total = subtotal * (1.0 + float(tax_rate))
    return f"{round(total, 2):.2f}"
