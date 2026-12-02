-- Q1. Which markets contributed most to net revenue growth from 2024 to 2025?
-- Both years are complete in the data. Revenue of customers with an unknown
-- code is shown as market '(unknown)' rather than dropped.
WITH yearly AS (
    SELECT m.market_code,
           sum(f.net_amount) FILTER (WHERE d.year = 2024) AS net_2024,
           sum(f.net_amount) FILTER (WHERE d.year = 2025) AS net_2025
    FROM warehouse.fact_sales AS f
    JOIN warehouse.dim_date AS d USING (date_key)
    JOIN warehouse.dim_market AS m USING (market_key)
    WHERE d.year IN (2024, 2025)
    GROUP BY m.market_code
)
SELECT market_code, net_2024, net_2025,
       net_2025 - net_2024 AS change,
       round((net_2025 - net_2024) / nullif(net_2024, 0), 6) AS growth,
       round((net_2025 - net_2024) / nullif(sum(net_2025 - net_2024) OVER (), 0), 6)
           AS share_of_total_change,
       rank() OVER (ORDER BY net_2025 - net_2024 DESC) AS rank_by_change
FROM yearly
ORDER BY rank_by_change;
