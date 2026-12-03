# Synthetic source data

All data is synthetic. The company, brands, products and customers are
invented and do not describe any real company. City names are used only to
place warehouses.

## Generate

```
python -m fmcg_analytics.datagen.generate --out data
```

Options: `--seed` (default 42), `--start` / `--end` (default 2023-01-01 to
2025-12-31), `--skus` (120), `--customers` (60), `--invoice-lines` (about
250,000; the actual count varies slightly), `--error-scale` (multiplier for
all corruption rates, 0 = none). The same options and seed give byte-identical
files. The default run took 31 s in a fresh environment (pandas 3.1, NumPy
2.4) and wrote 153 MB; `data/` is ignored by Git.

Output:

| Folder | Content | Used by |
| --- | --- | --- |
| `data/source/` | Source extract with injected data quality problems | Future ETL (the only input) |
| `data/evaluation/clean/` | Same files before corruption | Tests and evaluation only |
| `data/evaluation/corruption_manifest.csv` | One row per injected problem | Tests and evaluation only |

The ETL must not read `data/evaluation/` to repair source data.

## Files and grain

| File | Grain | Key |
| --- | --- | --- |
| `categories.csv` | Product category | `category_code` |
| `products.csv` | SKU | `sku_code` |
| `standard_costs.csv` | SKU x validity period | `sku_code`, `valid_from` |
| `markets.csv` | Market | `market_code` |
| `channels.csv` | Sales channel | `channel_code` |
| `customers.csv` | Retail account | `customer_code` |
| `warehouses.csv` | Warehouse | `warehouse_code` |
| `sales_lines.csv` | Invoice or credit note line | `document_number`, `line_number` |
| `inventory_snapshots.csv` | Day x warehouse x SKU, end of day | `snapshot_date`, `warehouse_code`, `sku_code` |
| `sales_targets.csv` | Month x market x channel x category | `target_month`, `market_code`, `channel_code`, `category_code` |
| `sales_control_totals.csv` | Month x document type | `period_month`, `document_type` |

`standard_costs.csv` feeds `warehouse.product_standard_cost` (see the
[data model](data_model.md)). `valid_to` is inclusive; the current cost has
`9999-12-31`.

`sales_control_totals.csv` holds the line count, quantity and net amount the
source system reports for its posted sales. It is computed from the posted
lines before the extract is corrupted and is never corrupted itself, so it is
independent evidence for reconciliation: duplicates, altered amounts and bad
dates in `sales_lines.csv` show up as differences against it.

`sales_lines.csv` holds invoices (`document_type = INV`) and credit notes
(`CRN`). Credit notes have negative quantities and amounts, a `return_reason`,
and `original_document_number` / `original_line_number` pointing to the
invoice line they reverse. `promotion_code` is set on invoice lines sold under
a promotion.

`inventory_snapshots.csv` has a row for every SKU a warehouse stocks, every
day from the SKU's launch, including days with zero stock. Columns:
`opening_qty`, `received_qty`, `returned_qty`, `shipped_qty`, `closing_qty`.

## Money

Amounts are exact decimals with two places, in EUR, computed as integer cents:

```
gross_amount    = quantity * unit_list_price
discount_amount = round_half_up(gross_amount * discount_rate)    (invoices)
net_amount      = gross_amount - discount_amount
cost_amount     = quantity * unit_standard_cost
gross profit    = net_amount - cost_amount
```

The discount rate is the customer's contractual rate plus the promotion's
extra discount. A credit note uses the original line's list price and
standard cost. Its discount reverses the original pro rata:
`floor(original_discount * returned_so_far / original_quantity)` minus what
earlier credit notes already reversed. A full return reverses the discount
exactly, and partial returns never reverse more than was given.

## How the data is generated

- **Products**: 5 categories, 3 fictional brands each. Pack size drives the
  price. Standard cost is 45-65% of the list price. List prices rise on
  1 January (about 3% a year); standard costs are revalued on the first of a
  month, 0-3 times per SKU. About 10% of SKUs launch during the period.
- **Markets and customers**: 6 eurozone markets with different demand levels
  and growth rates. Each market has 10 customers: 4 supermarket, 2 discount,
  2 convenience and 2 online accounts. Account size is lognormal, so a few
  accounts are large. The largest 20% (tier A) order 5 days a week, tier B 3
  days and tier C 2 days. Each customer lists a subset of the market range:
  discounters and convenience stores list fewer SKUs.
- **Demand**: expected daily units = base x customer size x market factor x
  SKU popularity x category seasonality x yearly growth. Customer-month noise
  and over-dispersed order quantities (gamma-Poisson) keep outcomes
  non-deterministic. Order quantities are whole cases.
- **Promotions**: about 3 per customer, category and year, each lasting 7-14
  days. They lift volume 1.4-2.2x and add 8-20 percentage points of discount.
  How much promotion falls in a given year varies by chance, which visibly
  moves annual growth.
- **Deliveries**: each customer is served by one warehouse in its market.
  Orders are invoiced on the order date, limited to available stock in whole
  cases; tier A accounts are served first. Unfilled quantities are lost and do
  not appear in the extract.
- **Replenishment**: each warehouse orders on Monday and Thursday, up to
  smoothed demand x (lead time + review gap + safety days), with lead times of
  3-7 days plus random delays. Supplier disruptions of 1-4 weeks hold
  deliveries back. Replenishment does not anticipate promotions. Stockouts
  therefore follow promotions, disruptions and very large single orders.
- **Returns**: 0.8-3.5% of invoice lines (highest online) get one, sometimes two,
  credit notes 3-45 days later. Overstock and wrong deliveries come back as
  whole cases and go back into stock. Damaged and quality returns are in units
  and are written off.
- **Targets**: built from the prior year's actuals of the same month, market,
  channel and category, plus planned volume growth by category and market, a
  3% planned price increase and noise. Budgets are rounded to whole euros. They
  exist from the second year of data; actuals of the target year are never
  used.

## Data quality scenarios

Applied to `data/source/` only; rates are shares of rows in the affected file
(see `DEFAULT_RATES` in `fmcg_analytics/datagen/corruption.py`). No row gets
more than one problem.

| Scenario | File | Change |
| --- | --- | --- |
| `duplicate_invoice_line` | sales_lines | Exact copy inserted after the original |
| `missing_mandatory_value` | sales_lines | Customer, SKU, date, quantity or net amount emptied |
| `unknown_product_code` | sales_lines | SKU replaced with a code not in products |
| `unknown_customer_code` | sales_lines | Customer replaced with a code not in customers |
| `invalid_transaction_date` | sales_lines | Impossible date (`YYYY-02-30`) or a date ten years ahead |
| `invalid_quantity` | sales_lines | Invoice quantity set to 0 or made negative; amounts unchanged |
| `revenue_mismatch` | sales_lines | Net amount shifted by 1-50 EUR |
| `duplicate_inventory_key` | inventory_snapshots | Second row for the same key with a different closing quantity |
| `negative_inventory` | inventory_snapshots | Closing quantity set negative |
| `duplicate_target_key` | sales_targets | Second row for the same key with net revenue +5% |

The manifest lists `scenario`, `source_file`, `record_id` (key columns joined
with `|`), `column`, `original_value` and `modified_value`. For exact
duplicates, `column` and the values are empty.

## Limitations

- Sell-in only; no point-of-sale data, no off-invoice trade spend, no order
  quantities (so no fill rate).
- One price list for all markets and channels; no price elasticity.
- Customers never change channel, warehouse or market; no SKUs are delisted.
- Promotions are not in a separate file; only their codes appear on lines.
- Behaviour comes from simple rules with fixed parameters. It is meant to be
  plausible and explainable, not calibrated to any real market.
