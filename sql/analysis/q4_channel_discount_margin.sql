-- Q4. Which channels combine high discount rates with low profitability?
-- Per complete year: on-invoice discount rate and gross margin of each
-- channel against all sales of that year, and the share of gross sales sold
-- under a promotion. Flagged when the discount rate is above and the margin
-- below the year's overall figures. This shows association only: channel
-- mix, product mix and promotions move together.
WITH channel_year AS (
    SELECT d.year, ch.channel_code,
           sum(f.gross_amount) AS gross_sales, sum(f.discount_amount) AS discount,
           sum(f.net_amount) AS net_revenue, sum(f.gross_profit_amount) AS gross_profit,
           coalesce(sum(f.gross_amount) FILTER (WHERE f.promotion_code IS NOT NULL), 0) AS promo_gross
    FROM warehouse.fact_sales AS f
    JOIN warehouse.dim_date AS d USING (date_key)
    JOIN warehouse.dim_channel AS ch USING (channel_key)
    WHERE d.year IN (2024, 2025)
    GROUP BY d.year, ch.channel_code
), overall AS (
    SELECT year, sum(discount) / sum(gross_sales) AS discount_rate,
           sum(gross_profit) / sum(net_revenue) AS gross_margin
    FROM channel_year
    GROUP BY year
)
SELECT c.year, c.channel_code, c.net_revenue,
       round(c.discount / nullif(c.gross_sales, 0), 6) AS discount_rate,
       round(o.discount_rate, 6) AS overall_discount_rate,
       round(c.gross_profit / nullif(c.net_revenue, 0), 6) AS gross_margin,
       round(o.gross_margin, 6) AS overall_gross_margin,
       round(c.promo_gross / nullif(c.gross_sales, 0), 6) AS promo_share_of_gross,
       c.discount / nullif(c.gross_sales, 0) > o.discount_rate
           AND c.gross_profit / nullif(c.net_revenue, 0) < o.gross_margin AS high_discount_low_margin
FROM channel_year AS c
JOIN overall AS o USING (year)
ORDER BY c.year, discount_rate DESC;
