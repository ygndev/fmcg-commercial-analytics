# Data model

PostgreSQL star schema, implemented in [`sql/`](../sql), and used as the
Power BI semantic model. Three fact tables at different grains share
conformed dimensions. Setup instructions are in the [README](../README.md).

| Schema | Content |
| --- | --- |
| `staging` | One table per source file; every value stored as received (text) |
| `warehouse` | Dimensions, facts, standard cost history, load control |
| `reporting` | Views read by Power BI |

## Conventions

- Surrogate keys are integers (`*_key`). Source codes (`sku_code`,
  `customer_code`, ...) are unique columns for tracing back to the source.
- `date_key` is an integer `YYYYMMDD`. `dim_date` covers 2020-2030.
- Amounts are EUR in `numeric(14, 2)` (unit prices and costs
  `numeric(12, 2)`), the exact two-decimal values of the source files. No
  floating-point types are used. Quantities are integers in consumer units.
- Dimensions are type 1 (overwritten). Values that must stay as they were at
  transaction time, such as a customer's market and channel, are stored on the
  fact row.
- Every warehouse row records the `batch_id` of the load that wrote it.

### Unknown members

Each dimension except `dim_date` has an "Unknown" row with key `-1` and code
`(unknown)`. A key of -1 is used only when a sales line carries a code that
is present but not found in master data (for example a customer created after
the master extract). The row is loaded so that totals still reconcile, and a
non-blocking validation issue is logged.

The ETL does **not** use -1 for:

- missing (empty) mandatory values, or invalid dates, quantities or amounts:
  the row is rejected;
- inventory snapshots and targets: an unknown code would merge different
  source rows onto one key, so those rows are rejected. CHECK constraints
  (`*_key > 0`) enforce this.

## Dimensions

| Table | Grain | Key | Business key | Attributes |
| --- | --- | --- | --- | --- |
| `dim_date` | Calendar day | `date_key` | `full_date` | year, quarter, month, month name, month start date, ISO year/week/day, `is_working_day` (Mon-Fri) |
| `dim_market` | Market | `market_key` | `market_code` | name, region, currency |
| `dim_channel` | Channel | `channel_key` | `channel_code` | name |
| `dim_category` | Category | `category_key` | `category_code` | name |
| `dim_product` | SKU | `product_key` | `sku_code` | name, brand, `category_key`, pack size, units per case, launch date |
| `dim_warehouse` | Warehouse | `warehouse_key` | `warehouse_code` | name, city, `market_key` (market supplied) |
| `dim_customer` | Retail account | `customer_key` | `customer_code` | name, tier, current `market_key`, `channel_key`, `warehouse_key` |

`dim_category` is separate from `dim_product` because targets are set per
category and need a dimension they can join to.

## Facts

### `fact_sales`: transaction grain

**Grain**: one invoice line or credit note line.
**Primary key**: `document_number`, `line_number`.

| Column | Notes |
| --- | --- |
| `document_type` | `INV` or `CRN` |
| `date_key` | Document date |
| `customer_key`, `product_key`, `warehouse_key` | Warehouse that shipped the goods or received the return |
| `market_key`, `channel_key` | Customer's market and channel on the document date |
| `quantity` | Positive on invoices, negative on credit notes |
| `unit_list_price`, `gross_amount`, `discount_amount`, `net_amount` | Signed like quantity |
| `unit_standard_cost`, `cogs_amount` | See standard cost history |
| `gross_profit_amount` | Generated: `net_amount - cogs_amount` |
| `promotion_code` | Invoices sold under a promotion |
| `return_reason`, `original_document_number`, `original_line_number` | Credit notes only; foreign key to the invoice line being reversed |

Row-level CHECKs: `gross = quantity x unit_list_price`,
`net = gross - discount`, `cogs = quantity x unit_standard_cost`. Invoices
have quantity > 0, discount between 0 and gross, and no reference. Credit
notes have quantity < 0, discount between gross and 0, a return reason and a
reference. Negative amounts on credit notes are therefore valid. The
self-reference is deferrable, so one batch may insert a credit note before
its invoice. All amounts are additive. There is no order fill rate, because
ordered quantities are not in the source.

### `fact_inventory_snapshot`: periodic snapshot grain

**Grain**: one SKU in one warehouse at the end of one day.
**Primary key**: `date_key`, `warehouse_key`, `product_key`.

| Column | Notes |
| --- | --- |
| `market_key` | Market the warehouse supplies |
| `opening_quantity`, `received_quantity`, `returned_quantity`, `shipped_quantity`, `closing_quantity` | All >= 0; CHECK `opening + received + returned - shipped = closing` |
| `unit_standard_cost` | Cost valid on the snapshot date |
| `stock_value_amount` | Generated: `closing_quantity x unit_standard_cost` |

There is a row for every SKU the warehouse stocks, for every day from the
SKU's launch, including zero-stock days. Stock measures are semi-additive:
sum them across product, warehouse and market, and take the last snapshot
over time.

### `fact_sales_target`: periodic plan grain

**Grain**: one month x market x channel x category.
**Primary key**: `date_key` (first day of the month, CHECKed),
`market_key`, `channel_key`, `category_key`.

| Column | Notes |
| --- | --- |
| `target_net_amount` | EUR, >= 0 |
| `target_quantity` | Consumer units, >= 0 |

A missing row means there is no target; a target of zero is stored as 0.
Targets exist from 2024. Nothing is invented for 2023, and nothing is
allocated below this grain.

### `product_standard_cost`: cost history

The effective-dated standard unit cost per product, from
`standard_costs.csv`.

- **Primary key**: `product_key`, `valid_from`. It also serves the lookup
  "cost on date D" (`valid_from <= D ORDER BY valid_from DESC LIMIT 1`).
- `valid_to` is inclusive; the current cost has `9999-12-31`.
- An exclusion constraint (`btree_gist`) prevents overlapping periods for one
  product.

Applicable cost:

- **Invoice line**: the cost valid on the invoice date. The ETL checks that
  the line's `unit_standard_cost` equals it.
- **Credit note**: the original invoice line's unit cost, not the cost on
  the credit note date, so that a return reverses exactly the COGS that was
  booked.
- **Inventory snapshot**: the cost valid on the snapshot date.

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
  rule would produce invented numbers. Actuals are compared with targets only
  at the shared grain: month (or above) x market x channel x category, and
  only for complete months (`reporting.sales_coverage`).
- **Month-level targets in a daily date table.** Targets join to `dim_date` on
  the first day of the month. Target measures return blank below month level.
- **Category via `dim_category`.** Sales and stock reach category through
  `dim_product`; targets join directly. There is one path from category to
  each fact. `reporting.dim_product` has no category name, so slicers have to
  use `dim_category`.
- **Market and channel are stored on the facts**, not read through
  `dim_customer` or `dim_warehouse`. A customer moving channel does not
  restate history, and the same `dim_market` filters all three facts. The
  market and channel on `dim_customer` and `dim_warehouse` are exposed in the
  reporting views as labels, not keys, to avoid a second relationship path.
- **Inventory has no channel or customer.** Slicers on those dimensions do not
  filter stock measures.

## Relationships (Power BI)

The planned Power BI model uses `reporting.target_coverage` in place of
`fact_sales_target` (same keys, plus status and comparability); see
[business_analysis.md](business_analysis.md#power-bi-model-design-for-phase-07). The implemented model is described in [powerbi_model.md](powerbi_model.md).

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

## Staging

One table per source file, with the file's columns in the same order and
names, all `text` and nullable, so empty strings, impossible dates and
malformed numbers are stored exactly as received. The only constraints are on
the metadata: `batch_id` (references `load_batch`), `source_file`,
`source_row_number` (1-based data row, header excluded; primary key with the
other two) and `ingested_at`. Staging holds the rows of the current batch
only; see [ETL](etl.md).

## Load control and reconciliation

| Table | Grain | Purpose |
| --- | --- | --- |
| `load_batch` | Load run | Input fingerprint (SHA-256), status (`running`, `succeeded`, `failed`), timestamps, error message of a failed run |
| `load_file` | Batch x source file | SHA-256 of the file; rows received, accepted, rejected, duplicate; accepted rows with an unknown reference |
| `load_row` | Batch x file x source row | One disposition (`accepted`, `rejected`, `duplicate`) for each row that had any issue |
| `validation_issue` | One issue | Rule, column, raw value and whether it blocks the row; many per `load_row` |
| `sales_reconciliation` | Batch x month x document type | Control vs extract vs warehouse line counts, quantities and net amounts, plus evidence from rejected lines |

Disposition and issues are separate, so a row with three issues is one
rejected row. CHECKs on `load_file` enforce
`rows_received = rows_accepted + rows_rejected + rows_duplicate` and
`rows_unknown_reference <= rows_accepted`.

`sales_reconciliation` keeps two kinds of figures apart:

- `control_*`: independent totals from `sales_control_totals.csv`, produced
  by the source system from its posted sales and not from the extract file;
- everything else: computed by the ETL from the extract (`raw_*`,
  `duplicate_*`, `rejected_*`) or from the warehouse (`loaded_*`).

Equations (net amounts; line counts work the same way):

```
accepted    = raw - duplicate - rejected
load_diff   = loaded - accepted                    -- must be 0
unexplained = control - loaded - rejected          -- independent check
```

`unexplained` is non-zero when amounts were altered in the extract, are
unreadable (counted in `rejected_unparsed_lines`), or a bad date moved a row
into another month. Rows whose date cannot be parsed go to the
`period_month IS NULL` bucket, which has no control figure. The ETL must not
use the clean baseline or the corruption manifest; they are test fixtures.

## Rules left to the ETL

These span rows or tables, so the ETL ([etl.md](etl.md)) checks them and
reports validation issues; they are not enforced by triggers:

- a credit note references an `INV` line with the same customer, product,
  warehouse, list price and unit cost, and is dated after it;
- the cumulative returned quantity of an invoice line does not exceed the
  invoiced quantity, and reversed discount does not exceed the original;
- an invoice's `unit_standard_cost` equals the cost valid on its date;
- the fact's `market_key` and `channel_key` are the customer's (the ETL
  derives them from the customer);
- opening stock equals the previous accepted day's closing stock (warning).
  Shipped quantity against invoiced quantity per day, warehouse and SKU is
  not checked yet;
- exact duplicate source rows: the first is accepted and later copies are
  marked `duplicate`. Rows with the same key but different values are all
  rejected.

## Indexes

Primary keys and unique constraints provide the indexes for business keys,
the inventory and target grain (leading `date_key` for date filters) and cost
lookups. Additional indexes:

- `fact_sales (date_key)`: month and date-range reads for reconciliation
  and partial reloads;
- `fact_sales (original_document_number, original_line_number)`, partial,
  for credit notes only: returned quantity per invoice line and FK checks;
- `validation_issue (batch_id, source_file, source_row_number)`: issues per
  source row;
- the GiST index behind the cost-period exclusion constraint.

Foreign-key columns on the facts are not indexed: dimension rows are not
deleted, and Power BI imports whole tables. No performance has been measured
yet.

## Reporting views

Each fact view keeps the grain of one warehouse table. Where facts are
compared (inventory against sales, actuals against targets), each side is
aggregated to the shared grain first; facts are never joined line by line.

| View | Grain |
| --- | --- |
| `dim_date`, `dim_market`, `dim_channel`, `dim_category`, `dim_product`, `dim_warehouse`, `dim_customer` | One row per dimension member (including -1) |
| `fact_sales` | Invoice or credit note line; adds `is_return` |
| `fact_inventory_snapshot` | Day x warehouse x SKU (semi-additive) |
| `fact_sales_target` | Month x market x channel x category |
| `sales_coverage` | One row: first and last sales date, last complete month |
| `load_file_status` | Batch x source file, all batches (load history) |
| `current_batch` | One row: the batch whose rows are in the warehouse |
| `data_quality_summary` | Source file (current batch) |
| `validation_issue_summary` | Source file x rule x column x severity (current batch) |
| `sales_reconciliation` | Month x document type (current batch), with bucket status |
| `sales_reconciliation_totals` | Document type (current batch) |
| `inventory_sales_reconciliation` | Day x warehouse x product |
| `target_coverage` | Month x market x channel x category |
| `inventory_coverage` | Warehouse x product x month |

The last eight are described in [data_quality.md](data_quality.md).
