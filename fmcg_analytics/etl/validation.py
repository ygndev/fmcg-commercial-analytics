"""Row validation of the source extract.

Every check adds issues; nothing is repaired. A row is rejected when it has
at least one blocking issue, marked duplicate when it is an exact copy of an
earlier row, and accepted otherwise (possibly with warnings). Each validate_*
function returns the input frame with a `disposition` column plus parsed
columns the loader needs, and a frame of issues.
"""

import numpy as np
import pandas as pd

from .parsing import parse_cents, parse_date, parse_int, parse_month

ISSUE_COLUMNS = ["source_row_number", "rule_code", "column_name", "raw_value", "is_blocking"]

# Source system code formats. A code that does not match is malformed and
# rejects the row; a well-formed code missing from master data is unknown.
CUSTOMER_CODE = r"C\d{5}"
SKU_CODE = r"SKU-\d{6}"
WAREHOUSE_CODE = r"WH-[A-Z]{2}\d{2}"
DOCUMENT_NUMBER = r"(INV|CRN)-\d{4}-\d{6}"
INVOICE_NUMBER = r"INV-\d{4}-\d{6}"

RETURN_REASONS = ["DAMAGED", "QUALITY", "OVERSTOCK", "WRONG_DELIVERY"]
UNKNOWN_REFERENCE_RULES = ["unknown_customer", "unknown_product", "unknown_warehouse"]
SALES_KEY = ["document_number", "line_number"]
SNAPSHOT_KEY = ["snapshot_date", "warehouse_code", "sku_code"]
TARGET_KEY = ["target_month", "market_code", "channel_code", "category_code"]


def _source_columns(df: pd.DataFrame) -> list[str]:
    return [c for c in df.columns if c != "source_row_number"]


def _issues(df, mask, rule, column=None, blocking=True, raw=None) -> pd.DataFrame:
    picked = df.loc[mask]
    if raw is not None:
        raw_value = np.asarray(raw)[np.asarray(mask)]
    elif column is not None:
        raw_value = picked[column].to_numpy()
    else:
        raw_value = None
    return pd.DataFrame({
        "source_row_number": picked["source_row_number"].to_numpy(),
        "rule_code": rule,
        "column_name": column,
        "raw_value": raw_value,
        "is_blocking": blocking,
    }, columns=ISSUE_COLUMNS)


def _join_key(df, key) -> pd.Series:
    joined = df[key[0]]
    for column in key[1:]:
        joined = joined + "|" + df[column]
    return joined


def _duplicates(df, key, issues) -> np.ndarray:
    """Flag exact copies and conflicting rows; return the exact-copy mask.

    An exact copy repeats every source column of an earlier row: the earliest
    row is kept and later copies are dropped. Rows that share a key but differ
    in any column are all rejected, because there is no rule to pick the
    right one.
    """
    key_text = _join_key(df, key)
    has_key = (df[key] != "").all(axis=1).to_numpy()
    exact = df.duplicated(subset=_source_columns(df), keep="first").to_numpy() & has_key
    distinct = has_key & ~exact
    clashing = key_text[distinct][key_text[distinct].duplicated(keep=False)]
    conflict = key_text.isin(set(clashing)).to_numpy() & has_key
    exact &= ~conflict
    issues.append(_issues(df, exact, "duplicate_row", blocking=False, raw=key_text))
    issues.append(_issues(df, conflict, "conflicting_duplicate_key", raw=key_text))
    return exact


def _missing(df, columns, issues, live) -> np.ndarray:
    missing_any = np.zeros(len(df), dtype=bool)
    for column in columns:
        missing = live & (df[column] == "").to_numpy()
        issues.append(_issues(df, missing, "missing_value", column))
        missing_any |= missing
    return missing_any


def _references(df, column, known, rule, issues, live, blocking=True) -> np.ndarray:
    unknown = live & (df[column] != "").to_numpy() & ~df[column].isin(known).to_numpy()
    issues.append(_issues(df, unknown, rule, column, blocking))
    return unknown


def _finish(df, issues, exact) -> tuple[pd.DataFrame, pd.DataFrame]:
    issues = pd.concat(issues, ignore_index=True)
    blocked = df["source_row_number"].isin(
        issues.loc[issues["is_blocking"], "source_row_number"]
    ).to_numpy()
    df = df.assign(disposition=np.select([exact, blocked], ["duplicate", "rejected"], "accepted"))
    return df, issues.sort_values(["source_row_number", "rule_code"], kind="stable")


def _blocked(df, issues) -> np.ndarray:
    found = pd.concat(issues, ignore_index=True)
    return df["source_row_number"].isin(
        found.loc[found["is_blocking"], "source_row_number"]
    ).to_numpy()


def _master(df, key, refs=()):
    """Checks shared by master files: duplicates, all columns mandatory, references."""
    issues = []
    exact = _duplicates(df, [key], issues)
    live = ~exact
    _missing(df, _source_columns(df), issues, live)
    for column, known, rule in refs:
        _references(df, column, known, rule, issues, live)
    return issues, exact, live


def _accepted(checked) -> pd.DataFrame:
    return checked[checked["disposition"] == "accepted"]


def validate_masters(frames: dict[str, pd.DataFrame]):
    """Validate master files in dependency order.

    Returns (results per file, lookups of accepted master data). A child row
    whose parent was rejected is rejected as well.
    """
    results = {}

    def done(name, df, issues, exact):
        results[name] = _finish(df, issues, exact)
        return _accepted(results[name][0])

    df = frames["categories.csv"]
    issues, exact, _ = _master(df, "category_code")
    categories = done("categories.csv", df, issues, exact)

    df = frames["channels.csv"]
    issues, exact, _ = _master(df, "channel_code")
    channels = done("channels.csv", df, issues, exact)

    df = frames["markets.csv"]
    issues, exact, live = _master(df, "market_code")
    bad = live & (df["currency_code"] != "").to_numpy() & (df["currency_code"] != "EUR").to_numpy()
    issues.append(_issues(df, bad, "invalid_currency", "currency_code"))
    markets = done("markets.csv", df, issues, exact)

    df = frames["warehouses.csv"]
    issues, exact, _ = _master(df, "warehouse_code", [
        ("market_code", markets["market_code"], "unknown_market"),
    ])
    warehouses = done("warehouses.csv", df, issues, exact)

    df = frames["products.csv"]
    issues, exact, live = _master(df, "sku_code", [
        ("category_code", categories["category_code"], "unknown_category"),
    ])
    units, ok = parse_int(df["units_per_case"])
    bad = live & (df["units_per_case"] != "").to_numpy() & (~ok | (units <= 0))
    issues.append(_issues(df, bad, "invalid_number", "units_per_case"))
    bad = live & (df["launch_date"] != "").to_numpy() & np.isnat(parse_date(df["launch_date"]))
    issues.append(_issues(df, bad, "invalid_date", "launch_date"))
    products = done("products.csv", df, issues, exact)

    df = frames["customers.csv"]
    issues, exact, live = _master(df, "customer_code", [
        ("market_code", markets["market_code"], "unknown_market"),
        ("channel_code", channels["channel_code"], "unknown_channel"),
        ("warehouse_code", warehouses["warehouse_code"], "unknown_warehouse"),
    ])
    bad = live & (df["customer_tier"] != "").to_numpy() & ~df["customer_tier"].isin(["A", "B", "C"]).to_numpy()
    issues.append(_issues(df, bad, "invalid_value", "customer_tier"))
    supplied = df["warehouse_code"].map(warehouses.set_index("warehouse_code")["market_code"])
    bad = live & supplied.notna().to_numpy() & (supplied != df["market_code"]).to_numpy()
    issues.append(_issues(df, bad, "warehouse_market_mismatch", "warehouse_code"))
    customers = done("customers.csv", df, issues, exact)

    df = frames["standard_costs.csv"]
    issues, exact = _cost_history(df, products["sku_code"])
    costs = done("standard_costs.csv", df, issues, exact)

    lookups = {
        "markets": markets,
        "channels": channels,
        "categories": categories,
        "warehouses": warehouses,
        "products": products,
        "customers": customers,
        "costs": costs,
    }
    return results, lookups


def _cost_history(df, known_skus):
    issues = []
    exact = _duplicates(df, ["sku_code", "valid_from"], issues)
    live = ~exact
    _missing(df, _source_columns(df), issues, live)
    _references(df, "sku_code", known_skus, "unknown_product", issues, live)
    valid_from = parse_date(df["valid_from"])
    valid_to = parse_date(df["valid_to"])
    for column, parsed in [("valid_from", valid_from), ("valid_to", valid_to)]:
        bad = live & (df[column] != "").to_numpy() & np.isnat(parsed)
        issues.append(_issues(df, bad, "invalid_date", column))
    dated = live & ~np.isnat(valid_from) & ~np.isnat(valid_to)
    issues.append(_issues(df, dated & (valid_to < valid_from), "invalid_period", "valid_to"))
    cents, ok = parse_cents(df["standard_unit_cost"])
    filled = (df["standard_unit_cost"] != "").to_numpy()
    issues.append(_issues(df, live & filled & ~ok, "invalid_amount", "standard_unit_cost"))
    issues.append(_issues(df, live & ok & (cents < 0), "negative_amount", "standard_unit_cost"))

    # Overlapping periods of one SKU: all rows involved are rejected.
    candidate = dated & (valid_to >= valid_from) & ~_blocked(df, issues)
    periods = pd.DataFrame({
        "sku": df["sku_code"].to_numpy()[candidate],
        "start": valid_from[candidate],
        "end": valid_to[candidate],
        "row": np.flatnonzero(candidate),
    }).sort_values(["sku", "start"], kind="stable")
    same_sku = periods["sku"].eq(periods["sku"].shift())
    overlaps_previous = same_sku & (periods["start"] <= periods["end"].shift())
    involved = overlaps_previous | overlaps_previous.shift(-1, fill_value=False)
    overlap = np.zeros(len(df), dtype=bool)
    overlap[periods.loc[involved, "row"].to_numpy()] = True
    issues.append(_issues(df, overlap, "overlapping_cost_period", "valid_from"))
    return issues, exact


def cost_lookup(costs: pd.DataFrame) -> pd.DataFrame:
    """Accepted cost periods as (sku, valid_from, valid_to, cents), sorted for lookups."""
    cents, _ = parse_cents(costs["standard_unit_cost"])
    return pd.DataFrame({
        "sku": costs["sku_code"].to_numpy(),
        "valid_from": parse_date(costs["valid_from"]).astype("datetime64[s]"),
        "valid_to": parse_date(costs["valid_to"]).astype("datetime64[s]"),
        "cost_cents": cents,
    }).sort_values("valid_from", kind="stable")


def standard_cost_on(skus, dates, periods: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    """Cost in cents valid for each (sku, date), and whether a period covers it."""
    rows = pd.DataFrame({
        "sku": np.asarray(skus),
        "date": np.asarray(dates).astype("datetime64[s]"),
        "pos": np.arange(len(skus)),
    })
    known = rows.dropna(subset=["date"]).sort_values("date", kind="stable")
    matched = pd.merge_asof(known, periods, left_on="date", right_on="valid_from", by="sku")
    covered = matched["valid_to"].notna() & (matched["date"] <= matched["valid_to"])
    cost = np.zeros(len(rows), dtype=np.int64)
    found = np.zeros(len(rows), dtype=bool)
    pos = matched["pos"].to_numpy()
    found[pos] = covered.to_numpy()
    cost[pos[covered.to_numpy()]] = matched.loc[covered, "cost_cents"].to_numpy(dtype=np.int64)
    return cost, found


def validate_sales(df: pd.DataFrame, lookups, period) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Validate invoice and credit note lines.

    `period` is (first_day, last_day) of the extract as numpy datetime64[D].
    """
    issues = []
    exact = _duplicates(df, SALES_KEY, issues)
    live = ~exact
    doc_type = df["document_type"]
    is_inv = (doc_type == "INV").to_numpy()
    is_crn = (doc_type == "CRN").to_numpy()
    filled = {c: (df[c] != "").to_numpy() for c in _source_columns(df)}

    issues.append(_issues(df, live & filled["document_type"] & ~is_inv & ~is_crn,
                          "invalid_document_type", "document_type"))
    _missing(df, ["document_type", "document_number", "line_number", "document_date",
                  "customer_code", "sku_code", "warehouse_code", "quantity", "unit_list_price",
                  "gross_amount", "discount_amount", "net_amount", "unit_standard_cost",
                  "cost_amount", "currency_code"], issues, live)
    _missing(df, ["original_document_number", "original_line_number", "return_reason"],
             issues, live & is_crn)
    for column in ["original_document_number", "original_line_number", "return_reason",
                   "promotion_code"]:
        unexpected = live & filled[column] & (is_inv if column != "promotion_code" else is_crn)
        issues.append(_issues(df, unexpected, "unexpected_value", column))

    number_ok = df["document_number"].str.fullmatch(DOCUMENT_NUMBER).to_numpy()
    issues.append(_issues(df, live & filled["document_number"] & ~number_ok,
                          "malformed_code", "document_number"))
    prefix_differs = number_ok & (df["document_number"].str[:3] != doc_type).to_numpy() & (is_inv | is_crn)
    issues.append(_issues(df, live & prefix_differs, "document_type_mismatch", "document_number"))

    line, line_ok = parse_int(df["line_number"])
    issues.append(_issues(df, live & filled["line_number"] & (~line_ok | (line <= 0)),
                          "invalid_number", "line_number"))

    date = parse_date(df["document_date"])
    date_ok = ~np.isnat(date)
    issues.append(_issues(df, live & filled["document_date"] & ~date_ok, "invalid_date", "document_date"))
    outside = date_ok & ((date < period[0]) | (date > period[1]))
    issues.append(_issues(df, live & outside, "date_outside_period", "document_date"))

    customers = lookups["customers"].set_index("customer_code")
    known_customer = df["customer_code"].isin(customers.index).to_numpy()
    known_product = df["sku_code"].isin(lookups["products"]["sku_code"]).to_numpy()
    warehouse_market = lookups["warehouses"].set_index("warehouse_code")["market_code"]
    known_warehouse = df["warehouse_code"].isin(warehouse_market.index).to_numpy()
    for column, pattern, known, rule in [
        ("customer_code", CUSTOMER_CODE, known_customer, "unknown_customer"),
        ("sku_code", SKU_CODE, known_product, "unknown_product"),
        ("warehouse_code", WAREHOUSE_CODE, known_warehouse, "unknown_warehouse"),
    ]:
        well_formed = df[column].str.fullmatch(pattern).to_numpy()
        issues.append(_issues(df, live & filled[column] & ~well_formed, "malformed_code", column))
        # Well-formed but not in master data: loaded against the -1 member.
        issues.append(_issues(df, live & well_formed & ~known, rule, column, blocking=False))

    quantity, quantity_ok = parse_int(df["quantity"])
    issues.append(_issues(df, live & filled["quantity"] & ~quantity_ok, "invalid_number", "quantity"))
    wrong_sign = quantity_ok & ((is_inv & (quantity <= 0)) | (is_crn & (quantity >= 0)))
    issues.append(_issues(df, live & wrong_sign, "invalid_quantity_sign", "quantity"))

    money = {}
    for column in ["unit_list_price", "gross_amount", "discount_amount", "net_amount",
                   "unit_standard_cost", "cost_amount"]:
        money[column] = parse_cents(df[column])
        issues.append(_issues(df, live & filled[column] & ~money[column][1], "invalid_amount", column))
    for column in ["unit_list_price", "unit_standard_cost"]:
        cents, ok = money[column]
        issues.append(_issues(df, live & ok & (cents < 0), "negative_amount", column))

    price, price_ok = money["unit_list_price"]
    gross, gross_ok = money["gross_amount"]
    discount, discount_ok = money["discount_amount"]
    net, net_ok = money["net_amount"]
    unit_cost, unit_cost_ok = money["unit_standard_cost"]
    cost, cost_ok = money["cost_amount"]
    checks = [
        ("gross_mismatch", "gross_amount", quantity_ok & price_ok & gross_ok, gross != quantity * price),
        ("net_mismatch", "net_amount", gross_ok & discount_ok & net_ok, net != gross - discount),
        ("cost_mismatch", "cost_amount", quantity_ok & unit_cost_ok & cost_ok, cost != quantity * unit_cost),
    ]
    for rule, column, comparable, differs in checks:
        issues.append(_issues(df, live & comparable & differs, rule, column))
    out_of_range = gross_ok & discount_ok & (
        (is_inv & ((discount < 0) | (discount > gross)))
        | (is_crn & ((discount > 0) | (discount < gross)))
    )
    issues.append(_issues(df, live & out_of_range, "discount_out_of_range", "discount_amount"))

    bad = live & filled["currency_code"] & (df["currency_code"] != "EUR").to_numpy()
    issues.append(_issues(df, bad, "invalid_currency", "currency_code"))
    bad = live & is_crn & filled["return_reason"] & ~df["return_reason"].isin(RETURN_REASONS).to_numpy()
    issues.append(_issues(df, bad, "invalid_return_reason", "return_reason"))
    bad = live & is_crn & filled["original_document_number"] & ~df["original_document_number"].str.fullmatch(INVOICE_NUMBER).to_numpy()
    issues.append(_issues(df, bad, "malformed_code", "original_document_number"))
    original_line, original_line_ok = parse_int(df["original_line_number"])
    bad = live & is_crn & filled["original_line_number"] & (~original_line_ok | (original_line <= 0))
    issues.append(_issues(df, bad, "invalid_number", "original_line_number"))

    # Invoice cost must be the standard cost valid on the invoice date. Credit
    # notes are checked against their original line below instead.
    checkable = live & is_inv & date_ok & ~outside & unit_cost_ok & known_product
    standard, covered = standard_cost_on(df["sku_code"].to_numpy(), date, cost_lookup(lookups["costs"]))
    issues.append(_issues(df, checkable & ~covered, "no_standard_cost", "unit_standard_cost"))
    issues.append(_issues(df, checkable & covered & (standard != unit_cost),
                          "standard_cost_mismatch", "unit_standard_cost"))
    unchecked = live & is_inv & ~known_product & df["sku_code"].str.fullmatch(SKU_CODE).to_numpy()
    issues.append(_issues(df, unchecked, "standard_cost_unchecked", "sku_code", blocking=False))

    customer_market = df["customer_code"].map(customers["market_code"])
    supplied_market = df["warehouse_code"].map(warehouse_market)
    differs = live & known_customer & known_warehouse & (customer_market != supplied_market).to_numpy()
    issues.append(_issues(df, differs, "warehouse_market_mismatch", "warehouse_code", blocking=False))

    _check_credit_notes(df, issues, live, is_inv, is_crn, date, quantity, discount)

    checked, issues = _finish(df, issues, exact)
    month = date.astype("datetime64[M]").astype("datetime64[D]")
    checked = checked.assign(
        period_month=month, net_cents=net, net_parsed=net_ok,
        quantity_value=quantity, quantity_parsed=quantity_ok,
        # What the line's own amounts imply for net amount and quantity.
        implied_net_cents=gross - discount, implied_net_parsed=gross_ok & discount_ok,
        implied_quantity=gross // np.where(price == 0, 1, price),
        implied_quantity_parsed=gross_ok & price_ok & (price != 0)
                                & (gross % np.where(price == 0, 1, price) == 0),
    )
    return checked, issues


def _check_credit_notes(df, issues, live, is_inv, is_crn, date, quantity, discount):
    """Check credit notes against the invoice line they reverse.

    Order-dependent rule: credit notes of one invoice line are taken in order
    of date, document number and line number. Once their cumulative quantity
    or reversed discount exceeds the original, that credit note and all later
    ones for the line are rejected.
    """
    blocked = _blocked(df, issues)
    invoice_key = _join_key(df, SALES_KEY)
    reference = df["original_document_number"] + "|" + df["original_line_number"]
    all_invoices = set(invoice_key[live & is_inv])
    good_invoice = live & is_inv & ~blocked
    candidates = live & is_crn & ~blocked
    exists = reference.isin(all_invoices).to_numpy()
    accepted_original = reference.isin(set(invoice_key[good_invoice])).to_numpy()
    issues.append(_issues(df, candidates & ~exists, "orphan_credit_note",
                          "original_document_number", raw=reference))
    issues.append(_issues(df, candidates & exists & ~accepted_original, "original_line_rejected",
                          "original_document_number", raw=reference))

    matched = candidates & accepted_original
    originals = df[good_invoice].assign(
        key=invoice_key[good_invoice], date=date[good_invoice],
        quantity=quantity[good_invoice], discount=discount[good_invoice],
    ).set_index("key")
    ref = reference[matched]
    for column in ["customer_code", "sku_code", "warehouse_code", "unit_list_price",
                   "unit_standard_cost"]:
        differs = np.zeros(len(df), dtype=bool)
        differs[matched] = (df.loc[matched, column] != ref.map(originals[column])).to_numpy()
        issues.append(_issues(df, differs, "credit_note_mismatch", column))
    early = np.zeros(len(df), dtype=bool)
    if matched.any():
        original_date = ref.map(originals["date"]).to_numpy(dtype="datetime64[D]")
        early[matched] = date[matched] <= original_date
    issues.append(_issues(df, early, "credit_note_before_invoice", "document_date"))

    ordered = matched & ~_blocked(df, issues)
    returns = pd.DataFrame({
        "ref": reference[ordered].to_numpy(),
        "date": date[ordered],
        "number": df.loc[ordered, "document_number"].to_numpy(),
        "line": df.loc[ordered, "line_number"].astype("int64").to_numpy(),
        "returned": -quantity[ordered],
        "reversed": -discount[ordered],
        "row": np.flatnonzero(ordered),
    }).sort_values(["ref", "date", "number", "line"], kind="stable")
    returns["total_returned"] = returns.groupby("ref")["returned"].cumsum()
    returns["total_reversed"] = returns.groupby("ref")["reversed"].cumsum()
    sold = returns["ref"].map(originals["quantity"])
    given = returns["ref"].map(originals["discount"])
    for rule, column, rows in [
        ("return_exceeds_invoice", "quantity", returns["total_returned"] > sold),
        ("discount_reversal_exceeds", "discount_amount", returns["total_reversed"] > given),
        # A full return must reverse the whole discount.
        ("discount_reversal_mismatch", "discount_amount",
         (returns["total_returned"] == sold) & (returns["total_reversed"] != given)),
    ]:
        mask = np.zeros(len(df), dtype=bool)
        mask[returns.loc[rows, "row"].to_numpy()] = True
        issues.append(_issues(df, mask, rule, column))


def validate_inventory(df: pd.DataFrame, lookups, period) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Validate daily stock snapshots. Unknown codes reject the row here."""
    issues = []
    exact = _duplicates(df, SNAPSHOT_KEY, issues)
    live = ~exact
    quantity_columns = ["opening_qty", "received_qty", "returned_qty", "shipped_qty", "closing_qty"]
    _missing(df, _source_columns(df), issues, live)

    date = parse_date(df["snapshot_date"])
    date_ok = ~np.isnat(date)
    filled_date = (df["snapshot_date"] != "").to_numpy()
    issues.append(_issues(df, live & filled_date & ~date_ok, "invalid_date", "snapshot_date"))
    outside = date_ok & ((date < period[0]) | (date > period[1]))
    issues.append(_issues(df, live & outside, "date_outside_period", "snapshot_date"))
    _references(df, "warehouse_code", lookups["warehouses"]["warehouse_code"], "unknown_warehouse", issues, live)
    _references(df, "sku_code", lookups["products"]["sku_code"], "unknown_product", issues, live)

    values = {}
    for column in quantity_columns:
        values[column], ok = parse_int(df[column])
        filled = (df[column] != "").to_numpy()
        issues.append(_issues(df, live & filled & ~ok, "invalid_number", column))
        issues.append(_issues(df, live & ok & (values[column] < 0), "negative_quantity", column))
        values[column] = np.where(ok, values[column], np.iinfo(np.int64).min)
    parsed = np.all([v != np.iinfo(np.int64).min for v in values.values()], axis=0)
    balance = (values["opening_qty"] + values["received_qty"] + values["returned_qty"]
               - values["shipped_qty"])
    issues.append(_issues(df, live & parsed & (balance != values["closing_qty"]),
                          "stock_balance_mismatch", "closing_qty"))

    known_product = df["sku_code"].isin(lookups["products"]["sku_code"]).to_numpy()
    cost, covered = standard_cost_on(df["sku_code"].to_numpy(), date, cost_lookup(lookups["costs"]))
    issues.append(_issues(df, live & date_ok & known_product & ~covered,
                          "no_standard_cost", "sku_code"))

    checked, issues = _finish(df, issues, exact)
    warnings = _stock_continuity(checked, date, values)
    issues = pd.concat([issues, warnings], ignore_index=True).sort_values(
        ["source_row_number", "rule_code"], kind="stable")
    return checked.assign(unit_cost_cents=cost), issues


def _stock_continuity(checked, date, values) -> pd.DataFrame:
    """Warnings, not rejections: compare each accepted row with the previous accepted row.

    A gap (missing or rejected day) or an opening stock that differs from the
    previous closing stock is reported; no balance is rewritten.
    """
    accepted = (checked["disposition"] == "accepted").to_numpy()
    rows = pd.DataFrame({
        "warehouse": checked["warehouse_code"].to_numpy()[accepted],
        "sku": checked["sku_code"].to_numpy()[accepted],
        "date": date[accepted],
        "opening": values["opening_qty"][accepted],
        "closing": values["closing_qty"][accepted],
        "row": np.flatnonzero(accepted),
    }).sort_values(["warehouse", "sku", "date"], kind="stable")
    same_series = rows["warehouse"].eq(rows["warehouse"].shift()) & rows["sku"].eq(rows["sku"].shift())
    gap = same_series & (rows["date"] - rows["date"].shift() != np.timedelta64(1, "D"))
    jump = same_series & ~gap & (rows["opening"] != rows["closing"].shift())
    found = []
    for rule, column, mask in [("snapshot_gap", "snapshot_date", gap),
                               ("opening_not_previous_closing", "opening_qty", jump)]:
        positions = np.zeros(len(checked), dtype=bool)
        positions[rows.loc[mask, "row"].to_numpy()] = True
        found.append(_issues(checked, positions, rule, column, blocking=False))
    return pd.concat(found, ignore_index=True)


def validate_targets(df: pd.DataFrame, lookups, calendar) -> tuple[pd.DataFrame, pd.DataFrame]:
    issues = []
    exact = _duplicates(df, TARGET_KEY, issues)
    live = ~exact
    _missing(df, _source_columns(df), issues, live)
    month = parse_month(df["target_month"])
    filled = (df["target_month"] != "").to_numpy()
    well_formed = df["target_month"].str.fullmatch(r"\d{4}-\d{2}").to_numpy()
    bad = live & filled & (~well_formed | np.isnat(month))
    issues.append(_issues(df, bad, "invalid_month", "target_month"))
    outside = ~np.isnat(month) & ((month < calendar[0]) | (month > calendar[1]))
    issues.append(_issues(df, live & outside, "date_outside_calendar", "target_month"))
    for column, table, rule in [("market_code", "markets", "unknown_market"),
                                ("channel_code", "channels", "unknown_channel"),
                                ("category_code", "categories", "unknown_category")]:
        _references(df, column, lookups[table][column], rule, issues, live)
    cents, ok = parse_cents(df["target_net_revenue"])
    filled = (df["target_net_revenue"] != "").to_numpy()
    issues.append(_issues(df, live & filled & ~ok, "invalid_amount", "target_net_revenue"))
    issues.append(_issues(df, live & ok & (cents < 0), "negative_amount", "target_net_revenue"))
    quantity, ok = parse_int(df["target_quantity"])
    filled = (df["target_quantity"] != "").to_numpy()
    issues.append(_issues(df, live & filled & ~ok, "invalid_number", "target_quantity"))
    issues.append(_issues(df, live & ok & (quantity < 0), "negative_quantity", "target_quantity"))
    return _finish(df, issues, exact)


def extract_period(control: pd.DataFrame, calendar) -> tuple[np.datetime64, np.datetime64]:
    """First and last day of the months covered by accepted control totals.

    The control file comes from the source system, so it defines which
    period the extract covers. Limited to the warehouse calendar.
    """
    starts = control.loc[control["disposition"] == "accepted", "period_start"]
    starts = starts.to_numpy().astype("datetime64[D]")
    if len(starts) == 0:
        raise ValueError("sales_control_totals.csv has no valid rows; the extract period is unknown")
    last = (starts.max().astype("datetime64[M]") + 1).astype("datetime64[D]") - 1
    return max(starts.min(), np.datetime64(calendar[0], "D")), min(last, np.datetime64(calendar[1], "D"))


def validate_control_totals(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    issues = []
    exact = _duplicates(df, ["period_month", "document_type"], issues)
    live = ~exact
    _missing(df, _source_columns(df), issues, live)
    month = parse_month(df["period_month"])
    well_formed = df["period_month"].str.fullmatch(r"\d{4}-\d{2}").to_numpy()
    filled = (df["period_month"] != "").to_numpy()
    issues.append(_issues(df, live & filled & (~well_formed | np.isnat(month)), "invalid_month", "period_month"))
    bad = live & (df["document_type"] != "").to_numpy() & ~df["document_type"].isin(["INV", "CRN"]).to_numpy()
    issues.append(_issues(df, bad, "invalid_document_type", "document_type"))
    for column in ["line_count", "quantity"]:
        _, ok = parse_int(df[column])
        filled = (df[column] != "").to_numpy()
        issues.append(_issues(df, live & filled & ~ok, "invalid_number", column))
    cents, ok = parse_cents(df["net_amount"])
    filled = (df["net_amount"] != "").to_numpy()
    issues.append(_issues(df, live & filled & ~ok, "invalid_amount", "net_amount"))
    checked, issues = _finish(df, issues, exact)
    return checked.assign(period_start=month, net_cents=cents), issues
