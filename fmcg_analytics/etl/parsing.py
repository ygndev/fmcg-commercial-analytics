"""Strict parsing of source text. Invalid values become a mask, never a guess."""

from datetime import date

import numpy as np
import pandas as pd

AMOUNT = r"-?\d{1,12}\.\d{2}"
INTEGER = r"-?\d{1,9}"  # fits PostgreSQL integer


def parse_cents(text: pd.Series) -> tuple[np.ndarray, np.ndarray]:
    """Return (cents as int64, is_valid) for amounts written like '-12.34'."""
    valid = text.str.fullmatch(AMOUNT).to_numpy(dtype=bool)
    cents = np.zeros(len(text), dtype=np.int64)
    cents[valid] = text[valid].str.replace(".", "", regex=False).astype("int64").to_numpy()
    return cents, valid


def parse_int(text: pd.Series) -> tuple[np.ndarray, np.ndarray]:
    valid = text.str.fullmatch(INTEGER).to_numpy(dtype=bool)
    values = np.zeros(len(text), dtype=np.int64)
    values[valid] = text[valid].astype("int64").to_numpy()
    return values, valid


def _to_date(value: str):
    if len(value) != 10 or value[4] != "-" or value[7] != "-":
        return np.datetime64("NaT", "D")
    try:
        return np.datetime64(date.fromisoformat(value), "D")
    except ValueError:  # impossible dates such as 2024-02-30
        return np.datetime64("NaT", "D")


def parse_date(text: pd.Series) -> np.ndarray:
    """Return datetime64[D] for 'YYYY-MM-DD' values and NaT otherwise.

    Day precision covers 9999-12-31, the open end of cost periods. Each
    distinct value is parsed once; extracts repeat the same dates many times.
    """
    distinct = pd.unique(text.to_numpy())
    lookup = pd.Series([_to_date(v) for v in distinct], index=distinct, dtype=object)
    return np.array(lookup.reindex(text.to_numpy()).to_numpy(), dtype="datetime64[D]")


def parse_month(text: pd.Series) -> np.ndarray:
    """Return the first day of the month for 'YYYY-MM' values, NaT otherwise."""
    return parse_date(text + "-01")


def format_cents(cents) -> pd.Series:
    cents = pd.Series(np.asarray(cents, dtype=np.int64))
    sign = np.where(cents < 0, "-", "")
    absolute = cents.abs()
    return sign + (absolute // 100).astype(str) + "." + (absolute % 100).astype(str).str.zfill(2)
