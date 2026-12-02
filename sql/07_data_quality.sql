-- Data quality and reconciliation views for the current snapshot.
--
-- The warehouse facts always hold exactly one batch: the latest succeeded
-- load (a failed load rolls back, --replace removes the previous one). The
-- views below read audit tables, which keep every batch, through
-- reporting.current_batch so that batches are never mixed. Load history is
-- in reporting.load_file_status.

-- One row: the batch whose rows are in the warehouse.
CREATE VIEW reporting.current_batch AS
SELECT batch_id, input_sha256, started_at, finished_at
FROM warehouse.load_batch
WHERE status = 'succeeded'
ORDER BY batch_id DESC
LIMIT 1;

-- Grain: one source file. Every source row has exactly one disposition, so
-- the four row counts add up to rows_received; issue_count counts issues,
-- which can be several per row. All rates are over rows_received.
--   acceptance_rate = rows_accepted / rows_received (warnings allowed)
--   clean_rate      = rows_accepted_clean / rows_received (no issue at all)
CREATE VIEW reporting.data_quality_summary AS
WITH row_status AS (
    SELECT r.source_file,
           count(*) AS rows_with_issues,
           count(*) FILTER (WHERE r.disposition = 'accepted') AS rows_accepted_with_warnings
    FROM warehouse.load_row AS r
    JOIN reporting.current_batch USING (batch_id)
    GROUP BY r.source_file
), issue_count AS (
    SELECT i.source_file, count(*) AS issue_count,
           count(*) FILTER (WHERE i.is_blocking) AS error_count
    FROM warehouse.validation_issue AS i
    JOIN reporting.current_batch USING (batch_id)
    GROUP BY i.source_file
)
SELECT f.batch_id, f.source_file,
       f.rows_received, f.rows_accepted,
       coalesce(s.rows_accepted_with_warnings, 0) AS rows_accepted_with_warnings,
       f.rows_accepted - coalesce(s.rows_accepted_with_warnings, 0) AS rows_accepted_clean,
       f.rows_rejected, f.rows_duplicate,
       coalesce(s.rows_with_issues, 0) AS rows_with_issues,
       coalesce(i.issue_count, 0) AS issue_count,
       coalesce(i.error_count, 0) AS error_count,
       f.rows_unknown_reference,
       f.rows_accepted::numeric / nullif(f.rows_received, 0) AS acceptance_rate,
       (f.rows_accepted - coalesce(s.rows_accepted_with_warnings, 0))::numeric
           / nullif(f.rows_received, 0) AS clean_rate,
       f.rows_rejected::numeric / nullif(f.rows_received, 0) AS rejection_rate,
       f.rows_duplicate::numeric / nullif(f.rows_received, 0) AS duplicate_rate
FROM warehouse.load_file AS f
JOIN reporting.current_batch USING (batch_id)
LEFT JOIN row_status AS s USING (source_file)
LEFT JOIN issue_count AS i USING (source_file);

-- Grain: source file x rule x column x severity. affected_rows counts
-- distinct source rows. A row with issues under several rules appears in
-- several rows of this view, so do not sum affected_rows across rules.
CREATE VIEW reporting.validation_issue_summary AS
SELECT i.source_file, i.rule_code, i.column_name,
       CASE WHEN i.is_blocking THEN 'error' ELSE 'warning' END AS severity,
       count(*) AS issue_count,
       count(DISTINCT i.source_row_number) AS affected_rows,
       count(DISTINCT i.source_row_number) FILTER (WHERE r.disposition = 'rejected')
           AS affected_rejected_rows
FROM warehouse.validation_issue AS i
JOIN reporting.current_batch USING (batch_id)
JOIN warehouse.load_row AS r USING (batch_id, source_file, source_row_number)
GROUP BY i.source_file, i.rule_code, i.column_name, i.is_blocking;

-- Grain: month x document type (the grain of the control totals).
-- bucket_status:
--   controlled      month covered by a control total
--   missing_control month inside the extract period without a control total
--   outside_period  parseable date outside the months the control file covers
--   unallocatable   date missing or unreadable; no month can be assigned
-- Only controlled buckets have unexplained differences; the others hold
-- rejected lines whose amounts are known but cannot be placed in their month.
CREATE VIEW reporting.sales_reconciliation AS
WITH current_rows AS (
    SELECT r.*
    FROM warehouse.sales_reconciliation AS r
    JOIN reporting.current_batch USING (batch_id)
), period AS (
    SELECT min(period_month) AS first_month, max(period_month) AS last_month
    FROM current_rows
    WHERE control_line_count IS NOT NULL
)
SELECT c.*,
       CASE WHEN c.period_month IS NULL THEN 'unallocatable'
            WHEN c.period_month NOT BETWEEN p.first_month AND p.last_month THEN 'outside_period'
            WHEN c.control_line_count IS NULL THEN 'missing_control'
            ELSE 'controlled'
       END AS bucket_status,
       abs(c.unexplained_line_difference) AS abs_unexplained_line_difference,
       abs(c.unexplained_quantity_difference) AS abs_unexplained_quantity_difference,
       abs(c.unexplained_net_difference) AS abs_unexplained_net_difference
FROM current_rows AS c
CROSS JOIN period AS p;

-- Grain: document type. Sums over all buckets of the current batch.
--   overall_unexplained = control - loaded - rejected, all buckets together;
--     independent of which month a rejected line landed in.
--   unexplained_signed / _abs = sum / sum of absolute values of the
--     bucket-level differences; abs shows offsetting errors that signed hides.
--   allocation_effect = unexplained_signed - overall_unexplained: known
--     amounts of rejected lines that could not be placed in their month.
--   residual_unexplained = overall_unexplained - implied values of
--     unreadable lines - arithmetic gap of mismatching lines: what the
--     rejected lines' own values do not account for. The same is done for
--     quantities, implied by gross / list price.
CREATE VIEW reporting.sales_reconciliation_totals AS
SELECT document_type,
       count(*) FILTER (WHERE bucket_status = 'controlled') AS controlled_months,
       count(*) FILTER (WHERE bucket_status = 'controlled' AND unexplained_net_difference <> 0)
           AS months_with_unexplained_net,
       sum(control_line_count) AS control_line_count,
       sum(control_quantity) AS control_quantity,
       sum(control_net_amount) AS control_net_amount,
       sum(raw_line_count) AS raw_line_count,
       sum(raw_net_amount) AS raw_net_amount,
       sum(duplicate_line_count) AS duplicate_line_count,
       sum(duplicate_net_amount) AS duplicate_net_amount,
       sum(rejected_line_count) AS rejected_line_count,
       sum(rejected_quantity) AS rejected_quantity,
       sum(rejected_net_amount) AS rejected_net_amount,
       sum(rejected_unparsed_lines) AS rejected_unparsed_lines,
       sum(rejected_unparsed_quantity_lines) AS rejected_unparsed_quantity_lines,
       sum(rejected_line_count) FILTER (WHERE bucket_status = 'unallocatable') AS unallocatable_lines,
       coalesce(sum(rejected_net_amount) FILTER (WHERE bucket_status = 'unallocatable'), 0)
           AS unallocatable_net_amount,
       sum(rejected_line_count) FILTER (WHERE bucket_status = 'outside_period') AS outside_period_lines,
       coalesce(sum(rejected_net_amount) FILTER (WHERE bucket_status = 'outside_period'), 0)
           AS outside_period_net_amount,
       sum(accepted_line_count) AS accepted_line_count,
       sum(accepted_net_amount) AS accepted_net_amount,
       sum(loaded_line_count) AS loaded_line_count,
       sum(loaded_quantity) AS loaded_quantity,
       sum(loaded_net_amount) AS loaded_net_amount,
       sum(load_net_difference) AS load_net_difference,
       sum(abs(load_net_difference)) AS abs_load_net_difference,
       sum(load_quantity_difference) AS load_quantity_difference,
       sum(unexplained_line_difference) AS unexplained_lines_signed,
       sum(unexplained_quantity_difference) AS unexplained_quantity_signed,
       sum(abs_unexplained_quantity_difference) AS unexplained_quantity_abs,
       sum(unexplained_net_difference) AS unexplained_net_signed,
       sum(abs_unexplained_net_difference) AS unexplained_net_abs,
       sum(control_quantity) - sum(loaded_quantity) - sum(rejected_quantity)
           AS overall_unexplained_quantity,
       sum(rejected_implied_quantity) AS rejected_implied_quantity,
       sum(rejected_quantity_arithmetic_gap) AS rejected_quantity_arithmetic_gap,
       sum(control_quantity) - sum(loaded_quantity) - sum(rejected_quantity)
           - sum(rejected_implied_quantity) - sum(rejected_quantity_arithmetic_gap)
           AS residual_unexplained_quantity,
       sum(control_net_amount) - sum(loaded_net_amount) - sum(rejected_net_amount)
           AS overall_unexplained_net,
       sum(unexplained_net_difference)
           - (sum(control_net_amount) - sum(loaded_net_amount) - sum(rejected_net_amount))
           AS allocation_effect_net,
       sum(rejected_implied_net_amount) AS rejected_implied_net_amount,
       sum(rejected_net_arithmetic_gap) AS rejected_net_arithmetic_gap,
       sum(control_net_amount) - sum(loaded_net_amount) - sum(rejected_net_amount)
           - sum(rejected_implied_net_amount) - sum(rejected_net_arithmetic_gap)
           AS residual_unexplained_net
FROM reporting.sales_reconciliation
GROUP BY document_type;

-- Grain: day x warehouse x product. Shipments in the stock snapshots against
-- invoiced quantities of loaded invoice lines; restocked returns against
-- credit notes with a saleable return reason (OVERSTOCK, WRONG_DELIVERY),
-- which the source books into stock on the credit note date. Each side is
-- aggregated to this grain before the full outer join. NULL means no row on
-- that side, which is not the same as zero.
-- check_status (first match wins):
--   unresolved_key   sales lines with an unknown product or warehouse (-1)
--   missing_snapshot sales without an accepted snapshot row
--   missing_sales    shipments without a loaded invoice line
--   quantity_mismatch both sides present, shipped <> invoiced
--   return_mismatch  shipments match, restocked returns differ
--   matched
CREATE VIEW reporting.inventory_sales_reconciliation AS
WITH sales AS (
    SELECT date_key, warehouse_key, product_key,
           sum(quantity) FILTER (WHERE document_type = 'INV') AS invoiced_quantity,
           -sum(quantity) FILTER (WHERE document_type = 'CRN'
                                  AND return_reason IN ('OVERSTOCK', 'WRONG_DELIVERY'))
               AS restocked_credit_quantity,
           count(*) AS sales_lines
    FROM warehouse.fact_sales
    GROUP BY date_key, warehouse_key, product_key
)
SELECT coalesce(i.date_key, s.date_key) AS date_key,
       coalesce(i.warehouse_key, s.warehouse_key) AS warehouse_key,
       coalesce(i.product_key, s.product_key) AS product_key,
       i.shipped_quantity,
       s.invoiced_quantity,
       i.shipped_quantity - coalesce(s.invoiced_quantity, 0) AS shipment_difference,
       i.returned_quantity,
       s.restocked_credit_quantity,
       i.returned_quantity - coalesce(s.restocked_credit_quantity, 0) AS return_difference,
       coalesce(s.sales_lines, 0) AS sales_lines,
       CASE WHEN s.product_key = -1 OR s.warehouse_key = -1 THEN 'unresolved_key'
            WHEN i.date_key IS NULL THEN 'missing_snapshot'
            WHEN i.shipped_quantity > 0 AND s.invoiced_quantity IS NULL THEN 'missing_sales'
            WHEN i.shipped_quantity <> coalesce(s.invoiced_quantity, 0) THEN 'quantity_mismatch'
            WHEN i.returned_quantity <> coalesce(s.restocked_credit_quantity, 0) THEN 'return_mismatch'
            ELSE 'matched'
       END AS check_status
FROM warehouse.fact_inventory_snapshot AS i
FULL JOIN sales AS s USING (date_key, warehouse_key, product_key);

-- Grain: month x market x channel x category, for every month with loaded
-- sales, targets, or target rows the load rejected. NULL actuals or targets
-- mean no row, not zero.
-- coverage_status (first match wins):
--   no_budget_for_month   the source sent no target row for this month at all
--   unassigned_actuals    sales with an unknown market, channel or category (-1)
--   target_rejected       the source sent a target for this cell, but the load
--                         rejected it (e.g. conflicting duplicate rows)
--   missing_target        the source sent no target for this cell
--   zero_target           target of 0 (achievement % undefined)
--   target_without_actuals target but no loaded sales
--   target_and_actuals
-- Rejected target rows are read from staging, which holds the current batch.
-- A month counts as budgeted when it has an accepted or a rejected target
-- row, so a month whose rows were all rejected is not "no budget".
-- is_comparable: the month is complete in the loaded data and the cell has a
-- target above zero with known keys. Only these cells belong in an
-- achievement %; coverage shows how much of actual revenue that leaves out.
CREATE VIEW reporting.target_coverage AS
WITH actuals AS (
    SELECT d.month_start_date, f.market_key, f.channel_key, p.category_key,
           sum(f.net_amount) AS actual_net_amount, sum(f.quantity) AS actual_quantity
    FROM warehouse.fact_sales AS f
    JOIN warehouse.dim_date AS d USING (date_key)
    JOIN warehouse.dim_product AS p USING (product_key)
    GROUP BY d.month_start_date, f.market_key, f.channel_key, p.category_key
), targets AS (
    SELECT d.full_date AS month_start_date, t.market_key, t.channel_key, t.category_key,
           t.target_net_amount, t.target_quantity
    FROM warehouse.fact_sales_target AS t
    JOIN warehouse.dim_date AS d USING (date_key)
), rejected_targets AS (
    SELECT DISTINCT to_date(s.target_month || '-01', 'YYYY-MM-DD') AS month_start_date,
           m.market_key, c.channel_key, g.category_key
    FROM staging.sales_targets AS s
    JOIN reporting.current_batch USING (batch_id)
    JOIN warehouse.load_row AS r USING (batch_id, source_file, source_row_number)
    LEFT JOIN warehouse.dim_market AS m ON m.market_code = s.market_code
    LEFT JOIN warehouse.dim_channel AS c ON c.channel_code = s.channel_code
    LEFT JOIN warehouse.dim_category AS g ON g.category_code = s.category_code
    WHERE r.disposition = 'rejected'
      AND s.target_month ~ '^\d{4}-(0[1-9]|1[0-2])$'
), budget_months AS (
    SELECT month_start_date FROM targets
    UNION
    SELECT month_start_date FROM rejected_targets
), cells AS (
    SELECT coalesce(a.month_start_date, t.month_start_date, r.month_start_date) AS month_start_date,
           coalesce(a.market_key, t.market_key, r.market_key) AS market_key,
           coalesce(a.channel_key, t.channel_key, r.channel_key) AS channel_key,
           coalesce(a.category_key, t.category_key, r.category_key) AS category_key,
           a.actual_net_amount, a.actual_quantity, t.target_net_amount, t.target_quantity,
           r.month_start_date IS NOT NULL AS has_rejected_target
    FROM actuals AS a
    FULL JOIN targets AS t USING (month_start_date, market_key, channel_key, category_key)
    FULL JOIN (SELECT * FROM rejected_targets
               WHERE market_key IS NOT NULL AND channel_key IS NOT NULL
                 AND category_key IS NOT NULL) AS r
        USING (month_start_date, market_key, channel_key, category_key)
)
SELECT to_char(c.month_start_date, 'YYYYMMDD')::integer AS date_key,
       c.month_start_date, c.market_key, c.channel_key, c.category_key,
       c.actual_net_amount, c.actual_quantity, c.target_net_amount, c.target_quantity,
       c.month_start_date <= v.last_complete_month_start AS is_complete_month,
       status.coverage_status,
       c.month_start_date <= v.last_complete_month_start
           AND status.coverage_status IN ('target_and_actuals', 'target_without_actuals')
           AS is_comparable
FROM cells AS c
CROSS JOIN reporting.sales_coverage AS v
CROSS JOIN LATERAL (
    SELECT CASE
        WHEN c.month_start_date NOT IN (SELECT month_start_date FROM budget_months)
            THEN 'no_budget_for_month'
        WHEN c.market_key = -1 OR c.channel_key = -1 OR c.category_key = -1 THEN 'unassigned_actuals'
        WHEN c.target_net_amount IS NULL AND c.has_rejected_target THEN 'target_rejected'
        WHEN c.target_net_amount IS NULL THEN 'missing_target'
        WHEN c.target_net_amount = 0 THEN 'zero_target'
        WHEN c.actual_net_amount IS NULL THEN 'target_without_actuals'
        ELSE 'target_and_actuals'
    END AS coverage_status
) AS status;

-- Grain: warehouse x product x month. expected_days are the days from the
-- product's first snapshot in that warehouse to the last snapshot date of
-- the batch; a day without a row is missing, not zero stock.
CREATE VIEW reporting.inventory_coverage AS
WITH series AS (
    SELECT warehouse_key, product_key, min(date_key) AS first_date_key
    FROM warehouse.fact_inventory_snapshot
    GROUP BY warehouse_key, product_key
), bounds AS (
    SELECT max(d.full_date) AS last_date
    FROM warehouse.fact_inventory_snapshot AS i
    JOIN warehouse.dim_date AS d USING (date_key)
), expected AS (
    SELECT s.warehouse_key, s.product_key, d.month_start_date, count(*) AS expected_days
    FROM series AS s
    JOIN warehouse.dim_date AS first_day ON first_day.date_key = s.first_date_key
    CROSS JOIN bounds AS b
    JOIN warehouse.dim_date AS d ON d.full_date BETWEEN first_day.full_date AND b.last_date
    GROUP BY s.warehouse_key, s.product_key, d.month_start_date
), observed AS (
    SELECT i.warehouse_key, i.product_key, d.month_start_date,
           count(*) AS snapshot_days,
           count(*) FILTER (WHERE i.closing_quantity = 0) AS zero_stock_days
    FROM warehouse.fact_inventory_snapshot AS i
    JOIN warehouse.dim_date AS d USING (date_key)
    GROUP BY i.warehouse_key, i.product_key, d.month_start_date
)
SELECT e.warehouse_key, e.product_key, e.month_start_date,
       to_char(e.month_start_date, 'YYYYMMDD')::integer AS date_key,
       e.expected_days,
       coalesce(o.snapshot_days, 0) AS snapshot_days,
       e.expected_days - coalesce(o.snapshot_days, 0) AS missing_days,
       coalesce(o.zero_stock_days, 0) AS zero_stock_days
FROM expected AS e
LEFT JOIN observed AS o USING (warehouse_key, product_key, month_start_date);
