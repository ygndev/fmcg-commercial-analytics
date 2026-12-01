"""Money rules for the source data.

All amounts are int64 euro cents. They are written to CSV as decimal strings
with exactly two decimals, so no floating-point rounding is involved.
"""

import numpy as np
import pandas as pd


def invoice_amounts(quantity, unit_price, discount_bps, unit_cost):
    """Return gross, discount, net and cost in cents for invoice lines.

    The discount is rounded half up to the cent. Inputs are int arrays; prices
    and costs are cents per unit, the discount is in basis points.
    """
    gross = quantity * unit_price
    discount = (gross * discount_bps + 5_000) // 10_000
    return gross, discount, gross - discount, quantity * unit_cost


def credit_note_amounts(
    orig_quantity, orig_discount, returned_before, return_quantity, unit_price, unit_cost
):
    """Return negative gross, discount, net and cost in cents for credit notes.

    The discount reversed so far is floor(orig_discount * returned / orig_quantity),
    so partial returns never reverse more discount than the invoice gave and a
    full return reverses it exactly. `returned_before` is the quantity already
    credited on earlier credit notes for the same invoice line.
    """
    reversed_after = orig_discount * (returned_before + return_quantity) // orig_quantity
    reversed_before = orig_discount * returned_before // orig_quantity
    gross = -return_quantity * unit_price
    discount = -(reversed_after - reversed_before)
    return gross, discount, gross - discount, -return_quantity * unit_cost


def format_cents(cents) -> pd.Series:
    """Format integer cents as '-12.34' strings."""
    cents = pd.Series(np.asarray(cents, dtype="int64"))
    sign = np.where(cents < 0, "-", "")
    absolute = cents.abs()
    whole = (absolute // 100).astype(str)
    frac = (absolute % 100).astype(str).str.zfill(2)
    return sign + whole + "." + frac


def parse_cents(text: pd.Series) -> pd.Series:
    """Parse '-12.34' strings back to integer cents. Expects exactly two decimals."""
    if text.empty:
        return text.astype("int64")
    is_negative = text.str.startswith("-")
    parts = text.str.lstrip("-").str.split(".", n=1, expand=True)
    cents = parts[0].astype("int64") * 100 + parts[1].astype("int64")
    return cents.where(~is_negative, -cents)
