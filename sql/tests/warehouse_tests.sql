-- Constraint and behaviour tests for a freshly initialised warehouse.
--
--   psql -d <name>_test -v ON_ERROR_STOP=1 -f sql/tests/warehouse_tests.sql
--
-- Runs in one transaction that is rolled back, and refuses to run unless the
-- database name ends in _test. Any failed assertion stops the script with an
-- error; the last line printed on success is "all warehouse tests passed".

\set QUIET on
\set VERBOSITY terse
\pset tuples_only on
\pset format unaligned
BEGIN;

DO $$
BEGIN
    IF current_database() NOT LIKE '%\_test' THEN
        RAISE EXCEPTION 'refusing to run tests in database %', current_database();
    END IF;
END $$;

-- Runs a statement that must fail with the given SQLSTATE.
CREATE FUNCTION pg_temp.expect_error(label text, expected_state text, statement text)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    BEGIN
        EXECUTE statement;
    EXCEPTION WHEN OTHERS THEN
        IF SQLSTATE <> expected_state THEN
            RAISE EXCEPTION 'FAIL %: expected SQLSTATE %, got % (%)',
                label, expected_state, SQLSTATE, SQLERRM;
        END IF;
        RETURN;
    END;
    RAISE EXCEPTION 'FAIL %: statement succeeded', label;
END $$;

CREATE FUNCTION pg_temp.expect(label text, condition boolean)
RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    IF condition IS NOT TRUE THEN
        RAISE EXCEPTION 'FAIL %', label;
    END IF;
END $$;

-- Schema initialisation ------------------------------------------------------

SELECT pg_temp.expect('11 staging tables', count(*) = 11)
FROM information_schema.tables WHERE table_schema = 'staging' AND table_type = 'BASE TABLE';
SELECT pg_temp.expect('16 warehouse tables', count(*) = 16)
FROM information_schema.tables WHERE table_schema = 'warehouse' AND table_type = 'BASE TABLE';
SELECT pg_temp.expect('20 reporting views', count(*) = 20)
FROM information_schema.views WHERE table_schema = 'reporting';
SELECT pg_temp.expect('dim_date covers 2020-2030 without gaps',
                      count(*) = date '2030-12-31' - date '2020-01-01' + 1
                      AND min(full_date) = '2020-01-01' AND max(full_date) = '2030-12-31')
FROM warehouse.dim_date;
SELECT pg_temp.expect('dim_date attributes', date_key = 20240229 AND quarter = 1
                      AND month_start_date = '2024-02-01' AND iso_day_of_week = 4 AND is_working_day)
FROM warehouse.dim_date WHERE full_date = '2024-02-29';

-- Unknown members -------------------------------------------------------------

SELECT pg_temp.expect('unknown market', EXISTS (SELECT FROM warehouse.dim_market WHERE market_key = -1));
SELECT pg_temp.expect('unknown channel', EXISTS (SELECT FROM warehouse.dim_channel WHERE channel_key = -1));
SELECT pg_temp.expect('unknown category', EXISTS (SELECT FROM warehouse.dim_category WHERE category_key = -1));
SELECT pg_temp.expect('unknown product', EXISTS (SELECT FROM warehouse.dim_product WHERE product_key = -1));
SELECT pg_temp.expect('unknown warehouse', EXISTS (SELECT FROM warehouse.dim_warehouse WHERE warehouse_key = -1));
SELECT pg_temp.expect('unknown customer', EXISTS (SELECT FROM warehouse.dim_customer WHERE customer_key = -1));
SELECT pg_temp.expect('no unknown date', NOT EXISTS (SELECT FROM warehouse.dim_date WHERE date_key = -1));
SELECT pg_temp.expect_error('other negative keys are reserved', '23514',
    $q$INSERT INTO warehouse.dim_channel VALUES (-2, 'X', 'X')$q$);
SELECT pg_temp.expect_error('real product needs units per case', '23514',
    $q$INSERT INTO warehouse.dim_product (sku_code, product_name, brand_name, category_key,
       pack_size, units_per_case, launch_date) VALUES ('SKU-X', 'X', 'X', -1, '1 l', NULL, '2020-01-01')$q$);
SELECT pg_temp.expect_error('dim_date key must match the date', '23514',
    $q$INSERT INTO warehouse.dim_date VALUES (20310102, '2031-01-01', 2031, 1, 1, 'January',
       '2031-01-01', 2031, 1, 3, true)$q$);

-- Staging keeps dirty values ---------------------------------------------------

INSERT INTO warehouse.load_batch (input_sha256) VALUES (repeat('a', 64));
CREATE TEMP TABLE b AS SELECT max(batch_id) AS id FROM warehouse.load_batch;

INSERT INTO staging.sales_lines (batch_id, source_file, source_row_number, document_type,
    document_number, line_number, document_date, customer_code, sku_code, warehouse_code,
    quantity, unit_list_price, gross_amount, discount_amount, net_amount, currency_code)
SELECT id, 'sales_lines.csv', 1, 'INV', 'INV-2024-000001', '1', '2024-02-30', '', 'SKU-999999',
       'WH-DE01', '-672', 'abc', '1162.56', '149.97', '1013.59', 'EUR' FROM b
UNION ALL
SELECT id, 'sales_lines.csv', 2, 'INV', 'INV-2024-000001', '1', '2034-01-02', NULL, NULL,
       NULL, '0', NULL, NULL, NULL, NULL, NULL FROM b;
INSERT INTO staging.inventory_snapshots (batch_id, source_file, source_row_number,
    snapshot_date, warehouse_code, sku_code, opening_qty, received_qty, returned_qty,
    shipped_qty, closing_qty)
SELECT id, 'inventory_snapshots.csv', 1, '2024-01-01', 'WH-DE01', 'SKU-100001', '10', '0', '0', '0', '-5' FROM b;
INSERT INTO staging.sales_targets (batch_id, source_file, source_row_number, target_month,
    market_code, channel_code, category_code, target_net_revenue, target_quantity)
SELECT id, 'sales_targets.csv', r, '2024-01', 'DE', 'HSM', 'SNK', '100.00', '10'
FROM b, generate_series(1, 2) AS r;
SELECT pg_temp.expect('dirty rows kept as text',
    (SELECT count(*) FROM staging.sales_lines) = 2
    AND (SELECT document_date FROM staging.sales_lines WHERE source_row_number = 1) = '2024-02-30'
    AND (SELECT quantity FROM staging.sales_lines WHERE source_row_number = 1) = '-672'
    AND (SELECT closing_qty FROM staging.inventory_snapshots) = '-5'
    AND (SELECT count(*) FROM staging.sales_targets) = 2);
SELECT pg_temp.expect_error('staging row identity is unique', '23505',
    $q$INSERT INTO staging.sales_lines (batch_id, source_file, source_row_number)
       SELECT id, 'sales_lines.csv', 1 FROM b$q$);

-- Master data for the fact tests ----------------------------------------------

INSERT INTO warehouse.dim_market (market_code, market_name, region, currency_code)
VALUES ('DE', 'Germany', 'Central', 'EUR');
INSERT INTO warehouse.dim_channel (channel_code, channel_name) VALUES ('HSM', 'Supermarkets');
INSERT INTO warehouse.dim_category (category_code, category_name) VALUES ('SNK', 'Salty Snacks');
INSERT INTO warehouse.dim_warehouse (warehouse_code, warehouse_name, city, market_key)
SELECT 'WH-DE01', 'Hamburg Distribution Centre', 'Hamburg', market_key
FROM warehouse.dim_market WHERE market_code = 'DE';
INSERT INTO warehouse.dim_customer (customer_code, customer_name, customer_tier, market_key,
    channel_key, warehouse_key)
SELECT 'C10001', 'Supermarket Retailer DE-01', 'B', m.market_key, c.channel_key, w.warehouse_key
FROM warehouse.dim_market m, warehouse.dim_channel c, warehouse.dim_warehouse w
WHERE m.market_code = 'DE' AND c.channel_code = 'HSM' AND w.warehouse_code = 'WH-DE01';
INSERT INTO warehouse.dim_product (sku_code, product_name, brand_name, category_key,
    pack_size, units_per_case, launch_date)
SELECT 'SKU-100008', 'Alpha Salted Crisps 150 g', 'Alpha', category_key, '150 g', 12, '2019-01-01'
FROM warehouse.dim_category WHERE category_code = 'SNK';
SELECT pg_temp.expect('surrogate keys are positive', product_key > 0)
FROM warehouse.dim_product WHERE sku_code = 'SKU-100008';

CREATE TEMP VIEW k AS
SELECT (SELECT id FROM b) AS batch,
       (SELECT customer_key FROM warehouse.dim_customer WHERE customer_code = 'C10001') AS cust,
       (SELECT product_key FROM warehouse.dim_product WHERE sku_code = 'SKU-100008') AS prod,
       (SELECT warehouse_key FROM warehouse.dim_warehouse WHERE warehouse_code = 'WH-DE01') AS wh,
       (SELECT market_key FROM warehouse.dim_market WHERE market_code = 'DE') AS mkt,
       (SELECT channel_key FROM warehouse.dim_channel WHERE channel_code = 'HSM') AS chan,
       (SELECT category_key FROM warehouse.dim_category WHERE category_code = 'SNK') AS cat;

-- Standard cost history ---------------------------------------------------------

INSERT INTO warehouse.product_standard_cost
SELECT prod, date '2023-01-01', date '2025-05-31', 0.92, batch FROM k
UNION ALL
SELECT prod, date '2025-06-01', date '9999-12-31', 0.95, batch FROM k;
SELECT pg_temp.expect('cost on date picks the period containing it',
    (SELECT standard_unit_cost FROM warehouse.product_standard_cost, k
     WHERE product_key = prod AND valid_from <= '2025-06-01'
     ORDER BY valid_from DESC LIMIT 1) = 0.95);
SELECT pg_temp.expect_error('duplicate cost key', '23505',
    $q$INSERT INTO warehouse.product_standard_cost SELECT prod, '2023-01-01', '2023-01-31', 1, batch FROM k$q$);
SELECT pg_temp.expect_error('overlapping cost periods', '23P01',
    $q$INSERT INTO warehouse.product_standard_cost SELECT prod, '2024-01-01', '2024-01-31', 1, batch FROM k$q$);
SELECT pg_temp.expect_error('cost period ends before it starts', '23514',
    $q$INSERT INTO warehouse.product_standard_cost SELECT prod, '2022-05-01', '2022-04-30', 1, batch FROM k$q$);
SELECT pg_temp.expect_error('negative standard cost', '23514',
    $q$INSERT INTO warehouse.product_standard_cost SELECT prod, '2022-01-01', '2022-01-31', -1, batch FROM k$q$);

-- Sales facts ------------------------------------------------------------------

-- A credit note may be inserted before its invoice within one transaction.
SET CONSTRAINTS ALL DEFERRED;
INSERT INTO warehouse.fact_sales (document_number, line_number, document_type, date_key,
    customer_key, product_key, warehouse_key, market_key, channel_key, quantity,
    unit_list_price, gross_amount, discount_amount, net_amount, unit_standard_cost,
    cogs_amount, return_reason, original_document_number, original_line_number, batch_id)
SELECT 'CRN-2023-000001', 1, 'CRN', 20230115, cust, prod, wh, mkt, chan, -24,
       1.73, -41.52, -5.35, -36.17, 0.92, -22.08, 'OVERSTOCK', 'INV-2023-000001', 1, batch FROM k;
INSERT INTO warehouse.fact_sales (document_number, line_number, document_type, date_key,
    customer_key, product_key, warehouse_key, market_key, channel_key, quantity,
    unit_list_price, gross_amount, discount_amount, net_amount, unit_standard_cost,
    cogs_amount, promotion_code, batch_id)
SELECT 'INV-2023-000001', 1, 'INV', 20230102, cust, prod, wh, mkt, chan, 672,
       1.73, 1162.56, 149.97, 1012.59, 0.92, 618.24, NULL, batch FROM k;
SET CONSTRAINTS ALL IMMEDIATE;

SELECT pg_temp.expect('invoice and credit note stored with signed amounts',
    (SELECT sum(quantity) FROM warehouse.fact_sales) = 648
    AND (SELECT sum(net_amount) FROM warehouse.fact_sales) = 976.42
    AND (SELECT gross_profit_amount FROM warehouse.fact_sales WHERE document_type = 'INV') = 394.35
    AND (SELECT gross_profit_amount FROM warehouse.fact_sales WHERE document_type = 'CRN') = -14.09);

-- Unknown customer and product codes load against -1 (an issue is logged).
INSERT INTO warehouse.fact_sales (document_number, line_number, document_type, date_key,
    customer_key, product_key, warehouse_key, market_key, channel_key, quantity,
    unit_list_price, gross_amount, discount_amount, net_amount, unit_standard_cost,
    cogs_amount, batch_id)
SELECT 'INV-2023-000002', 1, 'INV', 20230103, -1, -1, wh, -1, -1, 10,
       2.00, 20.00, 0.00, 20.00, 1.00, 10.00, batch FROM k;

CREATE TEMP VIEW sales_insert AS SELECT $q$
    INSERT INTO warehouse.fact_sales (document_number, line_number, document_type, date_key,
        customer_key, product_key, warehouse_key, market_key, channel_key, quantity,
        unit_list_price, gross_amount, discount_amount, net_amount, unit_standard_cost,
        cogs_amount, return_reason, original_document_number, original_line_number, batch_id)
    SELECT %L, %s, %L, %s, cust, prod, wh, mkt, chan, %s, %s, %s, %s, %s, 0.92, %s,
           %L, %L, %s, batch FROM k$q$ AS template;

SELECT pg_temp.expect_error('duplicate sales line', '23505', format(template,
    'INV-2023-000001', 1, 'INV', 20230102, 1, 1.73, 1.73, 0, 1.73, 0.92, NULL, NULL, 'NULL')) FROM sales_insert;
SELECT pg_temp.expect_error('invoice with negative quantity', '23514', format(template,
    'INV-2023-000009', 1, 'INV', 20230102, -1, 1.73, -1.73, 0, -1.73, -0.92, NULL, NULL, 'NULL')) FROM sales_insert;
SELECT pg_temp.expect_error('gross not quantity x price', '23514', format(template,
    'INV-2023-000009', 1, 'INV', 20230102, 2, 1.73, 3.50, 0, 3.50, 1.84, NULL, NULL, 'NULL')) FROM sales_insert;
SELECT pg_temp.expect_error('net not gross - discount', '23514', format(template,
    'INV-2023-000009', 1, 'INV', 20230102, 1, 1.73, 1.73, 0.10, 1.73, 0.92, NULL, NULL, 'NULL')) FROM sales_insert;
SELECT pg_temp.expect_error('cogs not quantity x unit cost', '23514', format(template,
    'INV-2023-000009', 1, 'INV', 20230102, 1, 1.73, 1.73, 0, 1.73, 0.90, NULL, NULL, 'NULL')) FROM sales_insert;
SELECT pg_temp.expect_error('invoice discount above gross', '23514', format(template,
    'INV-2023-000009', 1, 'INV', 20230102, 1, 1.73, 1.73, 2.00, -0.27, 0.92, NULL, NULL, 'NULL')) FROM sales_insert;
SELECT pg_temp.expect_error('credit note with positive quantity', '23514', format(template,
    'CRN-2023-000009', 1, 'CRN', 20230120, 1, 1.73, 1.73, 0, 1.73, 0.92, 'DAMAGED', 'INV-2023-000001', 1)) FROM sales_insert;
SELECT pg_temp.expect_error('credit note without original line', '23514', format(template,
    'CRN-2023-000009', 1, 'CRN', 20230120, -1, 1.73, -1.73, 0, -1.73, -0.92, 'DAMAGED', NULL, 'NULL')) FROM sales_insert;
SELECT pg_temp.expect_error('credit note to a missing invoice line', '23503', format(template,
    'CRN-2023-000009', 1, 'CRN', 20230120, -1, 1.73, -1.73, 0, -1.73, -0.92, 'DAMAGED', 'INV-2023-999999', 1)) FROM sales_insert;
SELECT pg_temp.expect_error('date outside dim_date', '23503', format(template,
    'INV-2023-000009', 1, 'INV', 20350101, 1, 1.73, 1.73, 0, 1.73, 0.92, NULL, NULL, 'NULL')) FROM sales_insert;
SELECT pg_temp.expect_error('unknown return reason', '23514', format(template,
    'CRN-2023-000009', 1, 'CRN', 20230120, -1, 1.73, -1.73, 0, -1.73, -0.92, 'LOST', 'INV-2023-000001', 1)) FROM sales_insert;

-- Inventory facts --------------------------------------------------------------

INSERT INTO warehouse.fact_inventory_snapshot (date_key, warehouse_key, product_key, market_key,
    opening_quantity, received_quantity, returned_quantity, shipped_quantity,
    closing_quantity, unit_standard_cost, batch_id)
SELECT 20230102, wh, prod, mkt, 700, 0, 0, 672, 28, 0.92, batch FROM k
UNION ALL
SELECT 20230103, wh, prod, mkt, 28, 0, 0, 28, 0, 0.92, batch FROM k;  -- zero stock is kept
SELECT pg_temp.expect('stock value and zero-stock row',
    (SELECT stock_value_amount FROM warehouse.fact_inventory_snapshot WHERE date_key = 20230102) = 25.76
    AND (SELECT closing_quantity FROM warehouse.fact_inventory_snapshot WHERE date_key = 20230103) = 0);

CREATE TEMP VIEW stock_insert AS SELECT $q$
    INSERT INTO warehouse.fact_inventory_snapshot (date_key, warehouse_key, product_key,
        market_key, opening_quantity, received_quantity, returned_quantity, shipped_quantity,
        closing_quantity, unit_standard_cost, batch_id)
    SELECT %s, wh, %s, mkt, %s, %s, %s, %s, %s, 0.92, batch FROM k$q$ AS template;

SELECT pg_temp.expect_error('duplicate snapshot key', '23505',
    format(template, 20230102, 'prod', 0, 0, 0, 0, 0)) FROM stock_insert;
SELECT pg_temp.expect_error('negative closing stock', '23514',
    format(template, 20230104, 'prod', 0, 0, 0, 5, -5)) FROM stock_insert;
SELECT pg_temp.expect_error('broken stock balance', '23514',
    format(template, 20230104, 'prod', 10, 0, 0, 5, 6)) FROM stock_insert;
SELECT pg_temp.expect_error('unknown product in a snapshot', '23514',
    format(template, 20230104, -1, 0, 0, 0, 0, 0)) FROM stock_insert;

-- Targets ----------------------------------------------------------------------

INSERT INTO warehouse.fact_sales_target
SELECT 20240101, mkt, chan, cat, 1451.00, 874, batch FROM k
UNION ALL
SELECT 20240201, mkt, chan, cat, 0.00, 0, batch FROM k;  -- a genuine zero target
SELECT pg_temp.expect('zero target stored, missing month absent',
    (SELECT target_net_amount FROM warehouse.fact_sales_target WHERE date_key = 20240201) = 0
    AND NOT EXISTS (SELECT FROM warehouse.fact_sales_target WHERE date_key = 20240301));

CREATE TEMP VIEW target_insert AS SELECT $q$
    INSERT INTO warehouse.fact_sales_target SELECT %s, %s, chan, cat, %s, 1, batch FROM k$q$
    AS template;

SELECT pg_temp.expect_error('duplicate target key', '23505',
    format(template, 20240101, 'mkt', 1)) FROM target_insert;
SELECT pg_temp.expect_error('target not on a month start', '23514',
    format(template, 20240115, 'mkt', 1)) FROM target_insert;
SELECT pg_temp.expect_error('negative target', '23514',
    format(template, 20240301, 'mkt', -1)) FROM target_insert;
SELECT pg_temp.expect_error('unknown market in a target', '23514',
    format(template, 20240301, -1, 1)) FROM target_insert;

-- Load control -----------------------------------------------------------------

INSERT INTO warehouse.load_file (batch_id, source_file, file_sha256)
SELECT id, 'sales_lines.csv', repeat('0', 64) FROM b;
INSERT INTO warehouse.load_row SELECT id, 'sales_lines.csv', 1, 'rejected' FROM b;
INSERT INTO warehouse.validation_issue (batch_id, source_file, source_row_number,
    rule_code, column_name, raw_value, is_blocking)
SELECT id, 'sales_lines.csv', 1, 'invalid_date', 'document_date', '2024-02-30', true FROM b
UNION ALL
SELECT id, 'sales_lines.csv', 1, 'missing_value', 'customer_code', '', true FROM b;
UPDATE warehouse.load_file SET rows_received = 3, rows_accepted = 1, rows_rejected = 1,
    rows_duplicate = 1 WHERE source_file = 'sales_lines.csv';
SELECT pg_temp.expect('row with two issues counts once as rejected',
    (SELECT count(*) FROM warehouse.validation_issue) = 2
    AND (SELECT count(*) FROM warehouse.load_row WHERE disposition = 'rejected') = 1);

SELECT pg_temp.expect_error('row counts must add up', '23514',
    $q$UPDATE warehouse.load_file SET rows_received = 4 WHERE source_file = 'sales_lines.csv'$q$);
SELECT pg_temp.expect_error('unknown references count only accepted rows', '23514',
    $q$UPDATE warehouse.load_file SET rows_unknown_reference = 2 WHERE source_file = 'sales_lines.csv'$q$);
SELECT pg_temp.expect_error('row disposition needs its file', '23503',
    $q$INSERT INTO warehouse.load_row SELECT id, 'other.csv', 1, 'rejected' FROM b$q$);
SELECT pg_temp.expect_error('one disposition per source row', '23505',
    $q$INSERT INTO warehouse.load_row SELECT id, 'sales_lines.csv', 1, 'accepted' FROM b$q$);
SELECT pg_temp.expect_error('unknown disposition', '23514',
    $q$INSERT INTO warehouse.load_row SELECT id, 'sales_lines.csv', 2, 'fixed' FROM b$q$);
SELECT pg_temp.expect_error('issue needs a row disposition', '23503',
    $q$INSERT INTO warehouse.validation_issue (batch_id, source_file, source_row_number,
       rule_code, is_blocking) SELECT id, 'sales_lines.csv', 5, 'x', true FROM b$q$);
SELECT pg_temp.expect_error('running batch has no finish time', '23514',
    $q$UPDATE warehouse.load_batch SET finished_at = now()$q$);
SELECT pg_temp.expect_error('failed batch needs an error message', '23514',
    $q$UPDATE warehouse.load_batch SET status = 'failed', finished_at = now()$q$);

-- Reconciliation: control 1000.00 (100 units) posted; extract has 1050.00
-- incl. a 50.00 duplicate; 150.00 rejected; 850.00 loaded.
INSERT INTO warehouse.sales_reconciliation (batch_id, period_month, document_type,
    control_line_count, control_quantity, control_net_amount, raw_line_count, raw_quantity,
    raw_net_amount, duplicate_line_count, duplicate_quantity, duplicate_net_amount,
    rejected_line_count, rejected_quantity, rejected_net_amount, rejected_unparsed_lines,
    rejected_unparsed_quantity_lines, rejected_implied_net_amount, rejected_net_arithmetic_gap,
    rejected_implied_quantity, rejected_quantity_arithmetic_gap,
    loaded_line_count, loaded_quantity, loaded_net_amount)
SELECT id, date '2024-01-01', 'INV', 10, 100, 1000.00, 11, 105, 1050.00, 1, 5, 50.00,
       2, 15, 150.00, 0, 0, 0, 0, 0, 0, 8, 85, 850.00 FROM b
UNION ALL
SELECT id, NULL::date, 'INV', NULL::integer, NULL::bigint, NULL::numeric, 1, 2, 20.00, 0, 0, 0,
       1, 2, 20.00, 0, 0, 0, 0, 0, 0, 0, 0, 0 FROM b;
SELECT pg_temp.expect('reconciliation equations',
    accepted_line_count = 8 AND accepted_quantity = 85 AND accepted_net_amount = 850.00
    AND load_net_difference = 0 AND load_quantity_difference = 0
    AND unexplained_line_difference = 0 AND unexplained_quantity_difference = 0
    AND unexplained_net_difference = 0)
FROM warehouse.sales_reconciliation WHERE period_month = '2024-01-01';
SELECT pg_temp.expect('no control total gives no unexplained figure',
    unexplained_net_difference IS NULL AND unexplained_quantity_difference IS NULL)
FROM warehouse.sales_reconciliation WHERE period_month IS NULL;
CREATE TEMP VIEW recon_insert AS SELECT $q$
    INSERT INTO warehouse.sales_reconciliation (batch_id, period_month, document_type,
       raw_line_count, raw_quantity, raw_net_amount, duplicate_line_count, duplicate_quantity,
       duplicate_net_amount, rejected_line_count, rejected_quantity, rejected_net_amount,
       rejected_unparsed_lines, rejected_unparsed_quantity_lines, rejected_implied_net_amount,
       rejected_net_arithmetic_gap, rejected_implied_quantity, rejected_quantity_arithmetic_gap,
       loaded_line_count, loaded_quantity, loaded_net_amount)
    SELECT id, %s, 'INV', 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0 FROM b$q$ AS template;
SELECT pg_temp.expect_error('one unparsed-date bucket per batch and type', '23505',
    format(template, 'NULL::date')) FROM recon_insert;
SELECT pg_temp.expect_error('reconciliation month must be a month start', '23514',
    format(template, $d$date '2024-02-15'$d$)) FROM recon_insert;

-- Reporting views ----------------------------------------------------------------

-- Current-snapshot views read only the latest succeeded batch.
UPDATE warehouse.load_batch SET status = 'succeeded', finished_at = clock_timestamp();

SELECT pg_temp.expect('fact views keep table grain',
    (SELECT count(*) FROM reporting.fact_sales) = (SELECT count(*) FROM warehouse.fact_sales)
    AND (SELECT count(*) FROM reporting.fact_inventory_snapshot)
        = (SELECT count(*) FROM warehouse.fact_inventory_snapshot)
    AND (SELECT count(*) FROM reporting.fact_sales_target)
        = (SELECT count(*) FROM warehouse.fact_sales_target));
SELECT pg_temp.expect('dimension views keep one row per member',
    (SELECT count(*) FROM reporting.dim_customer) = (SELECT count(*) FROM warehouse.dim_customer)
    AND (SELECT count(*) FROM reporting.dim_warehouse) = (SELECT count(*) FROM warehouse.dim_warehouse));
SELECT pg_temp.expect('credit note flagged as return',
    (SELECT count(*) FROM reporting.fact_sales WHERE is_return) = 1);
SELECT pg_temp.expect('last complete month before a partial month',
    last_sales_date = '2023-01-15' AND last_complete_month_start = '2022-12-01')
FROM reporting.sales_coverage;
SELECT pg_temp.expect('load views',
    (SELECT rows_rejected FROM reporting.load_file_status) = 1
    AND (SELECT count(*) FROM reporting.sales_reconciliation) = 2);

ROLLBACK;
\echo all warehouse tests passed
