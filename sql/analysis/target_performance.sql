-- Actual against target per month x market x channel x category (the target
-- grain), from reporting.target_coverage. Variance and achievement exist
-- only for comparable cells (complete month, known keys, target above 0);
-- a comparable cell without sales has an actual of 0. Every other cell keeps
-- its actual revenue in excluded_actual, with the reason in coverage_status.
SELECT t.month_start_date, m.market_code, ch.channel_code, g.category_code,
       t.coverage_status, t.is_complete_month, t.is_comparable,
       t.actual_net_amount, t.target_net_amount,
       CASE WHEN t.is_comparable THEN coalesce(t.actual_net_amount, 0) END AS comparable_actual,
       CASE WHEN NOT t.is_comparable THEN t.actual_net_amount END AS excluded_actual,
       CASE WHEN t.is_comparable THEN coalesce(t.actual_net_amount, 0) - t.target_net_amount END
           AS revenue_variance,
       CASE WHEN t.is_comparable THEN
           round(coalesce(t.actual_net_amount, 0) / t.target_net_amount, 6)
       END AS achievement,
       t.actual_quantity, t.target_quantity,
       CASE WHEN t.is_comparable THEN
           round(coalesce(t.actual_quantity, 0) / nullif(t.target_quantity, 0)::numeric, 6)
       END AS volume_achievement
FROM reporting.target_coverage AS t
JOIN warehouse.dim_market AS m USING (market_key)
JOIN warehouse.dim_channel AS ch USING (channel_key)
JOIN warehouse.dim_category AS g USING (category_key)
ORDER BY t.month_start_date, m.market_code, ch.channel_code, g.category_code;
