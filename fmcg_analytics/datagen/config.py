from dataclasses import dataclass
from datetime import date


@dataclass(frozen=True)
class Config:
    seed: int = 42
    start: date = date(2023, 1, 1)
    end: date = date(2025, 12, 31)
    n_skus: int = 120
    n_customers: int = 60
    # Approximate; stockouts and returns move the actual count a little.
    invoice_lines: int = 250_000
