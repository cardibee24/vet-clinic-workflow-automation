"""Invoice money maths. Integers only (cents, basis points) - no floats near money."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Totals:
    subtotal_cents: int
    discount_cents: int
    tax_cents: int
    total_cents: int


def compute_totals(subtotal_cents: int, discount_cents: int, tax_rate_bps: int) -> Totals:
    """total = (subtotal - discount) + tax, where tax applies to the discounted amount.

    The discount can never exceed the subtotal. Tax is rounded half-up to the cent.
    """
    discount = max(0, min(discount_cents, subtotal_cents))
    taxable = subtotal_cents - discount
    tax = (taxable * tax_rate_bps + 5000) // 10000
    return Totals(subtotal_cents, discount, tax, taxable + tax)
