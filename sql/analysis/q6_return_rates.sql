-- Q6. Which products have unusually high return rates?
-- Over the whole loaded period, so that returns dated weeks after their
-- invoice fall in the same window. Return rate = returned units / invoiced
-- units. A product is listed when it has at least 50 invoice lines and its
-- rate is at least 1.5 times its category's rate. The restocked share
-- (overstock or wrong delivery) shows whether returns were saleable.
WITH products AS (
    SELECT p.sku_code, p.product_name, g.category_code,
           count(*) FILTER (WHERE f.document_type = 'INV') AS invoice_lines,
           coalesce(sum(f.quantity) FILTER (WHERE f.document_type = 'INV'), 0) AS invoiced_units,
           coalesce(-sum(f.quantity) FILTER (WHERE f.document_type = 'CRN'), 0) AS returned_units,
           coalesce(-sum(f.quantity) FILTER (
               WHERE f.return_reason IN ('OVERSTOCK', 'WRONG_DELIVERY')), 0) AS restocked_units
    FROM warehouse.fact_sales AS f
    JOIN warehouse.dim_product AS p USING (product_key)
    JOIN warehouse.dim_category AS g ON g.category_key = p.category_key
    WHERE f.product_key <> -1
    GROUP BY p.sku_code, p.product_name, g.category_code
), rated AS (
    SELECT *,
           returned_units::numeric / nullif(invoiced_units, 0) AS return_rate,
           sum(returned_units) OVER (PARTITION BY category_code)::numeric
               / sum(invoiced_units) OVER (PARTITION BY category_code) AS category_return_rate
    FROM products
)
SELECT sku_code, product_name, category_code, invoice_lines, invoiced_units, returned_units,
       round(return_rate, 6) AS return_rate,
       round(category_return_rate, 6) AS category_return_rate,
       round(return_rate / category_return_rate, 2) AS ratio_to_category,
       round(restocked_units::numeric / nullif(returned_units, 0), 6) AS restocked_share
FROM rated
WHERE invoice_lines >= 50 AND return_rate >= 1.5 * category_return_rate
ORDER BY ratio_to_category DESC;
