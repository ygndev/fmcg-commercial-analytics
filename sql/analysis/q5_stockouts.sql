-- Q5. Which products run out of stock most often?
-- Per product and warehouse over the loaded period: observed snapshot days,
-- zero-stock days and their rate, and stockout episodes (runs of
-- consecutive zero-stock days; a missing day ends a run). Missing days come
-- from reporting.inventory_coverage and are not counted as zero stock.
-- Series with fewer than 180 observed days are left out, because their
-- rates are unstable. Top 15 by out-of-stock rate.
WITH days AS (
    SELECT i.warehouse_key, i.product_key, d.full_date, i.closing_quantity = 0 AS is_zero,
           lag(d.full_date) OVER w AS previous_date,
           lag(i.closing_quantity = 0) OVER w AS previous_zero
    FROM warehouse.fact_inventory_snapshot AS i
    JOIN warehouse.dim_date AS d USING (date_key)
    WINDOW w AS (PARTITION BY i.warehouse_key, i.product_key ORDER BY d.full_date)
), series AS (
    SELECT warehouse_key, product_key,
           count(*) AS snapshot_days,
           count(*) FILTER (WHERE is_zero) AS zero_stock_days,
           count(*) FILTER (WHERE is_zero AND (previous_zero IS NOT TRUE
                                               OR previous_date <> full_date - 1)) AS stockout_episodes
    FROM days
    GROUP BY warehouse_key, product_key
), missing AS (
    SELECT warehouse_key, product_key, sum(missing_days) AS missing_days
    FROM reporting.inventory_coverage
    GROUP BY warehouse_key, product_key
)
SELECT p.sku_code, p.product_name, g.category_code, w.warehouse_code,
       s.snapshot_days, s.zero_stock_days, s.stockout_episodes,
       round(s.zero_stock_days::numeric / s.snapshot_days, 6) AS out_of_stock_rate,
       round(s.zero_stock_days::numeric / nullif(s.stockout_episodes, 0), 2) AS average_episode_days,
       coalesce(m.missing_days, 0) AS missing_days
FROM series AS s
JOIN warehouse.dim_product AS p USING (product_key)
JOIN warehouse.dim_category AS g ON g.category_key = p.category_key
JOIN warehouse.dim_warehouse AS w USING (warehouse_key)
LEFT JOIN missing AS m USING (warehouse_key, product_key)
WHERE s.snapshot_days >= 180
ORDER BY out_of_stock_rate DESC, s.zero_stock_days DESC
LIMIT 15;
