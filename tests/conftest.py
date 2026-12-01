from datetime import date

import pytest

from fmcg_analytics.datagen.checks import read_tables
from fmcg_analytics.datagen.config import Config
from fmcg_analytics.datagen.generate import generate

# 15 months so that one budget year has a full prior year.
SMALL = Config(seed=7, start=date(2023, 1, 1), end=date(2024, 3, 31),
               n_skus=15, n_customers=12, invoice_lines=3000)


@pytest.fixture(scope="session")
def small_run(tmp_path_factory):
    out = tmp_path_factory.mktemp("data")
    dirty, manifest = generate(SMALL, out)
    return {"cfg": SMALL, "out": out, "dirty": dirty, "manifest": manifest,
            "clean": read_tables(out / "evaluation" / "clean")}
