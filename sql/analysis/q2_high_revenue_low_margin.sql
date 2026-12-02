-- Q2. Which products have strong revenue but a weak gross margin (2025)?
-- Criteria: the product is in the top quartile of 2025 net revenue among
-- known products, and its gross margin is below the margin of all 2025 sales.
-- Its category's margin is shown for context.
WITH products AS (
    SELECT p.sku_code, p.product_name, g.category_code,
           sum(f.net_amount) AS net_revenue, sum(f.gross_profit_amount) AS gross_profit
    FROM warehouse.fact_sales AS f
    JOIN warehouse.dim_date AS d USING (date_key)
    JOIN warehouse.dim_product AS p USING (product_key)
    JOIN warehouse.dim_category AS g ON g.category_key = p.category_key
    WHERE d.year = 2025 AND f.product_key <> -1
    GROUP BY p.sku_code, p.product_name, g.category_code
), company AS (
    SELECT sum(f.gross_profit_amount) / sum(f.net_amount) AS gross_margin
    FROM warehouse.fact_sales AS f
    JOIN warehouse.dim_date AS d USING (date_key)
    WHERE d.year = 2025
), ranked AS (
    SELECT p.*,
           p.gross_profit / nullif(p.net_revenue, 0) AS gross_margin,
           sum(p.gross_profit) OVER (PARTITION BY p.category_code)
               / sum(p.net_revenue) OVER (PARTITION BY p.category_code) AS category_margin,
           ntile(4) OVER (ORDER BY p.net_revenue DESC) AS revenue_quartile,
           rank() OVER (ORDER BY p.net_revenue DESC) AS revenue_rank
    FROM products AS p
)
SELECT r.sku_code, r.product_name, r.category_code, r.net_revenue, r.revenue_rank,
       round(r.gross_margin, 6) AS gross_margin,
       round(r.category_margin, 6) AS category_margin,
       round(c.gross_margin, 6) AS company_margin,
       round(r.gross_margin - c.gross_margin, 6) AS margin_gap
FROM ranked AS r
CROSS JOIN company AS c
WHERE r.revenue_quartile = 1 AND r.gross_margin < c.gross_margin
ORDER BY r.net_revenue DESC;
