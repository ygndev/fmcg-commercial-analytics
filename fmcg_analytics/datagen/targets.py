"""Monthly budget built the way a planning team would: from prior-year actuals.

The target for month M of year Y uses only the actuals of the same month in
year Y-1, a planned volume growth, a planned price increase and noise for
negotiation outcomes. Year Y actuals are never read, so targets for a year do
not change when that year's sales change.
"""

import numpy as np
import pandas as pd

PLANNED_PRICE_INCREASE = 0.03
CATEGORY_VOLUME_PLAN = {"SNK": 0.02, "BEV": 0.015, "HOT": 0.03, "PER": 0.025, "HOM": 0.01}
MARKET_AMBITION = {"DE": 0.01, "FR": 0.02, "IT": 0.015, "ES": 0.04, "NL": 0.03, "BE": 0.02}
KEYS = ["market_code", "channel_code", "category_code"]


def build_targets(actuals: pd.DataFrame, start, end, seed: int) -> pd.DataFrame:
    """Return targets with target_month (Timestamp), keys, net revenue cents and units.

    `actuals` has one row per sales line with document_date, the three key
    columns, net_cents and quantity (credit notes negative). Only months fully
    inside [start, end] count as prior-year actuals.
    """
    month = actuals["document_date"].dt.to_period("M")
    complete = pd.period_range(start, end, freq="M")
    complete = complete[(complete.start_time >= pd.Timestamp(start))
                        & (complete.end_time.normalize() <= pd.Timestamp(end))]
    prior = (
        actuals.assign(month=month)[month.isin(complete)]
        .groupby(["month", *KEYS], as_index=False)[["net_cents", "quantity"]].sum()
    )
    prior = prior[(prior["net_cents"] > 0) & (prior["quantity"] > 0)]
    prior["target_month"] = prior["month"] + 12
    prior = prior[prior["target_month"].dt.year <= end.year]

    parts = []
    for year, cells in prior.groupby(prior["target_month"].dt.year):
        # One stream per budget year, so a year's targets depend only on its prior year.
        rng = np.random.default_rng([seed, year])
        cells = cells.sort_values(["target_month", *KEYS]).reset_index(drop=True)
        plan = cells[KEYS].drop_duplicates().reset_index(drop=True)
        plan["growth"] = (
            plan["category_code"].map(CATEGORY_VOLUME_PLAN)
            + plan["market_code"].map(MARKET_AMBITION)
            + rng.normal(0, 0.02, len(plan))
        )
        cells = cells.merge(plan, on=KEYS, how="left")
        month_noise = rng.normal(0, 0.03, len(cells))
        price_noise = rng.normal(0, 0.01, len(cells))
        volume = cells["quantity"] * (1 + cells["growth"]) * (1 + month_noise)
        revenue = (
            cells["net_cents"] * (1 + cells["growth"]) * (1 + PLANNED_PRICE_INCREASE)
            * (1 + month_noise + price_noise)
        )
        parts.append(pd.DataFrame({
            "target_month": cells["target_month"].dt.to_timestamp(),
            **{k: cells[k] for k in KEYS},
            # Budgets are set in whole euros.
            "target_net_cents": (np.rint(revenue / 100) * 100).astype("int64"),
            "target_quantity": np.rint(volume).astype("int64"),
        }))
    if not parts:  # data range has no complete prior year
        return pd.DataFrame({
            "target_month": pd.Series(dtype="datetime64[ns]"),
            **{k: pd.Series(dtype=str) for k in KEYS},
            "target_net_cents": pd.Series(dtype="int64"),
            "target_quantity": pd.Series(dtype="int64"),
        })
    return pd.concat(parts, ignore_index=True)
