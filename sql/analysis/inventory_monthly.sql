-- Inventory KPIs per month (KPIs 10-13), all warehouses and products.
-- closing_date is the last date in the month with any snapshot. Closing
-- stock is summed on that date only; series without a snapshot that day
-- are missing, not zero, and closing_coverage shows how many were present.
-- Stock value uses each snapshot's own standard cost. The out-of-stock rate
-- counts observed snapshot rows only; missing days are reported apart.
-- Days of cover uses invoiced units (not returns) of known products and
-- warehouses in the 28 days ending on the closing date.
WITH snapshots AS (
    SELECT d.full_date, d.month_start_date, i.warehouse_key, i.product_key,
           i.closing_quantity, i.stock_value_amount
    FROM warehouse.fact_inventory_snapshot AS i
    JOIN warehouse.dim_date AS d USING (date_key)
), month_end AS (
    SELECT month_start_date, max(full_date) AS closing_date
    FROM snapshots
    GROUP BY month_start_date
), closing AS (
    SELECT e.month_start_date, sum(s.closing_quantity) AS closing_units,
           sum(s.stock_value_amount) AS closing_value, count(*) AS series_present
    FROM month_end AS e
    JOIN snapshots AS s ON s.full_date = e.closing_date
    GROUP BY e.month_start_date
), series AS (
    SELECT warehouse_key, product_key, min(full_date) AS first_date
    FROM snapshots
    GROUP BY warehouse_key, product_key
), expected AS (
    SELECT e.month_start_date, count(*) AS series_expected
    FROM month_end AS e
    JOIN series AS s ON s.first_date <= e.closing_date
    GROUP BY e.month_start_date
), days AS (
    SELECT month_start_date, count(*) AS snapshot_days,
           count(*) FILTER (WHERE closing_quantity = 0) AS zero_stock_days
    FROM snapshots
    GROUP BY month_start_date
), missing AS (
    SELECT month_start_date, sum(missing_days) AS missing_days
    FROM reporting.inventory_coverage
    GROUP BY month_start_date
), demand AS (
    SELECT e.month_start_date, sum(f.quantity) AS invoiced_units_28d
    FROM month_end AS e
    JOIN warehouse.dim_date AS d ON d.full_date BETWEEN e.closing_date - 27 AND e.closing_date
    JOIN warehouse.fact_sales AS f ON f.date_key = d.date_key
    WHERE f.document_type = 'INV' AND f.product_key <> -1 AND f.warehouse_key <> -1
    GROUP BY e.month_start_date
)
SELECT e.month_start_date, e.closing_date,
       c.closing_units, c.closing_value,
       c.series_present, x.series_expected,
       round(c.series_present::numeric / x.series_expected, 6) AS closing_coverage,
       y.snapshot_days, y.zero_stock_days, coalesce(m.missing_days, 0) AS missing_days,
       round(y.zero_stock_days::numeric / nullif(y.snapshot_days, 0), 6) AS out_of_stock_rate,
       n.invoiced_units_28d,
       round(c.closing_units / nullif(n.invoiced_units_28d / 28.0, 0), 2) AS days_of_cover
FROM month_end AS e
JOIN closing AS c USING (month_start_date)
JOIN expected AS x USING (month_start_date)
JOIN days AS y USING (month_start_date)
LEFT JOIN missing AS m USING (month_start_date)
LEFT JOIN demand AS n USING (month_start_date)
ORDER BY e.month_start_date;
