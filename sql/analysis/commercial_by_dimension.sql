-- Commercial KPIs per complete year for each market, category and channel.
-- One row per year x dimension x member. Ratios are computed from the
-- member's sums; share_of_year is the member's share of the year's net
-- revenue within that dimension. Lines with unknown keys appear as
-- '(unknown)'. Growth compares with the same member one year earlier.
WITH complete_years AS (
    SELECT d.year
    FROM warehouse.dim_date AS d
    CROSS JOIN reporting.sales_coverage AS c
    WHERE d.full_date BETWEEN date_trunc('month', c.first_sales_date) AND c.last_sales_date
    GROUP BY d.year
    HAVING min(d.full_date) = make_date(d.year, 1, 1) AND max(d.full_date) = make_date(d.year, 12, 31)
), lines AS (
    SELECT d.year, m.market_code, g.category_code, ch.channel_code, f.document_type,
           f.gross_amount, f.discount_amount, f.net_amount, f.gross_profit_amount, f.quantity
    FROM warehouse.fact_sales AS f
    JOIN warehouse.dim_date AS d USING (date_key)
    JOIN warehouse.dim_market AS m USING (market_key)
    JOIN warehouse.dim_channel AS ch USING (channel_key)
    JOIN warehouse.dim_product AS p USING (product_key)
    JOIN warehouse.dim_category AS g ON g.category_key = p.category_key
    WHERE d.year IN (SELECT year FROM complete_years)
), grouped AS (
    SELECT year,
           CASE WHEN GROUPING(market_code) = 0 THEN 'market'
                WHEN GROUPING(category_code) = 0 THEN 'category'
                ELSE 'channel' END AS dimension,
           coalesce(market_code, category_code, channel_code) AS member,
           sum(gross_amount) AS gross_sales,
           sum(discount_amount) AS discount,
           sum(net_amount) AS net_revenue,
           sum(gross_profit_amount) AS gross_profit,
           sum(quantity) AS net_units,
           coalesce(sum(quantity) FILTER (WHERE document_type = 'INV'), 0) AS invoiced_units,
           coalesce(-sum(quantity) FILTER (WHERE document_type = 'CRN'), 0) AS returned_units
    FROM lines
    GROUP BY GROUPING SETS ((year, market_code), (year, category_code), (year, channel_code))
)
SELECT g.year, g.dimension, g.member,
       g.net_revenue, g.gross_profit, g.net_units,
       round(g.net_revenue / sum(g.net_revenue) OVER (PARTITION BY g.year, g.dimension), 6)
           AS share_of_year,
       round(g.gross_profit / nullif(g.net_revenue, 0), 6) AS gross_margin,
       round(g.discount / nullif(g.gross_sales, 0), 6) AS discount_rate,
       round(g.returned_units / nullif(g.invoiced_units, 0)::numeric, 6) AS return_rate,
       py.net_revenue AS net_revenue_prior_year,
       round((g.net_revenue - py.net_revenue) / nullif(py.net_revenue, 0), 6) AS growth_vs_prior_year
FROM grouped AS g
LEFT JOIN grouped AS py
    ON py.year = g.year - 1 AND py.dimension = g.dimension AND py.member = g.member
ORDER BY g.dimension, g.member, g.year;
