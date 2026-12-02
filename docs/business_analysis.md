# Business analysis

SQL analysis of the warehouse and reference values for the future Power BI
measures. Every figure here comes from the **synthetic** extract (seed 42,
2023-2025) loaded by the ETL. The company, its products and customers are
fictional. Where a pattern was built into the generator, it is labelled as a
simulation assumption, not a business finding.

Measure definitions are in the [KPI dictionary](kpi_dictionary.md).
Coverage and data quality are in [data_quality.md](data_quality.md).

## Queries

All in `sql/analysis/`. Each file is one read-only query against a loaded
warehouse; none is used by the ETL.

| File | Grain | Content |
| --- | --- | --- |
| `commercial_monthly.sql` | Calendar month | KPIs 1-7 and 15, MoM and YoY on a continuous calendar |
| `commercial_by_dimension.sql` | Year x market / category / channel | KPIs, share of year, YoY |
| `target_performance.sql` | Month x market x channel x category | Actual, target, variance, achievement, excluded actual |
| `inventory_monthly.sql` | Month | KPIs 10-13 with closing-date coverage and missing days |
| `q1_market_growth.sql` ... `q7_coverage_impact.sql` | per question | Business questions below |
| `reference_values.sql` | Context x measure | Reference values for DAX validation |

Run one with:

```
psql -d fmcg_dev -f sql/analysis/q1_market_growth.sql
```

Conventions used throughout:

- Ratios are computed from summed numerators and denominators.
- Credit notes are negative rows.
- Months come from `dim_date`, so a month without sales is a row with 0,
  never a gap.
- Comparisons involving an incomplete month, or a comparison period with no
  revenue, are NULL.

## Overview (observed)

| | 2023 | 2024 | 2025 |
| --- | ---: | ---: | ---: |
| Net revenue (EUR) | 85,747,216.02 | 96,104,575.95 | 100,440,808.41 |
| Growth vs prior year | n/a | 12.08% | 4.51% |
| Gross margin | 35.30% | 36.03% | 37.24% |
| On-invoice discount rate | 13.56% | 13.70% | 13.47% |
| Return rate (units) | 0.318% | 0.317% | 0.352% |
| Target achievement (comparable cells) | no budget | 103.92% | 97.89% |
| Revenue in comparable cells | 0% | 98.95% | 99.66% |

## Business questions

### Q1. Which markets contributed most to growth from 2024 to 2025?

Observed: total net revenue rose by EUR 4.34 million.

- France contributed the most: +969,366 (+4.47%), 22.4% of the increase.
- Netherlands and Belgium followed, with the fastest growth rates (+7.52%
  and +7.83%).
- Germany, the largest market, grew least: +1.53%, 8.6% of the increase.
- Revenue under unknown customer codes was EUR 67,767 in 2025 and is shown
  as its own row.

Simulation assumption: market growth rates and promotion timing were set
in the generator. Belgium and Netherlands growing faster than Germany
reflects those inputs and the variation of a single seed.

### Q2. Which products have strong revenue but weak margin?

Criteria: top quartile of 2025 net revenue among known products, with a
gross margin below the 2025 margin of all sales (37.24%).

Observed:

- 17 products qualify.
- The largest is Theta Coffee Beans 500 g: EUR 6.98 million at a 33.89%
  margin.
- The lowest margins among them are Gamma Sour Cream Crisps 200 g (26.71%),
  Theta Black Tea 250 g (26.72%) and Theta Coffee Beans 250 g (28.09%).
- At category level, Coffee and Tea is the largest category (EUR 30.4
  million) and has the lowest margin (35.59%).

Simulation assumption: each SKU's cost ratio was drawn at random between 45%
and 65% of list price, so product margins reflect that draw rather than
pricing decisions.

### Q3. Which market-category combinations are below target?

Comparable cells only, summed over channels and months.

Observed:

- 10 combinations were below target in 2024 and 20 in 2025.
- The largest 2025 shortfall: Germany Personal Care, EUR 501,540 below
  target (89.10% achievement).
- Next were France Personal Care (93.57%) and France Household Care (95.05%).
- `coverage` below 1 marks combinations where part of the revenue has no
  valid target (14 cells with rejected target rows). France Personal Care
  2025 has 98.80% of its revenue in comparable cells.

Simulation assumption: targets are prior-year actuals plus planned growth and
noise, so shortfalls show where actual growth fell short of the plan.

### Q4. Which channels combine high discounts with low profitability?

Observed:

- Discounters had the highest on-invoice discount rate (18.38% in 2024,
  18.55% in 2025) and the lowest gross margin (32.81%, 33.65%).
- This was the only channel flagged in both years.
- Convenience had the lowest discount rate (5.59%, 5.88%) and the highest
  margin (41.18%, 41.99%).

Interpretation: high discount and low margin occur together here. This does
not show that discounts cause the lower margin; product mix and promotions
differ by channel as well.

Simulation assumption: contractual discount rates were set per channel
(discounters highest).

### Q5. Which products run out of stock most often?

Per product and warehouse with at least 180 observed days.

Observed:

- Highest out-of-stock rates: Kappa Sun Cream 400 ml at WH-IT02 (17.7% of
  181 days), Iota Herbal Tea 100 g at WH-NL02 (15.5% of 206 days), and
  Phi Dishwasher Tablets 30 pcs at WH-ES01 (14.4% of 1,096 days, 27
  episodes of 5.9 days on average).
- Across all warehouses and SKUs the out-of-stock rate was 6.11% of observed
  days. There were 354 missing snapshot days, excluded rather than counted
  as zero.

Interpretation: the short series at the top belong to products launched
during the period. Their rate covers less than a year.

Simulation assumption: stockouts come from replenishment rules that don't
anticipate promotions, from supplier disruptions and from large single
orders.

### Q6. Which products have unusually high return rates?

Criteria: at least 50 invoice lines, and a rate at least 1.5 times the
product's category rate, over the whole period.

Observed:

- 11 products qualify.
- Iota Herbal Tea 100 g leads: 1.05% of units returned, 3.26 times the
  Coffee and Tea rate (0.32%).
- Next is Alpha Salted Peanuts 200 g (0.82%, 2.55 times).
- The share of returns put back into stock ranges from 8% to 54%.

Simulation assumption: the generator draws returns per sales channel (online
highest), not per product. Product differences therefore reflect channel mix
and chance. In this data they say nothing about product quality.

### Q7. How do coverage limitations affect conclusions?

Observed:

- 2023 has no budget, so 100% of its revenue is outside any target
  comparison.
- In 2024, 98.95% of revenue is in comparable cells. Of the rest, EUR
  867,505 sits in cells whose target row was rejected and EUR 137,000 has
  unknown keys.
- In 2025 the comparable share is 99.66%.
- The source posted, and the load rejected, known amounts of EUR 180,835
  (2023), 194,897 (2024) and 253,119 (2025). A further EUR 162,178 has no
  readable month, and EUR 67,910 is dated 2033-2035. There are 45 lines
  whose amount is unknown.

Interpretation: the rejected and unknown amounts are about 0.2-0.3% of
yearly revenue, so they do not change the direction of any finding above.
Two are sensitive to them:

- **target achievement by market and category**, where a rejected target
  removes a whole cell;
- **product-level rankings**, where 241 lines with unknown SKUs cannot be
  assigned.

## Recommendations (hypothetical)

These follow from the synthetic data and would need checking against real
data before any decision.

1. Review discount terms and the promotion mix in the Discounters channel
   together with margin per product. Measure the effect, for example with
   test-and-control promotions, rather than infer it from the association
   in Q4.
2. Review cost and price for the high-revenue, low-margin products in Q2,
   starting with Coffee and Tea.
3. Look at replenishment parameters for the series with repeated short
   stockouts (Q5), and pre-build stock for promotions.
4. Fix the source of conflicting duplicate target rows: 14 target cells
   were lost to them, and Q3 cannot assess those cells.
5. Treat product-level return differences (Q6) as a monitoring signal only,
   until returns can be linked to reasons and channels at product level.

## Inventory (observed)

From `inventory_monthly.sql`, December 2025:

- Closing stock: 1,427,158 units worth EUR 3,156,460.72.
- 1,136 of 1,137 series had a snapshot on 31 December.
- Days of cover: 16.85.
- Out-of-stock rate: 7.04% of observed days that month.

In 9 of the 36 months, one series had no snapshot on the month's last day.
Closing stock for those months is understated by that series rather than
filled with an older balance.

## Reference values for DAX validation

`sql/analysis/reference_values.sql` computes every measure under 13 filter
contexts:

- **ordinary contexts:** all data, years 2024 and 2025, a month, a market,
  a category within a year, a channel within a year, and a combined
  market-channel-category context;
- **edge cases:** a year without budget and prior year, the unknown market,
  a month without data, a cell with a rejected target, and a month whose
  last-day stock is incomplete.

The values for the default synthetic dataset are stored in
[dax_reference_values.csv](dax_reference_values.csv). A fresh rebuild
(`init.sql`, ETL) reproduced them byte for byte. Regenerate:

```
psql -d fmcg_dev -v ON_ERROR_STOP=1 --csv -f sql/analysis/reference_values.sql > docs/dax_reference_values.csv
```

The values are rounded to 6 decimals, and an empty value means blank. A few
examples:

| Context | Measure | Value |
| --- | --- | --- |
| year 2024 | net_revenue | 96,104,575.95 |
| year 2024 | growth_vs_prior_year | 0.120789 |
| year 2025 | target_achievement | 0.978880 |
| year 2025 | target_coverage_share | 0.996607 |
| channel DISC, 2025 | gross_margin | 0.336473 |
| channel DISC, 2025 | closing_stock_units | blank (channel filter) |
| year 2023 | target_achievement | blank (no budget) |
| rejected target cell | target_coverage_share | 0 |
| 2024-02, DE, BEV | closing_coverage | 0.975 |

The filter rules the DAX measures must reproduce are listed at the top of
the SQL file and in the KPI dictionary. In particular:

- Stock measures are blank under a channel filter.
- Growth is defined only for a single year or month.
- Target achievement is blank when the selection includes an incomplete
  month.

## Power BI model (design for Phase 07)

Star schema on the `reporting` views:

| Table | Role | Relationships (one-to-many, single direction) |
| --- | --- | --- |
| dim_date | Dimension | date_key to fact_sales, fact_inventory_snapshot, target_coverage, inventory_coverage |
| dim_market | Dimension | market_key to fact_sales, fact_inventory_snapshot, target_coverage |
| dim_channel | Dimension | channel_key to fact_sales, target_coverage |
| dim_category | Dimension | category_key to dim_product and target_coverage |
| dim_product | Dimension | product_key to fact_sales, fact_inventory_snapshot, inventory_coverage |
| dim_customer | Dimension | customer_key to fact_sales |
| dim_warehouse | Dimension | warehouse_key to fact_sales, fact_inventory_snapshot, inventory_coverage |
| fact_sales | Fact, line grain | |
| fact_inventory_snapshot | Fact, daily snapshot | |
| target_coverage | Fact, target grain | Replaces fact_sales_target in the model: it has the target, the cell's actual, `coverage_status` and `is_comparable` |
| data_quality_summary, validation_issue_summary, sales_reconciliation(_totals), inventory_sales_reconciliation, load_file_status | Data quality page | No relationships, except optionally inventory_sales_reconciliation to dim_date, dim_warehouse, dim_product |

Review results:

- Every relationship is one-to-many from a dimension. There is no
  many-to-many relationship and no fact-to-fact relationship.
- Category reaches sales and stock only through dim_product, and targets
  only directly, so there is no ambiguous path.
  `reporting.dim_product` has no category name.
- Market and channel on dim_customer and dim_warehouse are text labels,
  not keys.
- Monthly targets join dim_date on the month-start `date_key`. Target
  measures check that the selection holds whole months.
- Keys are integers in all views. Amounts are `numeric(14,2)` and map to
  Fixed Decimal.
- target_coverage actuals must be used only for target measures; revenue
  KPIs come from fact_sales. Both are aggregated per table and never joined
  row by row.
- The warehouse holds only the current batch. The data quality views filter
  on `reporting.current_batch`; load history is `load_file_status`.

## Timings

On the full synthetic load (local PostgreSQL 17), second run:

| Query | Time |
| --- | --- |
| q1, q2, q4, q6 | 0.09-0.15 s |
| commercial_monthly | 0.17 s |
| target_performance, q3, q7 | 0.27-0.34 s |
| commercial_by_dimension | 0.56 s |
| inventory_monthly, q5 | 2.8-2.9 s (scan of 1.18 million snapshot rows) |
| reference_values | 12.3 s (13 contexts, each scanning the facts) |

No index or materialised view was added. The slower queries are run
occasionally, and their time comes from full scans that an index would not
remove.

## Limitations

- One synthetic dataset and one seed; the findings show the generator's
  rules plus chance.
- Associations only: no query identifies causes.
- Return rate pairs returns and invoices by their own dates, so single
  months are noisy.
- Days of cover leaves out sales with unknown products.
- Closing stock is understated where a series has no snapshot on the
  closing date; the coverage figure shows by how much.
