-- Reference values for validating the Power BI measures: one row per filter
-- context x measure, following docs/kpi_dictionary.md. Run on a loaded
-- warehouse and compare DAX results with these values.
--
-- Filter rules reproduced here:
--   year / month    dim_date; growth is only defined for one year or one month,
--                   and only when that period is complete in the loaded data
--   market          the market stored on each fact row (sales, stock, targets)
--   category        via dim_product for sales and stock, directly for targets
--   channel         sales and targets; stock measures are NULL under a channel filter
-- NULL means blank: no rows, a zero denominator, or a measure that is not
-- defined in that context.
WITH contexts (context_id, description, year, month_start, market_code, category_code, channel_code) AS (
    VALUES
        (1, 'all data', NULL::integer, NULL::date, NULL::text, NULL::text, NULL::text),
        (2, 'year 2024', 2024, NULL, NULL, NULL, NULL),
        (3, 'year 2025', 2025, NULL, NULL, NULL, NULL),
        (4, 'month 2025-03', NULL, DATE '2025-03-01', NULL, NULL, NULL),
        (5, 'market DE, all years', NULL, NULL, 'DE', NULL, NULL),
        (6, 'category BEV, 2025', 2025, NULL, NULL, 'BEV', NULL),
        (7, 'channel DISC, 2025', 2025, NULL, NULL, NULL, 'DISC'),
        (8, '2025, market DE, channel HSM, category SNK', 2025, NULL, 'DE', 'SNK', 'HSM'),
        (9, 'year 2023: no budget, no prior year', 2023, NULL, NULL, NULL, NULL),
        (10, 'unknown market (-1), 2024', 2024, NULL, '(unknown)', NULL, NULL),
        (11, 'month 2026-01: no data', NULL, DATE '2026-01-01', NULL, NULL, NULL),
        (12, 'rejected target: 2024-03, DE, HSM, PER', NULL, DATE '2024-03-01', 'DE', 'PER', 'HSM'),
        (13, 'incomplete month-end stock: 2024-02, DE, BEV', NULL, DATE '2024-02-01', 'DE', 'BEV', NULL)
), sales_lines AS (
    SELECT d.full_date, d.year, d.month_start_date, m.market_code, g.category_code, ch.channel_code,
           f.document_type, f.product_key, f.warehouse_key, f.gross_amount, f.discount_amount,
           f.net_amount, f.gross_profit_amount, f.quantity
    FROM warehouse.fact_sales AS f
    JOIN warehouse.dim_date AS d USING (date_key)
    JOIN warehouse.dim_market AS m USING (market_key)
    JOIN warehouse.dim_channel AS ch USING (channel_key)
    JOIN warehouse.dim_product AS p USING (product_key)
    JOIN warehouse.dim_category AS g ON g.category_key = p.category_key
), sales AS (
    SELECT c.context_id,
           sum(s.gross_amount) AS gross_sales,
           sum(s.discount_amount) AS discount,
           sum(s.net_amount) AS net_revenue,
           sum(s.gross_profit_amount) AS gross_profit,
           sum(s.quantity) AS sales_volume,
           sum(s.quantity) FILTER (WHERE s.document_type = 'INV') AS invoiced_units,
           -sum(s.quantity) FILTER (WHERE s.document_type = 'CRN') AS returned_units
    FROM contexts AS c
    LEFT JOIN sales_lines AS s
        ON (c.year IS NULL OR s.year = c.year)
       AND (c.month_start IS NULL OR s.month_start_date = c.month_start)
       AND (c.market_code IS NULL OR s.market_code = c.market_code)
       AND (c.category_code IS NULL OR s.category_code = c.category_code)
       AND (c.channel_code IS NULL OR s.channel_code = c.channel_code)
    GROUP BY c.context_id
), prior_year AS (
    -- Only for one year or one month, and only if that prior period is
    -- entirely inside the loaded data.
    SELECT c.context_id, sum(s.net_amount) AS net_revenue_py
    FROM contexts AS c
    CROSS JOIN reporting.sales_coverage AS v
    JOIN sales_lines AS s
        ON ((c.year IS NOT NULL AND s.year = c.year - 1)
            OR (c.month_start IS NOT NULL
                AND s.month_start_date = (c.month_start - interval '1 year')::date))
       AND (c.market_code IS NULL OR s.market_code = c.market_code)
       AND (c.category_code IS NULL OR s.category_code = c.category_code)
       AND (c.channel_code IS NULL OR s.channel_code = c.channel_code)
    WHERE coalesce(make_date(c.year - 1, 1, 1), (c.month_start - interval '1 year')::date)
          >= date_trunc('month', v.first_sales_date)
    GROUP BY c.context_id
), targets AS (
    SELECT c.context_id,
           bool_and(t.is_complete_month) AS all_months_complete,
           sum(coalesce(t.actual_net_amount, 0)) FILTER (WHERE t.is_comparable) AS comparable_actual,
           sum(t.target_net_amount) FILTER (WHERE t.is_comparable) AS comparable_target,
           sum(coalesce(t.actual_quantity, 0)) FILTER (WHERE t.is_comparable) AS comparable_units,
           sum(t.target_quantity) FILTER (WHERE t.is_comparable) AS comparable_target_units,
           sum(t.actual_net_amount) AS cell_actual
    FROM contexts AS c
    LEFT JOIN (reporting.target_coverage AS t
               JOIN warehouse.dim_market AS m USING (market_key)
               JOIN warehouse.dim_channel AS ch USING (channel_key)
               JOIN warehouse.dim_category AS g USING (category_key))
        ON (c.year IS NULL OR extract(year FROM t.month_start_date) = c.year)
       AND (c.month_start IS NULL OR t.month_start_date = c.month_start)
       AND (c.market_code IS NULL OR m.market_code = c.market_code)
       AND (c.category_code IS NULL OR g.category_code = c.category_code)
       AND (c.channel_code IS NULL OR ch.channel_code = c.channel_code)
    GROUP BY c.context_id
), stock_rows AS (
    SELECT d.full_date, d.year, d.month_start_date, m.market_code, g.category_code,
           i.warehouse_key, i.product_key, i.closing_quantity, i.stock_value_amount
    FROM warehouse.fact_inventory_snapshot AS i
    JOIN warehouse.dim_date AS d USING (date_key)
    JOIN warehouse.dim_market AS m USING (market_key)
    JOIN warehouse.dim_product AS p USING (product_key)
    JOIN warehouse.dim_category AS g ON g.category_key = p.category_key
), stock_scope AS (
    SELECT c.context_id, s.*
    FROM contexts AS c
    JOIN stock_rows AS s
        ON (c.year IS NULL OR s.year = c.year)
       AND (c.month_start IS NULL OR s.month_start_date = c.month_start)
       AND (c.market_code IS NULL OR s.market_code = c.market_code)
       AND (c.category_code IS NULL OR s.category_code = c.category_code)
    WHERE c.channel_code IS NULL
), stock AS (
    SELECT context_id, max(full_date) AS closing_date, count(*) AS snapshot_rows,
           count(*) FILTER (WHERE closing_quantity = 0) AS zero_stock_rows
    FROM stock_scope
    GROUP BY context_id
), closing AS (
    SELECT k.context_id, sum(s.closing_quantity) AS closing_units,
           sum(s.stock_value_amount) AS closing_value, count(*) AS series_present
    FROM stock AS k
    JOIN stock_scope AS s ON s.context_id = k.context_id AND s.full_date = k.closing_date
    GROUP BY k.context_id
), series_expected AS (
    -- Series in the context's market and category that had started by the closing date.
    SELECT k.context_id, count(*) AS series_expected
    FROM stock AS k
    JOIN contexts AS c USING (context_id)
    JOIN (SELECT market_code, category_code, warehouse_key, product_key,
                 min(full_date) AS first_date
          FROM stock_rows
          GROUP BY market_code, category_code, warehouse_key, product_key) AS s
        ON s.first_date <= k.closing_date
       AND (c.market_code IS NULL OR s.market_code = c.market_code)
       AND (c.category_code IS NULL OR s.category_code = c.category_code)
    GROUP BY k.context_id
), demand AS (
    SELECT k.context_id, sum(s.quantity) AS invoiced_units_28d
    FROM stock AS k
    JOIN contexts AS c USING (context_id)
    JOIN sales_lines AS s
        ON s.full_date BETWEEN k.closing_date - 27 AND k.closing_date
       AND s.document_type = 'INV' AND s.product_key <> -1 AND s.warehouse_key <> -1
       AND (c.market_code IS NULL OR s.market_code = c.market_code)
       AND (c.category_code IS NULL OR s.category_code = c.category_code)
    GROUP BY k.context_id
), measures AS (
    SELECT c.context_id, c.description,
           s.gross_sales, s.discount / nullif(s.gross_sales, 0) AS discount_rate,
           s.net_revenue, s.gross_profit, s.gross_profit / nullif(s.net_revenue, 0) AS gross_margin,
           s.sales_volume,
           coalesce(s.returned_units, 0)::numeric / nullif(s.invoiced_units, 0) AS return_rate,
           py.net_revenue_py,
           CASE WHEN coalesce(make_date(c.year, 12, 1), c.month_start) <= v.last_complete_month_start
                THEN (s.net_revenue - py.net_revenue_py) / nullif(py.net_revenue_py, 0)
           END AS growth_vs_prior_year,
           t.comparable_actual, t.comparable_target,
           CASE WHEN t.all_months_complete
                THEN t.comparable_actual / nullif(t.comparable_target, 0) END AS target_achievement,
           CASE WHEN t.all_months_complete
                THEN t.comparable_units::numeric / nullif(t.comparable_target_units, 0) END
               AS volume_target_achievement,
           coalesce(t.comparable_actual, 0) / nullif(t.cell_actual, 0) AS target_coverage_share,
           to_char(k.closing_date, 'YYYYMMDD')::numeric AS closing_date,
           cl.closing_units, cl.closing_value,
           cl.series_present::numeric / nullif(e.series_expected, 0) AS closing_coverage,
           cl.closing_units / nullif(dm.invoiced_units_28d / 28.0, 0) AS days_of_cover,
           k.zero_stock_rows::numeric / nullif(k.snapshot_rows, 0) AS out_of_stock_rate
    FROM contexts AS c
    CROSS JOIN reporting.sales_coverage AS v
    JOIN sales AS s USING (context_id)
    LEFT JOIN prior_year AS py USING (context_id)
    JOIN targets AS t USING (context_id)
    LEFT JOIN stock AS k USING (context_id)
    LEFT JOIN closing AS cl USING (context_id)
    LEFT JOIN series_expected AS e USING (context_id)
    LEFT JOIN demand AS dm USING (context_id)
)
SELECT m.context_id, m.description, v.measure, round(v.value, 6) AS value
FROM measures AS m
CROSS JOIN LATERAL (VALUES
    (1, 'gross_sales', m.gross_sales),
    (2, 'on_invoice_discount_rate', m.discount_rate),
    (3, 'net_revenue', m.net_revenue),
    (4, 'gross_profit', m.gross_profit),
    (5, 'gross_margin', m.gross_margin),
    (6, 'sales_volume', m.sales_volume),
    (7, 'net_revenue_prior_year', m.net_revenue_py),
    (8, 'growth_vs_prior_year', m.growth_vs_prior_year),
    (9, 'comparable_actual', m.comparable_actual),
    (10, 'comparable_target', m.comparable_target),
    (11, 'target_achievement', m.target_achievement),
    (12, 'volume_target_achievement', m.volume_target_achievement),
    (13, 'target_coverage_share', m.target_coverage_share),
    (14, 'closing_date', m.closing_date),
    (15, 'closing_stock_units', m.closing_units),
    (16, 'closing_stock_value', m.closing_value),
    (17, 'closing_coverage', m.closing_coverage),
    (18, 'days_of_cover', m.days_of_cover),
    (19, 'out_of_stock_rate', m.out_of_stock_rate),
    (20, 'return_rate', m.return_rate)
) AS v (measure_order, measure, value)
ORDER BY m.context_id, v.measure_order;
