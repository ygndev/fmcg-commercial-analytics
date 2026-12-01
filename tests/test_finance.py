import numpy as np
import pandas as pd

from fmcg_analytics.datagen.finance import (
    credit_note_amounts, format_cents, invoice_amounts, parse_cents,
)


def test_invoice_amounts_hand_calculated():
    # 10 x 1.99 = 19.90; 12.5% discount = 2.4875 -> 2.49 (half up)
    gross, discount, net, cost = invoice_amounts(
        np.array([10]), np.array([199]), np.array([1250]), np.array([120])
    )
    assert (gross[0], discount[0], net[0], cost[0]) == (1990, 249, 1741, 1200)


def test_discount_rounds_half_up_to_cent():
    # 1 x 0.10 at 25% = 0.025 -> 0.03; at 24% = 0.024 -> 0.02
    _, discount, _, _ = invoice_amounts(
        np.array([1, 1]), np.array([10, 10]), np.array([2500, 2400]), np.array([0, 0])
    )
    assert discount.tolist() == [3, 2]


def test_partial_returns_reverse_exactly_the_original_discount():
    # Invoice: 10 units, discount 2.49. Returned in two parts: 3 then 7.
    gross, discount, net, cost = credit_note_amounts(
        orig_quantity=np.array([10, 10]),
        orig_discount=np.array([249, 249]),
        returned_before=np.array([0, 3]),
        return_quantity=np.array([3, 7]),
        unit_price=np.array([199, 199]),
        unit_cost=np.array([120, 120]),
    )
    assert gross.tolist() == [-597, -1393]
    assert discount.tolist() == [-74, -175]
    assert discount.sum() == -249
    assert (net == gross - discount).all()
    assert cost.tolist() == [-360, -840]


def test_cents_text_round_trip():
    cents = [0, 5, -5, -150, 99, 123456789, -123456789]
    text = format_cents(cents)
    assert text.tolist() == ["0.00", "0.05", "-0.05", "-1.50", "0.99", "1234567.89", "-1234567.89"]
    assert parse_cents(pd.Series(text)).tolist() == cents


def test_parse_cents_accepts_empty_column():
    # A one-year range has no budget year, so the targets file is empty.
    assert parse_cents(pd.Series([], dtype=str)).tolist() == []
