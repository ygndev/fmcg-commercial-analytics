"""Master data: markets, channels, categories, products, customers, warehouses.

Each builder returns a DataFrame with the source columns plus a few internal
columns (demand factors, sizes, indices) used by the simulation. The source
file writer selects only the source columns.
"""

from datetime import date, timedelta

import numpy as np
import pandas as pd

from .config import Config

# demand_factor scales all customer demand in the market; growth is yearly.
MARKETS = pd.DataFrame(
    [
        ("DE", "Germany", "Central", 1.00, 0.005),
        ("FR", "France", "Western", 0.85, 0.010),
        ("IT", "Italy", "Southern", 0.70, 0.000),
        ("ES", "Spain", "Southern", 0.60, 0.025),
        ("NL", "Netherlands", "Benelux", 0.45, 0.015),
        ("BE", "Belgium", "Benelux", 0.35, 0.010),
    ],
    columns=["market_code", "market_name", "region", "demand_factor", "growth"],
)
MARKETS["currency_code"] = "EUR"

WAREHOUSE_CITIES = {
    "DE": ("Hamburg", "Munich"),
    "FR": ("Lille", "Lyon"),
    "IT": ("Milan", "Bologna"),
    "ES": ("Madrid", "Valencia"),
    "NL": ("Tilburg", "Venlo"),
    "BE": ("Antwerp", "Liege"),
}

# discount_bps: contractual on-invoice discount; assortment: share of the
# market range a customer lists; size: relative volume per listed SKU.
CHANNELS = pd.DataFrame(
    [
        ("HSM", "Hypermarkets and Supermarkets", "Supermarket", 1200, 0.80, 1.00, 0.012),
        ("DISC", "Discounters", "Discount", 1700, 0.30, 1.60, 0.008),
        ("CONV", "Convenience", "Convenience", 400, 0.25, 0.20, 0.010),
        ("ECOM", "E-commerce", "Online", 800, 0.60, 0.35, 0.035),
    ],
    columns=[
        "channel_code", "channel_name", "label", "discount_bps",
        "assortment", "size", "return_rate",
    ],
)
# Customer channel mix within a market: 2 of every 5 customers are supermarkets.
CHANNEL_CYCLE = ("HSM", "DISC", "CONV", "ECOM", "HSM")

CATEGORIES = [
    {
        "code": "SNK", "name": "Salty Snacks", "price": (1.20, 3.50), "growth": 0.010,
        "brands": ("Alpha", "Beta", "Gamma"), "packs": ("75 g", "150 g", "200 g"),
        "units_per_case": (12, 16, 24),
        "variants": ("Paprika Crisps", "Salted Crisps", "Sour Cream Crisps", "Tortilla Chips",
                     "Pretzel Sticks", "Salted Peanuts", "Popcorn", "Cheese Puffs"),
        # Summer events and the December holidays.
        "season": (0.90, 0.90, 0.95, 1.00, 1.00, 1.10, 1.15, 1.10, 0.95, 0.95, 1.00, 1.30),
    },
    {
        "code": "BEV", "name": "Soft Drinks", "price": (0.80, 2.50), "growth": 0.000,
        "brands": ("Delta", "Epsilon", "Zeta"), "packs": ("330 ml", "500 ml", "1.5 l"),
        "units_per_case": (6, 12, 24),
        "variants": ("Cola", "Cola Zero", "Lemon Soda", "Orange Soda", "Iced Tea Peach",
                     "Iced Tea Lemon", "Sparkling Water", "Energy Drink"),
        "season": (0.75, 0.75, 0.85, 0.95, 1.05, 1.25, 1.40, 1.35, 1.05, 0.90, 0.85, 0.95),
    },
    {
        "code": "HOT", "name": "Coffee and Tea", "price": (2.50, 8.00), "growth": 0.020,
        "brands": ("Eta", "Theta", "Iota"), "packs": ("100 g", "250 g", "500 g"),
        "units_per_case": (6, 12),
        "variants": ("Ground Coffee Classic", "Ground Coffee Intense", "Coffee Beans",
                     "Instant Coffee", "Black Tea", "Green Tea", "Herbal Tea", "Coffee Pods"),
        "season": (1.20, 1.15, 1.05, 0.95, 0.85, 0.80, 0.75, 0.80, 0.95, 1.05, 1.15, 1.30),
    },
    {
        "code": "PER", "name": "Personal Care", "price": (2.00, 6.00), "growth": 0.015,
        "brands": ("Kappa", "Lambda", "Sigma"), "packs": ("50 ml", "250 ml", "400 ml"),
        "units_per_case": (6, 12),
        "variants": ("Shower Gel", "Shampoo", "Conditioner", "Deodorant Spray", "Hand Soap",
                     "Toothpaste", "Body Lotion", "Sun Cream"),
        "season": (0.95, 0.95, 1.00, 1.00, 1.05, 1.15, 1.20, 1.10, 0.95, 0.90, 0.90, 0.95),
    },
    {
        "code": "HOM", "name": "Household Care", "price": (1.80, 7.00), "growth": 0.000,
        "brands": ("Rho", "Tau", "Phi"), "packs": ("500 ml", "1 l", "30 pcs"),
        "units_per_case": (6, 8, 12),
        "variants": ("Dishwasher Tablets", "Washing-up Liquid", "Laundry Gel",
                     "Fabric Softener", "Bathroom Cleaner", "Kitchen Spray",
                     "Floor Cleaner", "Bin Bags"),
        # Spring cleaning.
        "season": (0.95, 0.95, 1.15, 1.20, 1.05, 0.95, 0.90, 0.90, 1.00, 1.00, 0.95, 1.00),
    },
]

MARKET_RANGE_SHARE = 0.8  # share of SKUs sold in a given market
LAUNCH_SHARE = 0.1  # share of SKUs launched during the data period


def build_categories() -> pd.DataFrame:
    return pd.DataFrame(
        {"category_code": [c["code"] for c in CATEGORIES],
         "category_name": [c["name"] for c in CATEGORIES]}
    )


def build_warehouses() -> pd.DataFrame:
    rows = []
    for m, market in enumerate(MARKETS["market_code"]):
        for k, city in enumerate(WAREHOUSE_CITIES[market]):
            rows.append((f"WH-{market}{k + 1:02d}", f"{city} Distribution Centre", city, market, m))
    return pd.DataFrame(
        rows, columns=["warehouse_code", "warehouse_name", "city", "market_code", "market_idx"]
    )


def build_products(cfg: Config, rng: np.random.Generator) -> pd.DataFrame:
    """Products with base list price (cents, first year) and a demand weight."""
    counts = np.full(len(CATEGORIES), cfg.n_skus // len(CATEGORIES))
    counts[: cfg.n_skus % len(CATEGORIES)] += 1
    n_days = (cfg.end - cfg.start).days + 1

    rows = []
    for ci, cat in enumerate(CATEGORIES):
        combos = [(b, v, p) for b in cat["brands"] for v in cat["variants"] for p in range(3)]
        for k in np.sort(rng.choice(len(combos), size=counts[ci], replace=False)):
            brand, variant, pack_idx = combos[k]
            low, high = cat["price"]
            # Bigger packs cost more.
            price = low + (high - low) * (pack_idx + rng.uniform()) / 3
            popularity = rng.lognormal(0.0, 0.7)
            if n_days > 240 and rng.uniform() < LAUNCH_SHARE:
                launch = cfg.start + timedelta(days=int(rng.integers(90, n_days - 120)))
                popularity *= 0.5  # new SKUs start small
            else:
                launch = date(2015, 1, 1) + timedelta(days=int(rng.integers(0, 2900)))
                launch = min(launch, cfg.start - timedelta(days=1))
            rows.append({
                "product_name": f"{brand} {variant} {cat['packs'][pack_idx]}",
                "brand_name": brand,
                "category_code": cat["code"],
                "pack_size": cat["packs"][pack_idx],
                "units_per_case": int(rng.choice(cat["units_per_case"])),
                "launch_date": launch,
                "category_idx": ci,
                "base_price_cents": int(round(price * 100)),
                "cost_ratio": rng.uniform(0.45, 0.65),
                "popularity": popularity,
            })
    products = pd.DataFrame(rows)
    products.insert(0, "sku_code", [f"SKU-{100001 + i}" for i in range(len(products))])
    return products


def build_list_prices(cfg: Config, products: pd.DataFrame, rng) -> np.ndarray:
    """List price in cents per (year index, SKU). Prices change on 1 January."""
    n_years = cfg.end.year - cfg.start.year + 1
    prices = np.empty((n_years, len(products)), dtype="int64")
    current = products["base_price_cents"].to_numpy(dtype="float64")
    for y in range(n_years):
        if y > 0:
            current = current * (1 + np.clip(rng.normal(0.03, 0.01, len(current)), 0.0, 0.06))
        prices[y] = np.rint(current)
    return prices


def build_standard_costs(cfg: Config, products: pd.DataFrame, rng) -> pd.DataFrame:
    """Effective-dated standard unit cost per SKU, revalued on the 1st of a month."""
    month_starts = pd.date_range(cfg.start, cfg.end, freq="MS").date
    rows = []
    for p in products.itertuples():
        valid_from = max(p.launch_date, cfg.start)
        cost = p.base_price_cents * p.cost_ratio
        candidates = [d for d in month_starts if d > valid_from + timedelta(days=60)]
        n_changes = min(int(rng.poisson(1.5)), 3, len(candidates))
        changes = sorted(rng.choice(len(candidates), size=n_changes, replace=False))
        starts = [valid_from] + [candidates[i] for i in changes]
        for k, start in enumerate(starts):
            if k > 0:
                cost *= 1 + float(np.clip(rng.normal(0.03, 0.03), -0.05, 0.10))
            end = starts[k + 1] - timedelta(days=1) if k + 1 < len(starts) else date(9999, 12, 31)
            rows.append((p.sku_code, start, end, int(round(cost))))
    return pd.DataFrame(
        rows, columns=["sku_code", "valid_from", "valid_to", "standard_unit_cost_cents"]
    )


def build_customers(cfg: Config, warehouses: pd.DataFrame, rng) -> pd.DataFrame:
    """Retail accounts spread round-robin over markets, each served by one warehouse."""
    channels = CHANNELS.set_index("channel_code")
    rows = []
    for i in range(cfg.n_customers):
        m, k = i % len(MARKETS), i // len(MARKETS)
        market = MARKETS.loc[m, "market_code"]
        channel = CHANNEL_CYCLE[k % len(CHANNEL_CYCLE)]
        wh = warehouses.index[warehouses["market_code"] == market][k % 2]
        offset = int(round(rng.normal(0, 150) / 10)) * 10
        rows.append({
            "customer_code": f"C{10001 + i}",
            "customer_name": f"{channels.loc[channel, 'label']} Retailer {market}-{k + 1:02d}",
            "market_code": market,
            "channel_code": channel,
            "warehouse_code": warehouses.loc[wh, "warehouse_code"],
            "market_idx": m,
            "channel_idx": CHANNELS.index[CHANNELS["channel_code"] == channel][0],
            "warehouse_idx": wh,
            "size": channels.loc[channel, "size"] * rng.lognormal(0.0, 0.6),
            "discount_bps": int(np.clip(channels.loc[channel, "discount_bps"] + offset, 0, 3000)),
        })
    customers = pd.DataFrame(rows)
    rank = customers["size"].rank(ascending=False, method="first") / len(customers)
    customers["customer_tier"] = np.select([rank <= 0.2, rank <= 0.6], ["A", "B"], "C")
    customers["orders_per_week"] = customers["customer_tier"].map({"A": 5, "B": 3, "C": 2})
    # Monday = 0; deliveries on working days only.
    customers["order_weekdays"] = [
        tuple(sorted(rng.choice(5, size=n, replace=False))) for n in customers["orders_per_week"]
    ]
    return customers


def build_market_range(cfg: Config, n_skus: int, rng) -> np.ndarray:
    """Bool (market, SKU): which SKUs are sold in which market."""
    ranged = rng.uniform(size=(len(MARKETS), n_skus)) < MARKET_RANGE_SHARE
    for s in np.flatnonzero(~ranged.any(axis=0)):
        ranged[rng.integers(len(MARKETS)), s] = True
    return ranged


def build_assortment(customers: pd.DataFrame, market_range: np.ndarray, rng) -> np.ndarray:
    """Bool (customer, SKU): SKUs each customer lists, drawn from its market range."""
    share = CHANNELS["assortment"].to_numpy()[customers["channel_idx"].to_numpy()]
    ranged = market_range[customers["market_idx"].to_numpy()]
    listed = ranged & (rng.uniform(size=ranged.shape) < share[:, None])
    for c in np.flatnonzero(~listed.any(axis=1)):
        listed[c, rng.choice(np.flatnonzero(ranged[c]))] = True
    return listed
