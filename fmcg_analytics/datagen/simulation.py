"""Day-by-day simulation of orders, deliveries, returns and warehouse stock.

Customers order on fixed weekdays. Deliveries are capped by the stock in the
customer's warehouse, so stockouts cut sales. Warehouses reorder twice a week
up to a level based on smoothed past orders; they do not build stock ahead of
promotions, and supplier disruptions delay deliveries.
"""

import numpy as np
import pandas as pd

from .config import Config
from .finance import credit_note_amounts, invoice_amounts
from .masters import CATEGORIES, CHANNELS, MARKETS

BASE_DAILY_UNITS = 30.0  # units per day for a size-1 customer and a weight-1 SKU
REVIEW_WEEKDAYS = (0, 3)  # replenishment orders on Monday and Thursday
REVIEW_GAP_DAYS = 3.5
FORECAST_ALPHA = 0.1  # exponential smoothing of daily ordered units
HORIZON_PAD = 90  # receipts can be scheduled this far past the end date

RETURN_REASONS = ("DAMAGED", "QUALITY", "OVERSTOCK", "WRONG_DELIVERY")
RETURN_REASON_P = (0.45, 0.15, 0.25, 0.15)
RESTOCK_REASONS = ("OVERSTOCK", "WRONG_DELIVERY")  # saleable, go back into stock


def plan_promotions(n_days: int, n_customers: int, rng) -> tuple[pd.DataFrame, np.ndarray]:
    """Customer x category promotions, about three per year, without overlaps.

    Returns the promotion table and a calendar (customer, category, day) holding
    the promotion row index or -1.
    """
    calendar = np.full((n_customers, len(CATEGORIES), n_days), -1, dtype=np.int32)
    rows = []
    for c in range(n_customers):
        for k in range(len(CATEGORIES)):
            for _ in range(rng.poisson(3 * n_days / 365.25)):
                length = int(rng.integers(7, 15))
                first = int(rng.integers(0, max(n_days - length, 1)))
                window = calendar[c, k, first:first + length]
                if (window >= 0).any():
                    continue
                window[:] = len(rows)
                rows.append((c, k, first, rng.uniform(1.4, 2.2), int(rng.integers(16, 41)) * 50))
    promotions = pd.DataFrame(
        rows, columns=["customer_idx", "category_idx", "first_day", "uplift", "extra_bps"]
    )
    promotions["promotion_code"] = [f"PR-{i + 1:05d}" for i in range(len(promotions))]
    return promotions, calendar


def allocate(available, group, priority, customer, requested, case_size):
    """Fill order lines from the stock of their (warehouse, SKU) group in whole cases.

    Within a group, lines are served by priority (tier A first), then customer.
    """
    order = np.lexsort((customer, priority, group))
    g, req, case = group[order], requested[order], case_size[order]
    cum_before = np.cumsum(req) - req
    starts = np.r_[True, g[1:] != g[:-1]]
    first = np.maximum.accumulate(np.where(starts, np.arange(len(g)), 0))
    room = available[order] - (cum_before - cum_before[first])
    filled = np.clip(room // case * case, 0, req)
    out = np.empty_like(filled)
    out[order] = filled
    return out


def _cost_by_day(standard_costs, products, days) -> np.ndarray:
    """Standard unit cost in cents per (day, SKU)."""
    sku_idx = pd.Series(np.arange(len(products)), index=products["sku_code"])
    cost = np.zeros((len(days), len(products)), dtype=np.int64)
    first_day = days[0].date()
    for r in standard_costs.itertuples():
        lo = max((r.valid_from - first_day).days, 0)
        hi = min((r.valid_to - first_day).days, len(days) - 1)
        cost[lo:hi + 1, sku_idx[r.sku_code]] = r.standard_unit_cost_cents
    return cost


def simulate(
    cfg: Config, products, customers, warehouses, assortment, list_prices, standard_costs,
    promotions, promo_calendar, rng,
):
    """Run the simulation. Returns (sales lines, inventory snapshots) with integer indices."""
    days = pd.date_range(cfg.start, cfg.end, freq="D")
    n_days, n_cust, n_sku, n_wh = len(days), len(customers), len(products), len(warehouses)
    weekday = days.day_of_week.to_numpy()
    month = days.month.to_numpy() - 1
    month_idx = (days.year.to_numpy() - cfg.start.year) * 12 + month

    cat = products["category_idx"].to_numpy()
    case_size = products["units_per_case"].to_numpy(dtype=np.int64)
    pop = products["popularity"].to_numpy()
    launch = (pd.to_datetime(products["launch_date"]) - days[0]).dt.days.to_numpy()
    launch_day = np.maximum(launch, 0)

    c_mkt = customers["market_idx"].to_numpy()
    c_wh = customers["warehouse_idx"].to_numpy()
    c_return_rate = CHANNELS["return_rate"].to_numpy()[customers["channel_idx"].to_numpy()]
    orders_per_week = customers["orders_per_week"].to_numpy()
    tier_rank = customers["customer_tier"].map({"A": 0, "B": 1, "C": 2}).to_numpy()
    orders_on = np.zeros((n_cust, 7), dtype=bool)
    for c, weekdays in enumerate(customers["order_weekdays"]):
        orders_on[c, list(weekdays)] = True
    serves = np.zeros((n_wh, n_cust))
    serves[c_wh, np.arange(n_cust)] = 1.0
    stocked = (serves @ assortment) > 0

    # Expected calendar-daily units per (customer, SKU) before promotions and noise.
    season = np.array([c["season"] for c in CATEGORIES])[cat]
    log_growth = np.log1p(
        MARKETS["growth"].to_numpy()[:, None] + np.array([c["growth"] for c in CATEGORIES])[None, :]
    )
    growth_rate = log_growth[c_mkt][:, cat]
    level = (
        BASE_DAILY_UNITS
        * (customers["size"].to_numpy() * MARKETS["demand_factor"].to_numpy()[c_mkt])[:, None]
        * pop[None, :]
        * assortment
    )

    def expected_units(d):
        return level * season[:, month[d]][None, :] * np.exp(growth_rate * d / 365.25)

    # Customer-month noise so that customers do not move in lockstep.
    noise = rng.lognormal(0.0, 0.1, (n_cust, month_idx[-1] + 1))

    # Popular SKUs appear on more orders. Scale so the expected line count
    # matches cfg.invoice_lines.
    weight = np.sqrt(pop) / np.sqrt(pop).mean()
    candidates = 0.0
    for d in np.flatnonzero(weekday < 5):
        candidates += (assortment[orders_on[:, weekday[d]]] @ (weight * (launch_day <= d))).sum()
    p_line = np.minimum(cfg.invoice_lines / candidates * weight, 1.0)

    uplift = np.append(promotions["uplift"].to_numpy(), 1.0)  # index -1 = no promotion

    # Replenishment policy and supplier disruptions.
    lead = rng.integers(3, 8, (n_wh, n_sku))
    safety = rng.uniform(4, 9, (n_wh, n_sku))
    horizon = n_days + HORIZON_PAD
    blocked = np.zeros((n_sku, horizon), dtype=bool)
    for s in range(n_sku):
        for _ in range(rng.poisson(0.35 * n_days / 365.25)):
            first = int(rng.integers(0, n_days))
            blocked[s, first:first + int(rng.integers(7, 29))] = True
    next_open = np.empty((n_sku, horizon), dtype=np.int64)
    next_open[:, -1] = horizon - 1
    for d in range(horizon - 2, -1, -1):
        next_open[:, d] = np.where(blocked[:, d], next_open[:, d + 1], d)

    def round_to_cases(units):
        return (np.ceil(units / case_size) * case_size).astype(np.int64)

    forecast = serves @ expected_units(0)
    stock = round_to_cases(forecast * (lead + REVIEW_GAP_DAYS + safety)) * (
        stocked & (launch <= 0)[None, :]
    )
    on_order = np.zeros((n_wh, n_sku), dtype=np.int64)
    receipts = np.zeros((horizon, n_wh, n_sku), dtype=np.int64)
    restocks = np.zeros((n_days, n_wh, n_sku), dtype=np.int64)

    line_parts, snapshot_parts, returns = [], [], []
    n_lines = 0
    for d in range(n_days):
        opening = stock.copy()
        received = receipts[d].copy()
        on_order -= receipts[d]
        launching = (launch == d) & (d > 0)
        if launching.any():
            forecast[:, launching] = (serves @ expected_units(d))[:, launching]
            # First fill of a new SKU.
            received += round_to_cases(forecast * (lead + REVIEW_GAP_DAYS + safety)) * (
                stocked & launching[None, :]
            )
        stock += received + restocks[d]

        demand = np.zeros((n_wh, n_sku))
        shipped = np.zeros((n_wh, n_sku), dtype=np.int64)
        if weekday[d] < 5:
            active = orders_on[:, weekday[d]][:, None] & assortment & (launch_day <= d)[None, :]
            ci, si = np.nonzero(active & (rng.uniform(size=active.shape) < p_line[None, :]))
            promo = promo_calendar[ci, cat[si], d]
            # Each order covers the days until the customer's next order.
            mean_cases = (
                expected_units(d)[ci, si] * uplift[promo] * noise[ci, month_idx[d]]
                * 7 / orders_per_week[ci] / p_line[si] / case_size[si]
            )
            cases = 1 + rng.poisson(np.maximum(mean_cases * rng.gamma(4.0, 0.25, len(ci)) - 1, 0))
            requested = cases * case_size[si]
            wh = c_wh[ci]
            np.add.at(demand, (wh, si), requested)
            qty = allocate(stock[wh, si], wh * n_sku + si, tier_rank[ci], ci, requested, case_size[si])
            ok = qty > 0
            ci, si, wh, qty, promo = ci[ok], si[ok], wh[ok], qty[ok], promo[ok]
            np.add.at(shipped, (wh, si), qty)
            ids = n_lines + np.arange(len(ci))
            n_lines += len(ci)
            line_parts.append(np.column_stack([ids, np.full(len(ci), d), ci, si, wh, qty, promo]))

            for i in np.flatnonzero(rng.uniform(size=len(ci)) < c_return_rate[ci]):
                case = case_size[si[i]]
                day = d + int(rng.integers(3, 46))
                remaining = qty[i]
                share = rng.uniform(0.02, 0.4)
                # Up to two returns per line; the second is less common.
                for k in range(2):
                    if k == 1 and (rng.uniform() >= 0.1 or remaining == 0):
                        break
                    reason = RETURN_REASONS[rng.choice(len(RETURN_REASONS), p=RETURN_REASON_P)]
                    if reason in RESTOCK_REASONS:
                        # Only unopened whole cases go back into stock. Loose
                        # units could never ship again, since orders ship in cases.
                        if remaining < case:
                            break
                        rq = max(1, int(remaining // case * share)) * case
                    else:
                        rq = max(1, int(remaining * share))
                    returns.append((ids[i], day, rq, reason))
                    if reason in RESTOCK_REASONS and day < n_days:
                        restocks[day, wh[i], si[i]] += rq
                    remaining -= rq
                    day += int(rng.integers(5, 31))
                    share = rng.uniform(0.1, 1.0)

        stock -= shipped
        forecast = (1 - FORECAST_ALPHA) * forecast + FORECAST_ALPHA * demand

        if weekday[d] in REVIEW_WEEKDAYS:
            launched = stocked & (launch_day <= d)[None, :]
            order_qty = round_to_cases(
                np.maximum(forecast * (lead + REVIEW_GAP_DAYS + safety) - stock - on_order, 0)
            ) * launched
            wi, si = np.nonzero(order_qty)
            delay = rng.poisson(0.5, len(wi))
            arrive = next_open[si, np.minimum(d + lead[wi, si] + delay, horizon - 1)]
            np.add.at(receipts, (arrive, wi, si), order_qty[wi, si])
            on_order += order_qty

        cells = stocked & (launch_day <= d)[None, :]
        wi, si = np.nonzero(cells)
        snapshot_parts.append(np.column_stack([
            np.full(len(wi), d), wi, si, opening[cells], received[cells],
            restocks[d][cells], shipped[cells], stock[cells],
        ]))

    invoices = pd.DataFrame(
        np.concatenate(line_parts),
        columns=["line_id", "day", "customer_idx", "sku_idx", "warehouse_idx", "quantity", "promo_idx"],
    )
    returns = pd.DataFrame(returns, columns=["line_id", "day", "quantity", "return_reason"]).astype(
        {"line_id": "int64", "day": "int64", "quantity": "int64", "return_reason": str}
    )
    returns = returns[returns["day"] < n_days]
    snapshots = pd.DataFrame(
        np.concatenate(snapshot_parts),
        columns=["day", "warehouse_idx", "sku_idx", "opening_qty", "received_qty",
                 "returned_qty", "shipped_qty", "closing_qty"],
    )
    cost = _cost_by_day(standard_costs, products, days)
    sales = _price_lines(cfg, invoices, returns, customers, promotions, list_prices, cost, days)
    return sales, snapshots


def _price_lines(cfg, invoices, returns, customers, promotions, list_prices, cost, days):
    """Add list price, discount, cost and amounts (cents) to invoice and credit note lines."""
    inv = invoices.copy()
    year = days.year.to_numpy()[inv["day"]] - cfg.start.year
    inv["unit_price"] = list_prices[year, inv["sku_idx"]]
    extra_bps = np.append(promotions["extra_bps"].to_numpy(), 0)
    discount_bps = customers["discount_bps"].to_numpy()[inv["customer_idx"]] + extra_bps[inv["promo_idx"]]
    inv["unit_cost"] = cost[inv["day"], inv["sku_idx"]]
    inv["gross"], inv["discount"], inv["net"], inv["cost"] = invoice_amounts(
        inv["quantity"].to_numpy(), inv["unit_price"].to_numpy(), discount_bps, inv["unit_cost"].to_numpy()
    )
    inv["document_type"] = "INV"
    inv["original_line_id"] = -1
    inv["return_reason"] = ""

    crn = returns.sort_values(["line_id", "day"], kind="stable").merge(
        inv.drop(columns=["day", "quantity", "return_reason"]), on="line_id", how="left",
        validate="many_to_one",
    )
    orig_qty = inv["quantity"].to_numpy()[crn["line_id"]]
    returned_before = crn.groupby("line_id")["quantity"].cumsum() - crn["quantity"]
    crn["gross"], crn["discount"], crn["net"], crn["cost"] = credit_note_amounts(
        orig_qty, crn["discount"].to_numpy(), returned_before.to_numpy(), crn["quantity"].to_numpy(),
        crn["unit_price"].to_numpy(), crn["unit_cost"].to_numpy(),
    )
    crn["quantity"] = -crn["quantity"]
    crn["document_type"] = "CRN"
    crn["original_line_id"] = crn["line_id"]
    crn["promo_idx"] = -1
    crn["line_id"] = -1
    return pd.concat([inv, crn], ignore_index=True)
