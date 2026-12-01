# KPI dictionary

Preliminary definitions. Table and column names refer to
[data_model.md](data_model.md). Amounts are EUR; volume is consumer units.

Aggregation terms used below:

- **Additive**: can be summed across every dimension, including time.
- **Semi-additive**: can be summed across product, warehouse and market, but
  not across time; the period value is the last daily snapshot in the period.
- **Ratio**: computed from aggregated numerator and denominator at the level
  being viewed (ratio of sums). Never averaged or summed from lower levels.

## Sales

### 1. Gross Sales
- **Definition**: Invoiced value at list price, before trade discounts.
- **Calculation**: `SUM(fact_sales.gross_sales_amount)`. Credit notes are
  included with negative values.
- **Aggregation**: Additive.
- **Grain**: Invoice line (`fact_sales`).

### 2. Trade Spend Rate %
- **Definition**: Share of gross sales given back to retailers as invoice
  discounts and allowances.
- **Calculation**: `SUM(trade_discount_amount) / SUM(gross_sales_amount)`.
  Off-invoice payments (retailer bonuses, marketing fees) are not in the source
  and are excluded.
- **Aggregation**: Ratio.
- **Grain**: Invoice line.

### 3. Net Revenue
- **Definition**: Gross sales minus trade discounts, net of returns. Main
  revenue measure for all reporting.
- **Calculation**: `SUM(fact_sales.net_revenue_amount)`, where
  `net_revenue_amount = gross_sales_amount - trade_discount_amount` per line.
- **Aggregation**: Additive.
- **Grain**: Invoice line.

### 4. Gross Profit
- **Definition**: Net revenue minus cost of goods sold at standard cost.
- **Calculation**: `SUM(net_revenue_amount) - SUM(cogs_amount)`.
- **Aggregation**: Additive.
- **Grain**: Invoice line.

### 5. Gross Margin %
- **Definition**: Gross profit as a share of net revenue.
- **Calculation**: `Gross Profit / Net Revenue`; blank when net revenue is 0.
- **Aggregation**: Ratio.
- **Grain**: Invoice line.

### 6. Sales Volume
- **Definition**: Consumer units invoiced, net of returns.
- **Calculation**: `SUM(fact_sales.invoiced_units)`.
- **Aggregation**: Additive.
- **Grain**: Invoice line.

### 7. Net Revenue Growth vs Prior Year %
- **Definition**: Change in net revenue against the same period one year
  earlier.
- **Calculation**: `(Net Revenue - Net Revenue PY) / Net Revenue PY`, where PY
  shifts the selected dates back one year in `dim_date`. Blank when PY is 0 or
  blank.
- **Aggregation**: Ratio.
- **Grain**: Invoice line, compared over the same date range.

## Targets

### 8. Net Revenue Target Achievement %
- **Definition**: Actual net revenue as a share of the budgeted net revenue.
- **Calculation**: `Net Revenue / SUM(fact_sales_target.target_net_revenue)`.
- **Aggregation**: Ratio. Valid only for full months and above, and only for
  the dimensions targets have (market, channel, category). Blank when filtered
  by day, customer, brand or SKU.
- **Grain**: Month x market x channel x category (`fact_sales_target`).

### 9. Volume Target Achievement %
- **Definition**: Actual sales volume as a share of the budgeted volume.
- **Calculation**: `Sales Volume / SUM(fact_sales_target.target_units)`.
- **Aggregation**: Ratio, with the same restrictions as KPI 8.
- **Grain**: Month x market x channel x category.

## Operations

### 10. Order Fill Rate %
- **Definition**: Share of ordered units that were delivered.
- **Calculation**: `SUM(invoiced_units) / SUM(ordered_units)` over invoice
  lines where `is_return = false`.
- **Aggregation**: Ratio.
- **Grain**: Invoice line (one invoice line per order line).

### 11. Closing Stock Units
- **Definition**: Units on hand at end of day on the last snapshot date in the
  selected period.
- **Calculation**: `SUM(fact_inventory_snapshot.on_hand_units)` for the latest
  `snapshot_date` with data in the period.
- **Aggregation**: Semi-additive.
- **Grain**: Day x SKU x warehouse (`fact_inventory_snapshot`).

### 12. Closing Stock Value
- **Definition**: Closing stock valued at standard cost.
- **Calculation**: `SUM(fact_inventory_snapshot.stock_value_amount)` for the
  latest snapshot date in the period.
- **Aggregation**: Semi-additive.
- **Grain**: Day x SKU x warehouse.

### 13. Days of Cover
- **Definition**: How many days current stock would last at recent demand.
- **Calculation**: `Closing Stock Units / (Sales Volume over the 28 days ending
  on the closing snapshot date / 28)`, using non-return lines only. Blank when
  there were no sales in the 28 days.
- **Aggregation**: Ratio. Computed at the level viewed; not filterable by
  channel or customer because stock has no channel.
- **Grain**: Combines inventory (day x SKU x warehouse) with sales (invoice
  line); joined on product, market and date.

### 14. Out-of-Stock Rate %
- **Definition**: Share of active SKU-warehouse-days with zero units on hand.
- **Calculation**: `COUNT(snapshot rows with on_hand_units = 0) /
  COUNT(snapshot rows)` for products active on the snapshot date.
- **Aggregation**: Ratio. Unlike closing stock, this one counts all days in
  the period.
- **Grain**: Day x SKU x warehouse.

## Data quality

### 15. Net Revenue Reconciliation Variance
- **Definition**: Difference between net revenue in the source control totals
  and net revenue at a later stage (PostgreSQL fact table, Power BI measure).
- **Calculation**: `stage net revenue - source control net revenue`, per market
  and month. Expected value is 0; tolerance EUR 0.01.
- **Aggregation**: Additive across markets and months, but reviewed at market x
  month so that offsetting errors are not hidden.
- **Grain**: Market x month x load stage.
