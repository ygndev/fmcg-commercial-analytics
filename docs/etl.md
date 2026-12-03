# ETL

`python -m fmcg_analytics.etl` loads the source extract (`data/source/`) into
the PostgreSQL warehouse as one batch. It reads only the source files,
including the independent `sales_control_totals.csv`; it never reads
`data/evaluation/`.

## Setup and run

```
python -m venv .venv
.venv/Scripts/python -m pip install numpy pandas "psycopg[binary]>=3.2" pytest
createdb fmcg_dev
psql -d fmcg_dev -v ON_ERROR_STOP=1 --single-transaction -f sql/init.sql
python -m fmcg_analytics.datagen.generate --out data
python -m fmcg_analytics.etl --source data/source
```

Connection: `FMCG_DATABASE_URL` (libpq connection string or URL) or, when it
is unset, the standard `PG*` variables and `.pgpass`. Credentials are never
logged. The program prints per-file counts at the end. Exit codes: 0 success
or already loaded, 1 failed batch (traceback), 2 refused (nothing written).

## Batches and reruns

Every batch is a **full snapshot** of the extract; there is no incremental
load. The warehouse holds one snapshot at a time.

1. An advisory lock allows one load at a time. Batches left `running` by a
   killed process are marked `failed` ("abandoned").
2. The input fingerprint is the SHA-256 over the names and SHA-256 hashes of
   all expected files.
3. Without `--replace`:
   - same fingerprint as the current successful batch: "already loaded", nothing written;
   - the warehouse already holds a snapshot of other input: refused.
4. A `load_batch` row with status `running` is committed.
5. One transaction then does everything else: checks files and headers,
   replaces staging (staging holds the current batch only), validates, clears
   the previous snapshot if `--replace`, loads dimensions, cost history and
   facts, writes `load_file`, `load_row`, `validation_issue` and
   `sales_reconciliation`, checks deferred constraints and marks the batch
   `succeeded`.
6. On any error that transaction is rolled back, so the previous snapshot,
   its staging rows and its audit rows are unchanged. The batch is then
   marked `failed` with the error message, and the error is re-raised.

`--replace` is the only way to remove a loaded snapshot. Surrogate keys of a
replaced snapshot are not reused, so Power BI must refresh fully after a
replacement. Audit rows of earlier batches are kept.

## Validation

Rows are validated in pandas after staging. Nothing is repaired: invalid
values are kept in staging, and the row gets issues. Each source row ends
with one disposition:

| Disposition | Meaning | In `load_row` |
| --- | --- | --- |
| accepted | Loaded; may have warnings (`is_blocking = false` issues) | Only if it has warnings |
| rejected | At least one blocking issue; not loaded | Yes |
| duplicate | Exact copy of an earlier row; not loaded | Yes |

`load_file` counts satisfy `received = accepted + rejected + duplicate`.
`rows_unknown_reference` counts accepted sales lines loaded with a -1 key.

**Duplicates.** If every source column equals an earlier row, the earliest
row is kept and later copies are `duplicate`. If rows share a business key but
differ in any column, all of them are rejected
(`conflicting_duplicate_key`): no rule says which one is right. For targets
this means the cell has no target rather than a guessed one.

**Codes in sales lines.** A missing code rejects the row (`missing_value`),
as does a code that does not match the source format, e.g. `C12345`,
`SKU-123456`, `WH-DE01` (`malformed_code`). A well-formed code that is not in
master data loads against the -1 member with a warning (`unknown_customer`,
`unknown_product`, `unknown_warehouse`). For unknown products every
arithmetic check still runs, but the standard cost cannot be checked
(`standard_cost_unchecked` warning); no cost is invented. In inventory and
targets, unknown codes reject the row.

**Sales lines** (rejecting unless noted):

- types, numbers and dates: `invalid_document_type`, `document_type_mismatch`,
  `invalid_number`, `invalid_date`, `date_outside_period`;
- signs and money: `invalid_quantity_sign` (invoices > 0, credit notes < 0),
  `invalid_amount` (exactly two decimals), `negative_amount`,
  `gross_mismatch`, `net_mismatch`, `cost_mismatch`, `discount_out_of_range`,
  `invalid_currency`;
- fields that belong to the other document type: `unexpected_value`;
- invoice cost against the cost history: `standard_cost_mismatch`,
  `no_standard_cost`;
- warning only: `warehouse_market_mismatch`.

The extract period is the months covered by the accepted control totals.
Money is compared in integer cents; no floats are involved.

**Credit notes.** The referenced invoice line must be in the extract
(`orphan_credit_note`) and accepted (`original_line_rejected`). Customer,
product, warehouse, list price and unit cost must equal the original's, so
COGS reverses at the original cost (`credit_note_mismatch`). The credit note
must be dated after the invoice (`credit_note_before_invoice`). Credit notes
of one invoice line are taken in order of date, document number and line
number. The first one whose cumulative quantity or reversed discount exceeds
the original, and every later one, is rejected (`return_exceeds_invoice`,
`discount_reversal_exceeds`). A full return must reverse the whole discount
(`discount_reversal_mismatch`).

**Inventory.** Rows are rejected for: dates outside the period, unknown
codes, `negative_quantity` (never clipped), `stock_balance_mismatch`, and a
missing cost period (`no_standard_cost`). Continuity is checked separately,
against the previous *accepted* row of the same warehouse and SKU, as
warnings only: `snapshot_gap` (missing or rejected day) and
`opening_not_previous_closing`. No balance is rewritten.

**Targets.** `invalid_month`, unknown market, channel or category, invalid or
negative values, duplicates. Missing targets stay missing; nothing is created
for 2023 or allocated below the target grain.

**Master data** is validated first; a child whose parent was rejected is
rejected (`unknown_category`, `unknown_market`, ...). Overlapping cost periods
of one SKU are all rejected (`overlapping_cost_period`).

## Reconciliation inputs

`sales_reconciliation` gets one row per month and document type (rows with
unreadable dates in a `NULL` month). Each row has:

- control totals as supplied by the source;
- extract totals for line counts, quantities and net amounts: raw,
  duplicate and rejected. Unreadable values are counted in
  `rejected_unparsed_lines` and `rejected_unparsed_quantity_lines`, never
  treated as zero;
- the values the rejected lines' own amounts imply, kept as evidence;
- loaded warehouse totals.

The load fails if the loaded figures differ from the accepted source lines
(`load_net_difference`, `load_quantity_difference`). Differences against the
control totals are recorded as they are. Their analysis is described in
[data_quality.md](data_quality.md).

## Limitations

- Full reloads only. A full load of the default extract (1.43 million rows)
  took 106 s when the ETL was built and 131 s on a freshly created cluster
  on 3 Dec 2026; a `--replace` took 124 s. All on a local PostgreSQL 17.
- Code format patterns and the -1 policy are rules of this fictional
  source system.
- A credit note is rejected when its original line was rejected, even if the
  credit note itself is correct.
- Cross-fact checks (stock shipments against invoiced quantities) are not
  done.
