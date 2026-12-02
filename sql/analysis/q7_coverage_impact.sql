-- Q7. How do coverage limitations affect commercial conclusions?
-- Per year of loaded sales:
--   loaded net revenue and how much of it a target comparison can use, split
--   by why the rest cannot be used (one status per cell, so the parts add up
--   to the loaded total);
--   revenue loaded under an unknown customer or product (overlaps the
--   unassigned part and is shown separately);
--   revenue the source posted that was rejected, by the month on the line;
--   lines with no readable month form their own row.
WITH coverage AS (
    SELECT extract(year FROM month_start_date)::integer AS year,
           sum(actual_net_amount) AS loaded_net,
           coalesce(sum(actual_net_amount) FILTER (WHERE is_comparable), 0) AS comparable,
           coalesce(sum(actual_net_amount) FILTER (WHERE coverage_status = 'no_budget_for_month'), 0)
               AS no_budget,
           coalesce(sum(actual_net_amount) FILTER (
               WHERE coverage_status IN ('target_rejected', 'missing_target')), 0) AS without_target,
           coalesce(sum(actual_net_amount) FILTER (WHERE coverage_status = 'unassigned_actuals'), 0)
               AS unassigned_keys,
           coalesce(sum(actual_net_amount) FILTER (WHERE coverage_status = 'zero_target'), 0)
               AS zero_target,
           coalesce(sum(actual_net_amount) FILTER (
               WHERE NOT is_comparable
                 AND coverage_status IN ('target_and_actuals', 'target_without_actuals')), 0)
               AS incomplete_month
    FROM reporting.target_coverage
    GROUP BY 1
), unknown_keys AS (
    SELECT d.year, sum(f.net_amount) AS unknown_key_net
    FROM warehouse.fact_sales AS f
    JOIN warehouse.dim_date AS d USING (date_key)
    WHERE f.customer_key = -1 OR f.product_key = -1
    GROUP BY d.year
), rejected AS (
    SELECT extract(year FROM period_month)::integer AS year,
           sum(rejected_line_count) AS rejected_lines,
           sum(rejected_net_amount) AS rejected_net_known,
           sum(rejected_unparsed_lines) AS rejected_lines_unknown_amount
    FROM reporting.sales_reconciliation
    GROUP BY 1
)
SELECT coalesce(c.year, r.year) AS year,
       c.loaded_net, c.comparable,
       round(c.comparable / nullif(c.loaded_net, 0), 6) AS comparable_share,
       c.no_budget, c.without_target, c.unassigned_keys, c.zero_target, c.incomplete_month,
       u.unknown_key_net,
       r.rejected_lines, r.rejected_net_known, r.rejected_lines_unknown_amount
FROM coverage AS c
LEFT JOIN unknown_keys AS u USING (year)
FULL JOIN rejected AS r ON r.year = c.year
ORDER BY year NULLS LAST;
