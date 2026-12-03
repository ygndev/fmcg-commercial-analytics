# Data quality and reconciliation

How source problems reach the reports, and how to see them. The views are in
[`sql/07_data_quality.sql`](../sql/07_data_quality.sql). All figures below
are from the synthetic demonstration extract (seed 42); they describe the
injected scenarios, not any real business.

## Current batch and history

The warehouse facts hold exactly one load: the latest batch with status
`succeeded`. A failed load rolls back, and `--replace` removes the previous
snapshot. Audit tables keep every batch. The data quality views read them
through `reporting.current_batch`, so batches are never mixed.
`reporting.load_file_status` is the load history across all batches.

## Sales reconciliation

**Grain:** month x document type, the grain of the independent control file
`sales_control_totals.csv`. There are no independent totals per market, so
none are reported.

**Signs:** quantities and amounts are signed as in the source. Invoices are
positive and credit notes negative, so a credit note line reduces control,
raw, rejected and loaded figures alike.

**Figures per bucket** (`reporting.sales_reconciliation`):

| Figure | Source |
| --- | --- |
| `control_*` | Control file: what the source system posted. Independent of the extract |
| `raw_*` | All extract lines in the bucket |
| `duplicate_*` | Exact copies dropped by the ETL |
| `rejected_*` | Lines rejected by validation |
| `accepted_*` | raw - duplicate - rejected |
| `loaded_*` | Read back from `fact_sales` |

Equations, for line counts, quantities and net amounts alike:

```
accepted    = raw - duplicate - rejected
load_diff   = loaded - accepted                  must be 0; the ETL fails otherwise
unexplained = control - loaded - rejected        independent check
```

Sums include only parseable values. A line whose net amount or quantity
cannot be read is counted in `rejected_unparsed_lines` /
`rejected_unparsed_quantity_lines`. Its value is unknown, never zero.

**Bucket status:**

| Status | Meaning |
| --- | --- |
| `controlled` | The month has a control total; `unexplained` is computed |
| `missing_control` | Month inside the extract period without a control total |
| `outside_period` | Parseable date outside the control months (e.g. ten years ahead) |
| `unallocatable` | Date missing or unreadable; no month can be assigned (`period_month` NULL) |

Lines in the last two statuses are rejected. Their amounts are known but
belong to an unknown month, so they are shown apart and never moved to an
invented month.

**Totals per document type** (`reporting.sales_reconciliation_totals`):

```
unexplained_signed    = sum of bucket unexplained            (controlled buckets)
unexplained_abs       = sum of |bucket unexplained|          shows offsetting errors
overall_unexplained   = sum(control) - sum(loaded) - sum(rejected), all buckets
allocation_effect     = unexplained_signed - overall_unexplained
residual_unexplained  = overall_unexplained - implied - arithmetic_gap
```

Evidence from the rejected lines' own values. These explain differences;
they are not corrections, and nothing is loaded from them.

- `rejected_implied_net_amount`: gross - discount of lines whose net amount
  is unreadable.
- `rejected_net_arithmetic_gap`: (gross - discount) - net, where all three
  are readable.
- `rejected_implied_quantity` and `rejected_quantity_arithmetic_gap`: the
  same for quantity, using gross / list price, only where the division is
  exact.

### Measured on the synthetic extract

| | INV | CRN |
| --- | ---: | ---: |
| Control net amount | 284,167,181.59 | -953,035.35 |
| Loaded net amount | 283,238,464.13 | -945,863.75 |
| Rejected net amount (parseable) | 866,109.83 | -7,171.60 |
| Load difference | 0.00 | 0.00 |
| Unexplained, signed sum of months | 294,975.74 | -2,279.95 |
| Unexplained, sum of absolute month values | 294,975.74 | 2,279.95 |
| Allocation effect (unallocatable + outside period) | 232,368.11 | -2,279.95 |
| Overall unexplained | 62,607.63 | 0.00 |
| Implied amount of 45 lines without net amount | 62,687.79 | 0.00 |
| Arithmetic gap of mismatching lines | -80.16 | 0.00 |
| Residual | 0.00 | 0.00 |

The figure first reported for the ETL, 292,695.79, was the signed sum over all
72 controlled buckets, INV and CRN together. Of it:

- 230,088.16 are known amounts of 180 rejected lines that cannot be placed
  in their month: 121 with an unreadable or missing date (EUR 162,178.13)
  and 59 dated outside the extract period (EUR 67,910.03).
- 62,607.63 is explained by the lines' own values: 45 lines with no net
  amount (implying 62,687.79), and 243 lines whose stated net differs from
  gross - discount by -80.16 in total.

The residual is 0.00. Quantities behave the same way. INV's overall
unexplained quantity of 81,428 units equals 18,350 units implied for the 52
lines without a quantity plus 63,078 units of gap on lines with an altered
quantity. All 36 INV months and 3 CRN months carry a non-zero difference.

## Data quality metrics

`reporting.data_quality_summary`, one row per source file:

| Metric | Definition |
| --- | --- |
| rows_received | Data rows in the file |
| rows_accepted | Loaded rows, with or without warnings |
| rows_accepted_with_warnings | Loaded rows with at least one non-blocking issue |
| rows_accepted_clean | Loaded rows without any issue |
| rows_rejected / rows_duplicate | Not loaded |
| rows_with_issues | Rows with any issue (rejected + duplicate + warned) |
| issue_count / error_count | Issues, not rows; a row can have several |
| rows_unknown_reference | Accepted rows loaded with a -1 key |
| acceptance_rate | rows_accepted / rows_received |
| clean_rate | rows_accepted_clean / rows_received |
| rejection_rate, duplicate_rate | rows_rejected, rows_duplicate / rows_received |

Every row has exactly one disposition, so accepted + rejected + duplicate =
received. `reporting.validation_issue_summary` counts issues and distinct
affected rows per file, rule, column and severity. A row with issues under
two rules appears under both, so affected rows must not be summed across
rules. Issues are never joined to fact rows, so no amount is multiplied.
There is no composite quality score.

Measured for `sales_lines.csv`: 243,447 received, 242,209 accepted (361 with
warnings), 752 rejected, 486 duplicates. That gives an acceptance rate of
0.994915, a clean rate of 0.993432 and a rejection rate of 0.003089. There
were 2,085 issues on 1,599 rows. For `inventory_snapshots.csv`: 1,183,245
received, 592 rejected and 353 accepted with a continuity warning. For
`sales_targets.csv`: 28 of 2,894 rejected.

## Inventory against sales

`reporting.inventory_sales_reconciliation`, one row per day x warehouse x
product. Each side is aggregated to this grain, then the two are full outer
joined:

- **stock side:** `shipped_quantity` and `returned_quantity` from the snapshots;
- **sales side:** `invoiced_quantity`, the sum of loaded invoice lines, and
  `restocked_credit_quantity`, the sum of credit notes with reason
  `OVERSTOCK` or `WRONG_DELIVERY`. Only those go back into stock;
  `DAMAGED` and `QUALITY` returns are written off.

Net signed quantities are never compared with shipments. NULL on either
side means no row, not zero.

`check_status`: `unresolved_key` (sales under product or warehouse -1; never
assigned to a guessed SKU), `missing_snapshot`, `missing_sales`,
`quantity_mismatch`, `return_mismatch`, `matched`.

Measured (1,182,961 cells):

| check_status | Cells |
| --- | ---: |
| matched | 1,181,675 |
| missing_sales | 733 |
| quantity_mismatch | 230 |
| unresolved_key | 240 |
| missing_snapshot | 68 |
| return_mismatch | 15 |

Within the ETL's own data, 585 of the non-matched cells have a rejected or
unknown-coded sales line, or a rejected snapshot, on the same day,
warehouse and SKU. The other 461 do not, because the corrupted field is
itself part of the key: a missing or invalid date or SKU, or an unknown SKU.
The external evaluation traces all 1,046 to injected records.

## Coverage

**Targets.** `reporting.target_coverage` has one row per month x market x
channel x category with sales or targets. A NULL target means missing; a
zero target is stored as 0 and has its own status.

| coverage_status | Cells | Actual net |
| --- | ---: | ---: |
| target_and_actuals | 2,866 | 195,200,113.32 |
| target_rejected | 14 | 1,020,282.39 |
| unassigned_actuals | 192 | 324,988.65 |
| no_budget_for_month (2023) | 1,517 | 85,747,216.02 |

The 14 `target_rejected` cells are those whose target rows were rejected as
conflicting duplicates; staging shows the source did send a target, which
separates them from `missing_target` (no row sent). In budget months, comparable cells hold 98.95%
(2024) and 99.66% (2025) of loaded net revenue. The rest is in cells
without a target or with unknown keys.

`is_comparable` = the month is complete in the loaded data
(`reporting.sales_coverage.last_complete_month_start`), and the cell has a
target above zero with known market, channel and category.

Power BI behaviour:

- Achievement % = SUM(actual) / SUM(target) over comparable cells only.
- Show the coverage share next to it: actual in comparable cells / all
  actual in the selection. When it is below 100%, show a warning instead of
  silently dropping sales.
- Never treat a missing target as 0.
- Return blank for partial months; there is no pro-rating.
- Do not compute a percentage for zero targets.

**Inventory.** `reporting.inventory_coverage`, one row per warehouse x
product x month:

- `expected_days`: from the product's first snapshot in that warehouse to
  the batch's last snapshot date;
- `snapshot_days`: days with a row;
- `missing_days`: the difference;
- `zero_stock_days`: days that exist and show zero stock.

A missing day is not a zero-stock day. Measured: 354 missing days in 353
warehouse-product-months, against 72,295 zero-stock days.

## External evaluation

```
python -m fmcg_analytics.evaluation --data data
```

This reads the clean baseline and corruption manifest; the ETL never does.
It reports four things:

- **events:** each manifest entry, and whether it was handled as intended;
- **records:** dirty rows labelled injected (not an unchanged first copy
  of a clean row) or clean, against whether they got any issue;
- **sales_impact:** net revenue by outcome, valued at the true baseline
  amounts;
- **inventory_sales_exceptions:** non-matched cells traced to injected
  records.

Measured:

- **Events:** none of the 1,947 events was missed. 120 of 121 unknown
  customer codes and 241 of 243 unknown product codes were accepted with a
  warning. The other 3 were rejected, because their credit note no longer
  matched its invoice.
- **Records:**
  - Sales: all 1,578 injected rows were flagged. 21 clean rows were
    rejected: credit notes of rejected or altered invoices.
  - Inventory: all 355 injected rows were flagged. 237 clean rows were
    rejected by the conflicting-duplicate policy, and 353 clean rows got a
    continuity warning.
  - Targets: 14 injected rows flagged, 14 clean rows rejected by the same
    policy.
- **Sales impact:** rejected INV lines are worth EUR 928,717.46 at their
  true values. INV lines accepted with an unknown key carry EUR 434,598.12.
  Together with the accepted lines (EUR 282,803,866.01), this equals the
  control total exactly.

These are counts for the injected scenarios. They are not a precision or
recall figure for data in general.

## Timings

On the full synthetic load (1.18 million snapshots, 242,209 sales lines,
local PostgreSQL 17), second run of each query:

| View | Time |
| --- | --- |
| data_quality_summary, validation_issue_summary, sales_reconciliation_totals | under 4 ms |
| target_coverage | 0.2 s |
| inventory_coverage | 0.6 s |
| inventory_sales_reconciliation, all rows | 1.0 s |

The inventory join is one hash full join of the snapshot table with
215,294 aggregated sales cells (EXPLAIN ANALYZE: 1.5 s including the
grouping). No index or materialised view was added; nothing measured
needed one.

## Reproduce

```
python -m fmcg_analytics.datagen.generate --out data
python -m fmcg_analytics.etl --source data/source
psql -d fmcg_dev -c "SELECT * FROM reporting.sales_reconciliation_totals"
psql -d fmcg_dev -c "SELECT * FROM reporting.data_quality_summary"
psql -d fmcg_dev -c "SELECT check_status, count(*) FROM reporting.inventory_sales_reconciliation GROUP BY 1"
python -m fmcg_analytics.evaluation --data data
```

## Limitations

- Independent totals exist only for sales, per month and document type.
  Inventory and targets have no control file.
- The evidence columns assume the source system posted gross - discount
  and gross / price. They explain the synthetic differences completely; on
  other data a residual may remain, and it is shown, not hidden.
- Restocked returns are compared on the credit note date and warehouse,
  as the source books them.
