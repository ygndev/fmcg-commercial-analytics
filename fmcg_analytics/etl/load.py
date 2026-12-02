"""Database writes: staging, warehouse tables and load audit rows.

All functions run inside the caller's transaction. Rows are sent with COPY
and keys are resolved in SQL joins, never one query per row.
"""

import csv
import io
from decimal import Decimal

import numpy as np
import pandas as pd
from psycopg import sql

from .parsing import format_cents
from .validation import UNKNOWN_REFERENCE_RULES

METADATA_COLUMNS = ["batch_id", "source_file", "source_row_number", "ingested_at"]
CHUNK_ROWS = 200_000


def staging_columns(cur) -> dict[str, list[str]]:
    """Expected source files and their columns, read from the staging tables."""
    cur.execute(
        """
        SELECT table_name, array_agg(column_name::text ORDER BY ordinal_position)
        FROM information_schema.columns
        WHERE table_schema = 'staging' AND NOT column_name = ANY(%s)
        GROUP BY table_name
        ORDER BY table_name
        """,
        (METADATA_COLUMNS,),
    )
    return {f"{table}.csv": columns for table, columns in cur.fetchall()}


def copy_text(cur, table: sql.Composable, frame: pd.DataFrame, columns: list[str], constants=None):
    """COPY string columns, quoting every value so '' stays an empty string."""
    constants = constants or {}
    target = [*constants, *columns]
    statement = sql.SQL("COPY {} ({}) FROM STDIN (FORMAT csv)").format(
        table, sql.SQL(", ").join(map(sql.Identifier, target))
    )
    with cur.copy(statement) as copy:
        for start in range(0, len(frame), CHUNK_ROWS):
            chunk = frame.iloc[start:start + CHUNK_ROWS][columns]
            for position, (name, value) in enumerate(constants.items()):
                chunk.insert(position, name, value)
            buffer = io.StringIO()
            chunk.to_csv(buffer, header=False, index=False, quoting=csv.QUOTE_ALL,
                         lineterminator="\n")
            copy.write(buffer.getvalue())


def clear_staging(cur, tables) -> None:
    """Staging holds the rows of the batch being loaded only."""
    for name in tables:
        cur.execute(sql.SQL("TRUNCATE {}").format(sql.Identifier("staging", name.removesuffix(".csv"))))


def stage_file(cur, batch_id: int, name: str, frame: pd.DataFrame, columns: list[str]) -> None:
    copy_text(cur, sql.Identifier("staging", name.removesuffix(".csv")), frame,
              ["source_row_number", *columns], {"batch_id": batch_id, "source_file": name})


def clear_warehouse(cur) -> None:
    """Remove the current snapshot. The -1 members and the calendar stay."""
    cur.execute(
        "TRUNCATE warehouse.fact_sales, warehouse.fact_inventory_snapshot, "
        "warehouse.fact_sales_target, warehouse.product_standard_cost"
    )
    for table, key in [("dim_customer", "customer_key"), ("dim_product", "product_key"),
                       ("dim_warehouse", "warehouse_key"), ("dim_category", "category_key"),
                       ("dim_channel", "channel_key"), ("dim_market", "market_key")]:
        cur.execute(sql.SQL("DELETE FROM {} WHERE {} <> -1").format(
            sql.Identifier("warehouse", table), sql.Identifier(key)))


def warehouse_is_empty(cur) -> bool:
    cur.execute(
        "SELECT NOT EXISTS (SELECT FROM warehouse.dim_market WHERE market_key <> -1)"
        " AND NOT EXISTS (SELECT FROM warehouse.fact_sales)"
    )
    return cur.fetchone()[0]


def _insert(cur, frame: pd.DataFrame, columns: list[str], statement: str, batch_id=None) -> None:
    """Copy the rows into a temporary table and run an INSERT ... SELECT from it.

    Every accepted row must arrive: a key that does not resolve is a bug,
    not a reason to drop the row.
    """
    cur.execute(sql.SQL("CREATE TEMP TABLE incoming ({}) ON COMMIT DROP").format(
        sql.SQL(", ").join(sql.SQL("{} text").format(sql.Identifier(c)) for c in columns)))
    copy_text(cur, sql.Identifier("incoming"), frame, columns)
    cur.execute(statement, {"batch": batch_id})
    if cur.rowcount != len(frame):
        raise RuntimeError(f"expected to insert {len(frame)} rows, inserted {cur.rowcount}: {statement[:60]}")
    cur.execute("DROP TABLE incoming")


def load_dimensions(cur, lookups) -> None:
    _insert(cur, lookups["markets"], ["market_code", "market_name", "region", "currency_code"],
            "INSERT INTO warehouse.dim_market (market_code, market_name, region, currency_code) "
            "SELECT market_code, market_name, region, currency_code FROM incoming")
    _insert(cur, lookups["channels"], ["channel_code", "channel_name"],
            "INSERT INTO warehouse.dim_channel (channel_code, channel_name) "
            "SELECT channel_code, channel_name FROM incoming")
    _insert(cur, lookups["categories"], ["category_code", "category_name"],
            "INSERT INTO warehouse.dim_category (category_code, category_name) "
            "SELECT category_code, category_name FROM incoming")
    _insert(cur, lookups["warehouses"], ["warehouse_code", "warehouse_name", "city", "market_code"],
            """
            INSERT INTO warehouse.dim_warehouse (warehouse_code, warehouse_name, city, market_key)
            SELECT i.warehouse_code, i.warehouse_name, i.city, m.market_key
            FROM incoming i JOIN warehouse.dim_market m USING (market_code)
            """)
    _insert(cur, lookups["products"],
            ["sku_code", "product_name", "brand_name", "category_code", "pack_size",
             "units_per_case", "launch_date"],
            """
            INSERT INTO warehouse.dim_product (sku_code, product_name, brand_name, category_key,
                                               pack_size, units_per_case, launch_date)
            SELECT i.sku_code, i.product_name, i.brand_name, c.category_key, i.pack_size,
                   i.units_per_case::integer, i.launch_date::date
            FROM incoming i JOIN warehouse.dim_category c USING (category_code)
            """)
    _insert(cur, lookups["customers"],
            ["customer_code", "customer_name", "market_code", "channel_code", "customer_tier",
             "warehouse_code"],
            """
            INSERT INTO warehouse.dim_customer (customer_code, customer_name, customer_tier,
                                                market_key, channel_key, warehouse_key)
            SELECT i.customer_code, i.customer_name, i.customer_tier,
                   m.market_key, c.channel_key, w.warehouse_key
            FROM incoming i
            JOIN warehouse.dim_market m USING (market_code)
            JOIN warehouse.dim_channel c USING (channel_code)
            JOIN warehouse.dim_warehouse w USING (warehouse_code)
            """)


def load_standard_costs(cur, batch_id: int, costs: pd.DataFrame) -> None:
    _insert(cur, costs, ["sku_code", "valid_from", "valid_to", "standard_unit_cost"],
            """
            INSERT INTO warehouse.product_standard_cost
                (product_key, valid_from, valid_to, standard_unit_cost, batch_id)
            SELECT p.product_key, i.valid_from::date, i.valid_to::date,
                   i.standard_unit_cost::numeric, %(batch)s
            FROM incoming i JOIN warehouse.dim_product p USING (sku_code)
            """, batch_id)


SALES_COLUMNS = [
    "document_type", "document_number", "line_number", "document_date", "customer_code",
    "sku_code", "warehouse_code", "quantity", "unit_list_price", "gross_amount",
    "discount_amount", "net_amount", "unit_standard_cost", "cost_amount", "promotion_code",
    "original_document_number", "original_line_number", "return_reason",
]


def load_sales(cur, batch_id: int, lines: pd.DataFrame) -> None:
    """Unknown customer, product or warehouse codes resolve to the -1 member.

    Market and channel are the customer's; dimensions are type 1, so these
    are the values on the document date.
    """
    _insert(cur, lines, SALES_COLUMNS,
            """
            INSERT INTO warehouse.fact_sales (
                document_number, line_number, document_type, date_key, customer_key,
                product_key, warehouse_key, market_key, channel_key, quantity,
                unit_list_price, gross_amount, discount_amount, net_amount,
                unit_standard_cost, cogs_amount, promotion_code, return_reason,
                original_document_number, original_line_number, batch_id)
            SELECT i.document_number, i.line_number::integer, i.document_type, d.date_key,
                   coalesce(c.customer_key, -1), coalesce(p.product_key, -1),
                   coalesce(w.warehouse_key, -1), coalesce(c.market_key, -1),
                   coalesce(c.channel_key, -1), i.quantity::integer,
                   i.unit_list_price::numeric, i.gross_amount::numeric,
                   i.discount_amount::numeric, i.net_amount::numeric,
                   i.unit_standard_cost::numeric, i.cost_amount::numeric,
                   nullif(i.promotion_code, ''), nullif(i.return_reason, ''),
                   nullif(i.original_document_number, ''),
                   nullif(i.original_line_number, '')::integer, %(batch)s
            FROM incoming i
            JOIN warehouse.dim_date d ON d.full_date = i.document_date::date
            LEFT JOIN warehouse.dim_customer c ON c.customer_code = i.customer_code
            LEFT JOIN warehouse.dim_product p ON p.sku_code = i.sku_code
            LEFT JOIN warehouse.dim_warehouse w ON w.warehouse_code = i.warehouse_code
            """, batch_id)


def load_inventory(cur, batch_id: int, snapshots: pd.DataFrame) -> None:
    rows = snapshots.assign(unit_standard_cost=format_cents(snapshots["unit_cost_cents"]).to_numpy())
    _insert(cur, rows,
            ["snapshot_date", "warehouse_code", "sku_code", "opening_qty", "received_qty",
             "returned_qty", "shipped_qty", "closing_qty", "unit_standard_cost"],
            """
            INSERT INTO warehouse.fact_inventory_snapshot (
                date_key, warehouse_key, product_key, market_key, opening_quantity,
                received_quantity, returned_quantity, shipped_quantity, closing_quantity,
                unit_standard_cost, batch_id)
            SELECT d.date_key, w.warehouse_key, p.product_key, w.market_key,
                   i.opening_qty::integer, i.received_qty::integer, i.returned_qty::integer,
                   i.shipped_qty::integer, i.closing_qty::integer,
                   i.unit_standard_cost::numeric, %(batch)s
            FROM incoming i
            JOIN warehouse.dim_date d ON d.full_date = i.snapshot_date::date
            JOIN warehouse.dim_warehouse w USING (warehouse_code)
            JOIN warehouse.dim_product p USING (sku_code)
            """, batch_id)


def load_targets(cur, batch_id: int, targets: pd.DataFrame) -> None:
    _insert(cur, targets,
            ["target_month", "market_code", "channel_code", "category_code",
             "target_net_revenue", "target_quantity"],
            """
            INSERT INTO warehouse.fact_sales_target (date_key, market_key, channel_key,
                category_key, target_net_amount, target_quantity, batch_id)
            SELECT d.date_key, m.market_key, c.channel_key, g.category_key,
                   i.target_net_revenue::numeric, i.target_quantity::integer, %(batch)s
            FROM incoming i
            JOIN warehouse.dim_date d ON d.full_date = (i.target_month || '-01')::date
            JOIN warehouse.dim_market m USING (market_code)
            JOIN warehouse.dim_channel c USING (channel_code)
            JOIN warehouse.dim_category g USING (category_code)
            """, batch_id)


def _text(value):
    return value if isinstance(value, str) else None


def record_file(cur, batch_id: int, name: str, sha256: str, checked: pd.DataFrame,
                issues: pd.DataFrame) -> dict[str, int]:
    """Write file counts, one disposition per row with issues, and the issues."""
    disposition = checked["disposition"]
    accepted_rows = checked.loc[disposition == "accepted", "source_row_number"]
    unknown_rows = issues.loc[issues["rule_code"].isin(UNKNOWN_REFERENCE_RULES), "source_row_number"]
    counts = {
        "rows_received": len(checked),
        "rows_accepted": int((disposition == "accepted").sum()),
        "rows_rejected": int((disposition == "rejected").sum()),
        "rows_duplicate": int((disposition == "duplicate").sum()),
        "rows_unknown_reference": int(accepted_rows.isin(unknown_rows).sum()),
    }
    cur.execute(
        """
        INSERT INTO warehouse.load_file (batch_id, source_file, file_sha256, rows_received,
            rows_accepted, rows_rejected, rows_duplicate, rows_unknown_reference)
        VALUES (%(batch)s, %(name)s, %(sha)s, %(rows_received)s, %(rows_accepted)s,
                %(rows_rejected)s, %(rows_duplicate)s, %(rows_unknown_reference)s)
        """,
        {"batch": batch_id, "name": name, "sha": sha256, **counts},
    )
    with_issues = checked[checked["source_row_number"].isin(issues["source_row_number"])]
    with cur.copy("COPY warehouse.load_row (batch_id, source_file, source_row_number, "
                  "disposition) FROM STDIN") as copy:
        for row, state in zip(with_issues["source_row_number"], with_issues["disposition"]):
            copy.write_row((batch_id, name, int(row), state))
    with cur.copy("COPY warehouse.validation_issue (batch_id, source_file, source_row_number, "
                  "rule_code, column_name, raw_value, is_blocking) FROM STDIN") as copy:
        for issue in issues.itertuples(index=False):
            copy.write_row((batch_id, name, int(issue.source_row_number), issue.rule_code,
                            _text(issue.column_name), _text(issue.raw_value),
                            bool(issue.is_blocking)))
    return counts


def _euros(cents) -> Decimal | None:
    return None if pd.isna(cents) else Decimal(int(cents)).scaleb(-2)


def record_sales_reconciliation(cur, batch_id: int, sales: pd.DataFrame, control: pd.DataFrame) -> None:
    """Write extract, rejection, control and loaded totals per month and document type.

    Sums include only parseable values; lines whose net amount or quantity is
    unreadable are counted separately. For rejected lines the values their
    own amounts imply are kept as evidence: gross - discount for net amount
    and gross / list price for quantity, both where the stated value is
    unreadable and as a gap where it is readable but differs. Raises if the
    warehouse does not hold exactly the accepted lines.
    """
    keys = ["period_month", "document_type"]
    duplicate = (sales["disposition"] == "duplicate").to_numpy()
    rejected = (sales["disposition"] == "rejected").to_numpy()
    net_ok = sales["net_parsed"].to_numpy()
    quantity_ok = sales["quantity_parsed"].to_numpy()
    implied_ok = sales["implied_net_parsed"].to_numpy()
    net = np.where(net_ok, sales["net_cents"].to_numpy(), 0)
    quantity = np.where(quantity_ok, sales["quantity_value"].to_numpy(), 0)
    implied = sales["implied_net_cents"].to_numpy()
    implied_qty_ok = sales["implied_quantity_parsed"].to_numpy()
    implied_qty = sales["implied_quantity"].to_numpy()
    lines = pd.DataFrame({
        "period_month": sales["period_month"].to_numpy(),
        "document_type": sales["document_type"].to_numpy(),
        "raw_lines": 1, "raw_qty": quantity, "raw_net": net,
        "dup_lines": duplicate, "dup_qty": np.where(duplicate, quantity, 0),
        "dup_net": np.where(duplicate, net, 0),
        "rej_lines": rejected, "rej_qty": np.where(rejected, quantity, 0),
        "rej_net": np.where(rejected, net, 0),
        "rej_unparsed": rejected & ~net_ok,
        "rej_unparsed_qty": rejected & ~quantity_ok,
        "rej_implied": np.where(rejected & ~net_ok & implied_ok, implied, 0),
        "rej_gap": np.where(rejected & net_ok & implied_ok, implied - net, 0),
        "rej_implied_qty": np.where(rejected & ~quantity_ok & implied_qty_ok, implied_qty, 0),
        "rej_qty_gap": np.where(rejected & quantity_ok & implied_qty_ok, implied_qty - quantity, 0),
    })
    extract = lines.groupby(keys, dropna=False, as_index=False).sum()
    accepted_control = control[control["disposition"] == "accepted"]
    controlled = pd.DataFrame({
        "period_month": accepted_control["period_start"].to_numpy(),
        "document_type": accepted_control["document_type"].to_numpy(),
        "control_lines": accepted_control["line_count"].astype("int64").to_numpy(),
        "control_qty": accepted_control["quantity"].astype("int64").to_numpy(),
        "control_net": accepted_control["net_cents"].to_numpy(),
    })
    cur.execute(
        """
        SELECT d.month_start_date, f.document_type, count(*), sum(f.quantity), sum(f.net_amount)
        FROM warehouse.fact_sales f JOIN warehouse.dim_date d USING (date_key)
        WHERE f.batch_id = %s
        GROUP BY 1, 2
        """,
        (batch_id,),
    )
    loaded = pd.DataFrame(
        [(month, doc_type, n, qty, int(amount * 100))
         for month, doc_type, n, qty, amount in cur.fetchall()],
        columns=[*keys, "loaded_lines", "loaded_qty", "loaded_net"],
    )
    for frame in (extract, controlled, loaded):
        frame["period_month"] = pd.to_datetime(frame["period_month"]).astype("datetime64[s]")
    buckets = extract.merge(controlled, on=keys, how="outer").merge(loaded, on=keys, how="outer")
    zero_columns = [c for c in buckets.columns if c not in keys and not c.startswith("control_")]
    buckets[zero_columns] = buckets[zero_columns].fillna(0)

    def count(value):
        return None if pd.isna(value) else int(value)

    rows = []
    for b in buckets.itertuples(index=False):
        rows.append((
            batch_id, None if pd.isna(b.period_month) else b.period_month.date(), b.document_type,
            count(b.control_lines), count(b.control_qty), _euros(b.control_net),
            int(b.raw_lines), int(b.raw_qty), _euros(b.raw_net),
            int(b.dup_lines), int(b.dup_qty), _euros(b.dup_net),
            int(b.rej_lines), int(b.rej_qty), _euros(b.rej_net),
            int(b.rej_unparsed), int(b.rej_unparsed_qty), _euros(b.rej_implied), _euros(b.rej_gap),
            int(b.rej_implied_qty), int(b.rej_qty_gap),
            int(b.loaded_lines), int(b.loaded_qty), _euros(b.loaded_net),
        ))
    cur.executemany(
        """
        INSERT INTO warehouse.sales_reconciliation (batch_id, period_month, document_type,
            control_line_count, control_quantity, control_net_amount,
            raw_line_count, raw_quantity, raw_net_amount,
            duplicate_line_count, duplicate_quantity, duplicate_net_amount,
            rejected_line_count, rejected_quantity, rejected_net_amount,
            rejected_unparsed_lines, rejected_unparsed_quantity_lines,
            rejected_implied_net_amount, rejected_net_arithmetic_gap,
            rejected_implied_quantity, rejected_quantity_arithmetic_gap,
            loaded_line_count, loaded_quantity, loaded_net_amount)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s)
        """,
        rows,
    )
    cur.execute(
        """
        SELECT count(*) FROM warehouse.sales_reconciliation
        WHERE batch_id = %s
          AND (load_net_difference <> 0 OR load_quantity_difference <> 0
               OR loaded_line_count <> accepted_line_count)
        """,
        (batch_id,),
    )
    if cur.fetchone()[0]:
        raise RuntimeError("loaded sales differ from the accepted source lines")
