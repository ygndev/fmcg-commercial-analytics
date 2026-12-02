-- Commercial KPIs per calendar month of the loaded sales period
-- (KPIs 1-7 and 15). Months come from dim_date, so a month without sales is
-- still a row with zero amounts, and growth always compares with the
-- calendar month before or the same month a year earlier. Growth is NULL
-- when the comparison month has no revenue, lies outside the loaded period,
-- or either month is incomplete.
WITH period AS (
    SELECT date_trunc('month', first_sales_date)::date AS first_month,
           date_trunc('month', last_sales_date)::date AS last_month,
           last_complete_month_start
    FROM reporting.sales_coverage
), months AS (
    SELECT DISTINCT d.month_start_date,
           d.month_start_date <= p.last_complete_month_start AS is_complete
    FROM warehouse.dim_date AS d
    CROSS JOIN period AS p
    WHERE d.month_start_date BETWEEN p.first_month AND p.last_month
), sales AS (
    SELECT d.month_start_date,
           sum(f.gross_amount) AS gross_sales,
           sum(f.discount_amount) AS discount,
           sum(f.net_amount) AS net_revenue,
           sum(f.gross_profit_amount) AS gross_profit,
           sum(f.quantity) AS net_units,
           coalesce(sum(f.quantity) FILTER (WHERE f.document_type = 'INV'), 0) AS invoiced_units,
           coalesce(-sum(f.quantity) FILTER (WHERE f.document_type = 'CRN'), 0) AS returned_units
    FROM warehouse.fact_sales AS f
    JOIN warehouse.dim_date AS d USING (date_key)
    GROUP BY d.month_start_date
), monthly AS (
    -- Inside the loaded period a month without lines had no sales: 0, not missing.
    SELECT m.month_start_date, m.is_complete,
           coalesce(s.gross_sales, 0) AS gross_sales,
           coalesce(s.discount, 0) AS discount,
           coalesce(s.net_revenue, 0) AS net_revenue,
           coalesce(s.gross_profit, 0) AS gross_profit,
           coalesce(s.net_units, 0) AS net_units,
           coalesce(s.invoiced_units, 0) AS invoiced_units,
           coalesce(s.returned_units, 0) AS returned_units
    FROM months AS m
    LEFT JOIN sales AS s USING (month_start_date)
)
SELECT cur.month_start_date, cur.is_complete,
       cur.gross_sales, cur.net_revenue, cur.gross_profit,
       round(cur.gross_profit / nullif(cur.net_revenue, 0), 6) AS gross_margin,
       round(cur.discount / nullif(cur.gross_sales, 0), 6) AS discount_rate,
       cur.net_units, cur.invoiced_units, cur.returned_units,
       round(cur.returned_units / nullif(cur.invoiced_units, 0)::numeric, 6) AS return_rate,
       prev.net_revenue AS net_revenue_previous_month,
       CASE WHEN cur.is_complete AND prev.is_complete THEN
           round((cur.net_revenue - prev.net_revenue) / nullif(prev.net_revenue, 0), 6)
       END AS growth_vs_previous_month,
       py.net_revenue AS net_revenue_prior_year,
       CASE WHEN cur.is_complete AND py.is_complete THEN
           round((cur.net_revenue - py.net_revenue) / nullif(py.net_revenue, 0), 6)
       END AS growth_vs_prior_year
FROM monthly AS cur
LEFT JOIN monthly AS prev ON prev.month_start_date = (cur.month_start_date - interval '1 month')::date
LEFT JOIN monthly AS py ON py.month_start_date = (cur.month_start_date - interval '1 year')::date
ORDER BY cur.month_start_date;
