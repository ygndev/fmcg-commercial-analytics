-- The Power BI interface. Each view keeps the grain of one warehouse table;
-- facts are never joined to each other. Technical columns (batch_id) and
-- keys that would create a second relationship path are left out.

CREATE VIEW reporting.dim_date AS
SELECT date_key, full_date, year, quarter, month, month_name, month_start_date,
       iso_year, iso_week, iso_day_of_week, is_working_day
FROM warehouse.dim_date;

CREATE VIEW reporting.dim_market AS
SELECT market_key, market_code, market_name, region, currency_code
FROM warehouse.dim_market;

CREATE VIEW reporting.dim_channel AS
SELECT channel_key, channel_code, channel_name
FROM warehouse.dim_channel;

CREATE VIEW reporting.dim_category AS
SELECT category_key, category_code, category_name
FROM warehouse.dim_category;

-- No category name here: category slicers must use dim_category so that
-- they filter targets as well as sales and stock.
CREATE VIEW reporting.dim_product AS
SELECT product_key, sku_code, product_name, brand_name, category_key,
       pack_size, units_per_case, launch_date
FROM warehouse.dim_product;

-- Market as a label only; relate dim_market to the facts, not to this view.
CREATE VIEW reporting.dim_warehouse AS
SELECT w.warehouse_key, w.warehouse_code, w.warehouse_name, w.city,
       m.market_code AS supplied_market_code
FROM warehouse.dim_warehouse AS w
JOIN warehouse.dim_market AS m USING (market_key);

-- Current market and channel as labels. The facts carry the market and
-- channel valid at transaction time; use those for slicing.
CREATE VIEW reporting.dim_customer AS
SELECT c.customer_key, c.customer_code, c.customer_name, c.customer_tier,
       m.market_code AS current_market_code,
       ch.channel_code AS current_channel_code
FROM warehouse.dim_customer AS c
JOIN warehouse.dim_market AS m USING (market_key)
JOIN warehouse.dim_channel AS ch USING (channel_key);

-- Grain: one invoice or credit note line. All amounts are additive.
CREATE VIEW reporting.fact_sales AS
SELECT document_number, line_number, document_type,
       document_type = 'CRN' AS is_return,
       date_key, customer_key, product_key, warehouse_key, market_key, channel_key,
       quantity, unit_list_price, gross_amount, discount_amount, net_amount,
       unit_standard_cost, cogs_amount, gross_profit_amount,
       promotion_code, return_reason, original_document_number, original_line_number
FROM warehouse.fact_sales;

-- Grain: day x warehouse x SKU. Quantities and stock value are
-- semi-additive: sum across warehouses and products, but take the last
-- snapshot in a period instead of summing over dates.
CREATE VIEW reporting.fact_inventory_snapshot AS
SELECT date_key, warehouse_key, product_key, market_key,
       opening_quantity, received_quantity, returned_quantity, shipped_quantity,
       closing_quantity, unit_standard_cost, stock_value_amount
FROM warehouse.fact_inventory_snapshot;

-- Grain: month x market x channel x category; date_key is the month start.
CREATE VIEW reporting.fact_sales_target AS
SELECT date_key, market_key, channel_key, category_key, target_net_amount, target_quantity
FROM warehouse.fact_sales_target;

-- One row: the loaded sales period and the last complete month in it.
-- Target comparisons are limited to months up to last_complete_month_start.
CREATE VIEW reporting.sales_coverage AS
SELECT min(d.full_date) AS first_sales_date,
       max(d.full_date) AS last_sales_date,
       (date_trunc('month', max(d.full_date) + 1) - interval '1 month')::date
           AS last_complete_month_start
FROM warehouse.fact_sales AS f
JOIN warehouse.dim_date AS d USING (date_key);

-- Grain: one source file in one load batch.
CREATE VIEW reporting.load_file_status AS
SELECT b.batch_id, b.status AS batch_status, b.started_at, b.finished_at,
       f.source_file, f.rows_received, f.rows_accepted, f.rows_rejected,
       f.rows_duplicate, f.rows_unknown_reference
FROM warehouse.load_file AS f
JOIN warehouse.load_batch AS b USING (batch_id);

-- Grain: batch x month x document type.
CREATE VIEW reporting.sales_reconciliation AS
SELECT r.*, b.status AS batch_status
FROM warehouse.sales_reconciliation AS r
JOIN warehouse.load_batch AS b USING (batch_id);
