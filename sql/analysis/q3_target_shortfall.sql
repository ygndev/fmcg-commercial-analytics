-- Q3. Which market-category combinations are below target?
-- Comparable cells only (complete months, known keys, target above 0),
-- summed over channels and the year. coverage is the share of the
-- combination's actual revenue that sits in comparable cells; below 1 means
-- part of its revenue has no valid target (rejected or missing).
WITH combos AS (
    SELECT extract(year FROM t.month_start_date)::integer AS year,
           m.market_code, g.category_code,
           sum(coalesce(t.actual_net_amount, 0)) FILTER (WHERE t.is_comparable) AS comparable_actual,
           sum(t.target_net_amount) FILTER (WHERE t.is_comparable) AS comparable_target,
           sum(t.actual_net_amount) AS actual_net_amount,
           count(*) FILTER (WHERE t.coverage_status IN ('target_rejected', 'missing_target'))
               AS cells_without_target
    FROM reporting.target_coverage AS t
    JOIN warehouse.dim_market AS m USING (market_key)
    JOIN warehouse.dim_category AS g USING (category_key)
    WHERE t.coverage_status <> 'no_budget_for_month'
      AND t.market_key <> -1 AND t.category_key <> -1
    GROUP BY 1, m.market_code, g.category_code
)
SELECT year, market_code, category_code,
       comparable_actual, comparable_target,
       comparable_actual - comparable_target AS variance,
       round(comparable_actual / nullif(comparable_target, 0), 6) AS achievement,
       round(comparable_actual / nullif(actual_net_amount, 0), 6) AS coverage,
       cells_without_target,
       rank() OVER (PARTITION BY year ORDER BY comparable_actual - comparable_target) AS shortfall_rank
FROM combos
WHERE comparable_actual < comparable_target
ORDER BY year, shortfall_rank;
