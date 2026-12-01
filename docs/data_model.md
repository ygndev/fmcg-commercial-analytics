# Data model

Proposed star schema for PostgreSQL, reused as the Power BI semantic model.
Three fact tables at different grains share conformed dimensions.

## Conventions

- Surrogate keys are integers (`*_key`). Source natural keys (`sku_code`,
  `customer_code`, ...) are kept as unique columns for tracing back to source.
- `date_key` is an integer `YYYYMMDD`.
- Every dimension has an "Unknown" row with key `-1`. Fact rows with codes not
  found in a dimension are loaded against it, so totals still reconcile to the
  source, and are reported on the data quality page.
- Dimensions are type 1 (overwritten). Attributes that must be kept as they
  were at transaction time, such as a customer's channel, are stored on the
  fact row instead.
- Amounts are `numeric(14, 2)` in EUR; units are integers.

## Dimensions

| Table | Grain | Key | Main attributes |
| --- | --- | --- | --- |
| `dim_date` | One row per calendar day | `date_key` | date, month start date, month, quarter, year, ISO week, is_working_day |
| `dim_market` | One row per market | `market_key` | market code, name, region |
| `dim_channel` | One row per channel | `channel_key` | channel name |
| `dim_category` | One row per category | `category_key` | category name |
| `dim_product` | One row per SKU | `product_key` | sku_code, name, brand, `category_key`, pack size, units per case, launch date |
| `dim_customer` | One row per retailer account | `customer_key` | customer_code, name, customer tier, current market, current channel |
| `dim_warehouse` | One row per warehouse | `warehouse_key` | warehouse code, name, city |

`dim_category` is separate from `dim_product` because targets are set at
category level and need a dimension they can join to (see below).

## Facts

### `fact_sales`: transaction grain

**Grain**: one row per invoice line or credit note line.

| Column | Notes |
| --- | --- |
| `invoice_number`, `invoice_line_number` | Degenerate dimension (invoice or credit note number); unique together |
| `original_invoice_number`, `original_invoice_line_number` | Credit note lines only: the invoice line being reversed |
| `date_key` | Invoice or credit note date |
| `product_key`, `customer_key`, `warehouse_key` | Warehouse that shipped the goods or received the return |
| `market_key`, `channel_key` | Customer's market and channel on the invoice date |
| `is_return` | True for credit note lines |
| `invoiced_units` | Negative on return lines |
| `gross_sales_amount`, `trade_discount_amount`, `net_revenue_amount` | Negative on return lines |
| `cogs_amount` | `invoiced_units` x standard cost on the original invoice date |

Line grain keeps row counts comparable with the source extract. All measures
are additive. Ordered quantities are not in the source, so there is no order
fill rate.

### `fact_inventory_snapshot`: periodic snapshot grain

**Grain**: one row per day x SKU x warehouse, end of day.

| Column | Notes |
| --- | --- |
| `date_key` | Snapshot date |
| `product_key`, `warehouse_key` | Unique together with `date_key` |
| `market_key` | Market the warehouse supplies |
| `on_hand_units` | Never negative |
| `stock_value_amount` | `on_hand_units` x standard cost on the snapshot date |

A row exists for every SKU the warehouse stocks, for each day from the SKU's
launch, including zero stock, so that out-of-stock days can be
counted. Stock measures are semi-additive:
sum across product, warehouse and market; take the last snapshot across time.

### `fact_sales_target`: periodic plan grain

**Grain**: one row per month x market x channel x category.

| Column | Notes |
| --- | --- |
| `date_key` | First day of the month |
| `market_key`, `channel_key`, `category_key` | Unique together with `date_key` |
| `target_net_revenue` | EUR |
| `target_units` | Consumer units |

## Handling the different grains

| | `fact_sales` | `fact_inventory_snapshot` | `fact_sales_target` |
| --- | --- | --- | --- |
| Time | Day | Day (end of day) | Month |
| Product | SKU | SKU | Category |
| Geography | Market | Market (via warehouse) | Market |
| Channel | Yes | No | Yes |
| Customer | Yes | No | No |
| Warehouse | Yes | Yes | No |
| Time aggregation | Sum | Last snapshot | Sum |

Decisions:

- **Targets are not allocated down** to day, SKU or customer. Any allocation
  rule would be an invented number. Comparison with actuals happens only at the
  shared grain: month (or above) x market x channel x category.
- **Month-level target in a daily date table.** Targets join to `dim_date` on
  the first day of the month. Target measures return blank when the date
  filter is below month level, otherwise a single-day filter would show the
  whole month's target.
- **Category via `dim_category`.** Actuals reach category through
  `dim_product`; targets join directly. Category slicers must use
  `dim_category`, not the category attribute on `dim_product`, to filter both.
- **Inventory has no channel or customer.** Slicers on those dimensions do not
  filter stock measures. The report must make this visible rather than show
  unfiltered stock next to filtered sales without comment.
- **Market and channel are stored on `fact_sales`** instead of being read
  through `dim_customer`, so a customer moving channel does not restate
  history, and so the same `dim_market` and `dim_channel` filter all three
  facts.

## Relationships

All relationships are one-to-many, single direction, from dimension to fact.

| From (one) | To (many) | Key |
| --- | --- | --- |
| `dim_date` | `fact_sales`, `fact_inventory_snapshot`, `fact_sales_target` | `date_key` |
| `dim_market` | `fact_sales`, `fact_inventory_snapshot`, `fact_sales_target` | `market_key` |
| `dim_channel` | `fact_sales`, `fact_sales_target` | `channel_key` |
| `dim_category` | `dim_product`, `fact_sales_target` | `category_key` |
| `dim_product` | `fact_sales`, `fact_inventory_snapshot` | `product_key` |
| `dim_customer` | `fact_sales` | `customer_key` |
| `dim_warehouse` | `fact_sales`, `fact_inventory_snapshot` | `warehouse_key` |

```mermaid
erDiagram
    dim_date ||--o{ fact_sales : ""
    dim_date ||--o{ fact_inventory_snapshot : ""
    dim_date ||--o{ fact_sales_target : ""
    dim_market ||--o{ fact_sales : ""
    dim_market ||--o{ fact_inventory_snapshot : ""
    dim_market ||--o{ fact_sales_target : ""
    dim_channel ||--o{ fact_sales : ""
    dim_channel ||--o{ fact_sales_target : ""
    dim_category ||--o{ dim_product : ""
    dim_category ||--o{ fact_sales_target : ""
    dim_product ||--o{ fact_sales : ""
    dim_product ||--o{ fact_inventory_snapshot : ""
    dim_customer ||--o{ fact_sales : ""
    dim_warehouse ||--o{ fact_sales : ""
    dim_warehouse ||--o{ fact_inventory_snapshot : ""
```

## Reconciliation support

Each source extract comes with control totals (row count, units, net revenue
per market and month). They are loaded unchanged into a `load_control` table
with the file name and load timestamp. Reconciliation compares these totals
with `fact_sales` and with Power BI measure output (KPI 14 in the
[KPI dictionary](kpi_dictionary.md)).
