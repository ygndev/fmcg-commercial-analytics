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
- **Calculation**: `SUM(fact_sales.gross_amount)`. Credit notes are
  included with negative values.
- **Aggregation**: Additive.
- **Grain**: Invoice line (`fact_sales`).

### 2. On-Invoice Discount Rate %
- **Definition**: Share of gross sales given to retailers as discounts on the
  invoice, including promotional discounts. Off-invoice trade spend is not in
  the source, so this is not total trade spend.
- **Calculation**: `SUM(discount_amount) / SUM(gross_amount)`.
- **Aggregation**: Ratio.
- **Grain**: Invoice line.

### 3. Net Revenue
- **Definition**: Gross sales minus trade discounts, net of returns. Main
  revenue measure for all reporting.
- **Calculation**: `SUM(fact_sales.net_amount)`, where
  `net_amount = gross_amount - discount_amount` per line.
- **Aggregation**: Additive.
- **Grain**: Invoice line.

### 4. Gross Profit
- **Definition**: Net revenue minus cost of goods sold at standard cost.
- **Calculation**: `SUM(net_amount) - SUM(cogs_amount)`.
- **Aggregation**: Additive.
- **Grain**: Invoice line.

### 5. Gross Margin %
- **Definition**: Gross profit as a share of net revenue.
- **Calculation**: `Gross Profit / Net Revenue`; blank when net revenue is 0.
- **Aggregation**: Ratio.
- **Grain**: Invoice line.

### 6. Sales Volume
- **Definition**: Consumer units invoiced, net of returns.
- **Calculation**: `SUM(fact_sales.quantity)`.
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
- **Calculation**: `Net Revenue / SUM(fact_sales_target.target_net_amount)`.
- **Aggregation**: Ratio. Valid only for complete months and above, and only
  for the dimensions targets have (market, channel, category). Blank when
  filtered by day, customer, brand or SKU, or when the selection includes a
  month not yet complete in the loaded data. Targets are not pro-rated.
  Computed over cells with `reporting.target_coverage.is_comparable`; show
  the share of actual revenue in those cells next to it, and a warning when
  it is below 100% (missing targets, unknown keys). A missing target is
  never 0.
- **Grain**: Month x market x channel x category (`fact_sales_target`).

### 9. Volume Target Achievement %
- **Definition**: Actual sales volume as a share of the budgeted volume.
- **Calculation**: `Sales Volume / SUM(fact_sales_target.target_quantity)`.
- **Aggregation**: Ratio, with the same restrictions as KPI 8.
- **Grain**: Month x market x channel x category.

## Operations

### 10. Closing Stock Units
- **Definition**: Units on hand at end of day on the last snapshot date in the
  selected period.
- **Calculation**: `SUM(fact_inventory_snapshot.closing_quantity)` for the latest
  snapshot date with data in the period.
- **Aggregation**: Semi-additive.
- **Grain**: Day x SKU x warehouse (`fact_inventory_snapshot`).

### 11. Closing Stock Value
- **Definition**: Closing stock valued at standard cost.
- **Calculation**: `SUM(fact_inventory_snapshot.stock_value_amount)` for the
  latest snapshot date in the period.
- **Aggregation**: Semi-additive.
- **Grain**: Day x SKU x warehouse.

### 12. Days of Cover
- **Definition**: How many days current stock would last at recent demand.
- **Calculation**: `Closing Stock Units / (Sales Volume over the 28 days ending
  on the closing snapshot date / 28)`, using non-return lines only. Blank when
  there were no sales in the 28 days.
- **Aggregation**: Ratio. Computed at the level viewed; not filterable by
  channel or customer because stock has no channel.
- **Grain**: Combines inventory (day x SKU x warehouse) with sales (invoice
  line); joined on product, market and date.

### 13. Out-of-Stock Rate %
- **Definition**: Share of active SKU-warehouse-days with zero units on hand.
- **Calculation**: `COUNT(snapshot rows with closing_quantity = 0) /
  COUNT(snapshot rows)` for products active on the snapshot date.
- **Aggregation**: Ratio. Unlike closing stock, this one counts all days in
  the period.
- **Grain**: Day x SKU x warehouse.

## Data quality

### 14. Net Revenue Reconciliation Variance
- **Definition**: Net revenue the source system reports as posted that is
  neither loaded into the warehouse nor explicitly rejected by the load.
- **Calculation**: `control_net_amount - loaded_net_amount - rejected_net_amount`
  (`reporting.sales_reconciliation.unexplained_net_difference`), per month and
  document type. Expected value is 0. Rows with altered or unreadable amounts,
  or moved to another month by an invalid date, make it non-zero.
- **Aggregation**: Report the signed sum together with the sum of absolute
  month values, so offsetting months are visible, and the period-independent
  `overall_unexplained_net` from `reporting.sales_reconciliation_totals`. See
  [data_quality.md](data_quality.md) for the decomposition.
- **Grain**: Month x document type of the current batch.

Data quality rates (acceptance, clean, rejection, duplicate) are defined in
[data_quality.md](data_quality.md); they are monitoring metrics, not
business KPIs.
