# KPI dictionary

The measure contract for the warehouse and the future Power BI model. Table
and column names refer to [data_model.md](data_model.md); views to
`sql/06_reporting.sql` and `sql/07_data_quality.sql`. SQL reference
calculations are in `sql/analysis/` ([business_analysis.md](business_analysis.md)).
Amounts are EUR `numeric(14,2)`; volume is consumer units.

## Common rules

- **Additive**: can be summed across every dimension, including time.
- **Semi-additive**: summed across product, warehouse and market, but not
  across time; the period value is taken on one snapshot date.
- **Non-additive (ratio)**: numerator and denominator are aggregated at the
  level being viewed, then divided. Never average or sum ratios from lower
  levels.
- **Credit notes** are fact rows with negative quantity and amounts, dated on
  the credit note date. Sums over `fact_sales` are therefore net of returns.
- **Zero or missing denominator**: the ratio is blank (SQL NULL), never 0.
- **No rows**: additive measures are blank, not 0, when the selection has no
  fact rows at all.
- **Filters**: date filters go through `dim_date`. Market and channel filter
  the market and channel stored on each fact row. Category filters through
  `dim_category` (via `dim_product` for sales and stock, directly for
  targets). Stock has no channel or customer: stock measures are blank when a
  channel or customer filter is active, instead of showing unfiltered stock.

| # | KPI | Type | Numerator / denominator | Fact |
| --- | --- | --- | --- | --- |
| 1 | Gross Sales | Additive | sum gross_amount | fact_sales |
| 2 | On-Invoice Discount Rate % | Ratio | sum discount_amount / sum gross_amount | fact_sales |
| 3 | Net Revenue | Additive | sum net_amount | fact_sales |
| 4 | Gross Profit | Additive | sum gross_profit_amount | fact_sales |
| 5 | Gross Margin % | Ratio | Gross Profit / Net Revenue | fact_sales |
| 6 | Sales Volume | Additive | sum quantity | fact_sales |
| 7 | Net Revenue Growth % | Ratio | (NR - NR comparison) / NR comparison | fact_sales |
| 8 | Net Revenue Target Achievement % | Ratio | comparable NR / comparable target | target_coverage |
| 9 | Volume Target Achievement % | Ratio | comparable volume / comparable target units | target_coverage |
| 10 | Closing Stock Units | Semi-additive | sum closing_quantity on the closing date | fact_inventory_snapshot |
| 11 | Closing Stock Value | Semi-additive | sum stock_value_amount on the closing date | fact_inventory_snapshot |
| 12 | Days of Cover | Ratio | closing units / (invoiced units in 28 days / 28) | both |
| 13 | Out-of-Stock Rate % | Ratio | zero-stock snapshot rows / snapshot rows | fact_inventory_snapshot |
| 14 | Net Revenue Reconciliation Variance | Additive (signed and absolute) | control - loaded - rejected | sales_reconciliation |
| 15 | Return Rate % | Ratio | returned units / invoiced units | fact_sales |

## Sales

### 1. Gross Sales
- **Definition**: Value at list price, before on-invoice discounts.
- **Calculation**: `SUM(fact_sales.gross_amount)`. Credit notes reduce it.
- **Aggregation**: Additive.

### 2. On-Invoice Discount Rate %
- **Definition**: Share of gross sales given to retailers as discounts on the
  invoice, including promotional discounts. Off-invoice trade spend is not in
  the source, so this is not total trade spend.
- **Calculation**: `SUM(discount_amount) / SUM(gross_amount)`. Credit notes
  reverse their share of the discount, so the rate is net of returns.
- **Aggregation**: Ratio; blank when gross sales are 0.

### 3. Net Revenue
- **Definition**: Gross sales minus on-invoice discounts, net of returns. The
  main revenue measure.
- **Calculation**: `SUM(fact_sales.net_amount)`; per line
  `net_amount = gross_amount - discount_amount`.
- **Aggregation**: Additive. Lines with an unknown customer or product (-1)
  are included; they cannot be assigned to a market, channel or category.

### 4. Gross Profit
- **Definition**: Net revenue minus cost of goods sold at standard cost.
- **Calculation**: `SUM(gross_profit_amount)` = `SUM(net_amount) - SUM(cogs_amount)`.
  Invoices use the cost valid on the invoice date; credit notes reverse at
  the original invoice's cost.
- **Aggregation**: Additive.

### 5. Gross Margin %
- **Definition**: Gross profit as a share of net revenue.
- **Calculation**: `Gross Profit / Net Revenue`.
- **Aggregation**: Ratio; blank when net revenue is 0.

### 6. Sales Volume
- **Definition**: Consumer units sold, net of returns.
- **Calculation**: `SUM(fact_sales.quantity)`. Invoiced units
  (`document_type = 'INV'`) and returned units (credit notes, sign reversed)
  are available separately for KPI 15.
- **Aggregation**: Additive.

### 7. Net Revenue Growth %
- **Definition**: Change in net revenue against a comparison period of the
  same length: the same period one year earlier (vs prior year), or for a
  single month the calendar month before (vs previous month).
- **Calculation**: `(Net Revenue - Net Revenue comparison) / Net Revenue comparison`.
  Periods come from the continuous calendar (`dim_date`), not from the months
  that happen to have sales. A month inside the loaded period without sales
  has net revenue 0, so the next month's growth is blank, not a comparison
  with an older month.
- **Blank when**: the comparison period has no or zero net revenue, lies
  before the loaded data, or either period is not complete. Growth is defined
  for a single year or a single month; for other selections, such as all
  data, it is blank.
- **Aggregation**: Ratio.

### 15. Return Rate %
- **Definition**: Units returned on credit notes as a share of units
  invoiced in the same selection.
- **Calculation**: `-SUM(quantity WHERE CRN) / SUM(quantity WHERE INV)`.
  Both sides are dated by their own document date. A return is usually dated
  weeks after its invoice, so rates for single months are noisy; use longer
  periods for comparisons.
- **Aggregation**: Ratio; blank when no units were invoiced.

## Targets

Targets exist at month x market x channel x category (`fact_sales_target`)
from the second data year. `reporting.target_coverage` holds one row per cell
with sales, a target, or a rejected target row, and a `coverage_status`.

### 8. Net Revenue Target Achievement %
- **Definition**: Actual net revenue as a share of budgeted net revenue, over
  cells where a comparison is valid.
- **Calculation**: `SUM(actual WHERE is_comparable) / SUM(target WHERE is_comparable)`.
  A comparable cell has a complete month, known market, channel and
  category, and a target above zero. Its actual is 0 when it had no sales.
- **Coverage**: show `comparable actual / all actual` next to it. Revenue
  outside the comparable scope (missing or rejected targets, unknown keys,
  months without a budget) stays visible in actual revenue and is never
  matched against a target of 0.
- **Blank when**: the selection includes an incomplete month, is below month
  level, is filtered by customer, brand or SKU, or has no comparable cell.
  Targets are not pro-rated or allocated.
- **Aggregation**: Ratio.

### 9. Volume Target Achievement %
- **Definition**: Actual units as a share of budgeted units.
- **Calculation**: same cells as KPI 8, `SUM(actual_quantity) / SUM(target_quantity)`.
- **Aggregation**: Ratio, with the same rules as KPI 8.

## Inventory

Snapshots are end of day per SKU and warehouse. A missing snapshot is not a
zero-stock day, and balances are never carried forward.

### 10. Closing Stock Units
- **Definition**: Units on hand at the end of the selected period.
- **Calculation**: `SUM(closing_quantity)` on the closing date: the last date
  in the selection that has any snapshot. Series without a snapshot on that
  date contribute nothing. The closing-date coverage (series present /
  series started by then) is reported with it.
- **Aggregation**: Semi-additive.

### 11. Closing Stock Value
- **Definition**: Closing stock valued at standard cost.
- **Calculation**: `SUM(stock_value_amount)` on the closing date. Each
  snapshot is valued at the standard cost valid on its own date; a cost
  change during the period affects only later snapshots.
- **Aggregation**: Semi-additive.

### 12. Days of Cover
- **Definition**: How many days closing stock would last at recent demand.
- **Calculation**: `Closing Stock Units / (invoiced units in the 28 days
  ending on the closing date / 28)`. Invoices only, so returns don't
  increase demand. Sales are filtered by the same market, category and
  product scope as the stock, across all channels. Lines with an unknown
  product or warehouse are excluded, because the stock side cannot contain
  them.
- **Blank when**: there were no invoiced units in the 28 days, or a channel
  or customer filter is active.
- **Aggregation**: Ratio.

### 13. Out-of-Stock Rate %
- **Definition**: Share of observed SKU-warehouse-days with zero units on hand.
- **Calculation**: `COUNT(snapshot rows with closing_quantity = 0) / COUNT(snapshot rows)`
  over all days in the selection. Snapshot rows exist from a SKU's launch
  in each warehouse that stocks it. Missing days are excluded from both
  counts and reported in `reporting.inventory_coverage`.
- **Aggregation**: Ratio.

Inventory turnover is not a separate KPI. With the available data it is
COGS / average stock value, which carries the same information as Days of
Cover.

## Data quality

### 14. Net Revenue Reconciliation Variance
- **Definition**: Net revenue the source system reports as posted that is
  neither loaded into the warehouse nor explicitly rejected by the load.
- **Calculation**: `control_net_amount - loaded_net_amount - rejected_net_amount`
  (`reporting.sales_reconciliation.unexplained_net_difference`), per month and
  document type. Expected value is 0. Rows with altered or unreadable amounts,
  or moved to another month by an invalid date, make it non-zero.
- **Aggregation**: Report three figures together, so that offsetting months
  are visible:
  - the signed sum of month values;
  - the sum of absolute month values;
  - the period-independent `overall_unexplained_net` from
    `reporting.sales_reconciliation_totals`.

  See [data_quality.md](data_quality.md) for the decomposition.
- **Grain**: Month x document type of the current batch.

Data quality rates (acceptance, clean, rejection, duplicate) are defined in
[data_quality.md](data_quality.md); they are monitoring metrics, not
business KPIs.
