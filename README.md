# fmcg-commercial-analytics

An end-to-end analytics engineering and business intelligence project for a
**fictional** European FMCG manufacturer, referred to as "the Company". The
Company, its products, customers, all data and all commercial figures in this
repository are synthetic. The project is not affiliated with Procter & Gamble
or any other real FMCG company or retailer.

## Business problem

The Company sells packaged consumer goods to retailers in six eurozone markets
through four retail channels. Commercial, finance and supply chain teams each
build their own spreadsheets from ERP extracts, so revenue, margin and stock
figures differ between reports and nobody can say which number is correct.

The project builds one reporting model that:

- monitors revenue, gross profit, sales volume and target achievement;
- shows stock levels, days of cover and stockouts;
- detects data quality issues and reconciles loaded sales with independent
  control totals.

## Power BI report

Three report pages in Power BI Desktop, built on a local PostgreSQL
warehouse. Screenshots taken in Desktop with English (United States) display
settings; every figure comes from the synthetic data.

### Commercial performance

![Commercial performance page](docs/images/commercial.png)

Net revenue, gross margin, growth and target achievement for one year, with
monthly actual versus target, revenue by market, margin by category and a
channel table.

- **Filters:** Year (single select, default 2025), Market, Category,
  Channel. Year, Market and Category are synced with page 2.
- **Growth** is shown only for a complete year or month that has a prior
  year in the data. For 2023 the card says "Not available".
- **Targets** compare only cells with a valid budget. Missing or rejected
  targets are not treated as zero: the coverage card shows the share of
  revenue without a valid target (99.7 % covered in 2025, 0 % in 2023).

### Inventory and operations

![Inventory and operations page](docs/images/inventory.png)

Closing stock, days of cover and out-of-stock rate, month-end stock value,
stockouts by category, a warehouse table and the SKU-warehouse series with
the most stockouts.

- **Filters:** Year, Market, Category, Warehouse. There is no Channel or
  Customer slicer: stock has neither.
- **Closing stock** is taken on the last snapshot date of the selection and
  never summed over dates.
- **Coverage:** when a series has no snapshot on the closing date, the
  coverage card drops below 100 % (99.9 % in 2025) and says the stock is
  understated, not zero.
- The stockout table lists only series with at least 180 observed days, and
  is not filtered by clicks on the monthly chart.

### Data quality and reconciliation

![Data quality and reconciliation page](docs/images/data_quality.png)

What the ETL loaded, rejected and flagged in load batch 1, and how the
loaded sales reconcile with the independent control totals.

- **Scope:** these tables describe the load as a whole and are not related
  to dates, markets or categories. The slicers of pages 1 and 2 do not apply,
  and the page says so.
- **Rows and issues** are counted separately: one row can fail several rules.
  Acceptance rate and clean rate are shown side by side; there is no combined
  quality score.
- **Rejected rows** were not loaded and not repaired.
- **Reconciliation:** the signed and absolute unexplained differences are
  shown per month (39 of 72 month buckets differ, € 297,256 absolute). The
  residual after row evidence is € 0 for the whole period, which does not
  mean that every month reconciles.

## Scope

In scope: sell-in sales (Company to retailer), daily inventory snapshots per
warehouse, monthly sales targets, 2023-2025.

Out of scope: sell-out / point-of-sale data, forecasting, promotions planning,
non-euro markets, real-time or incremental refresh, publishing to the Power BI
service.

## Data architecture

```mermaid
flowchart LR
    A[Synthetic CSV extract<br/>11 files incl. control totals<br/>1.43 M rows, injected errors] --> B[Python ETL<br/>validation rules]
    B --> C[(staging<br/>source values as text)]
    C --> D[(warehouse<br/>dimensions, facts,<br/>load control)]
    B -->|rejected rows, issues,<br/>reconciliation buckets| D
    D --> E[(reporting views<br/>star schema +<br/>data quality views)]
    E --> F[Power BI semantic model<br/>import, TMDL]
    F --> G[Report pages<br/>PBIR]
```

- **Source generation** (`fmcg_analytics/datagen`): a seeded simulation of
  orders, returns, stock and budgets, with documented errors injected into
  the extract (duplicates, invalid dates, unknown codes, amount mismatches,
  negative stock). The same seed gives byte-identical files.
- **ETL** (`fmcg_analytics/etl`): loads the whole extract as one batch in a
  single transaction, validates every row against explicit rules, rejects or
  flags rows with a recorded reason, and keeps raw values in `staging`.
- **Warehouse** (`sql/`): a dimensional model in PostgreSQL with sales lines,
  daily inventory snapshots and monthly targets as facts, plus load control
  tables. `reporting` views are the only interface for Power BI, which reads
  them with a read-only role.
- **Data quality and reconciliation** (`sql/07_data_quality.sql`): acceptance
  and rejection counts per file, issues per rule, and a monthly comparison of
  loaded sales against control totals that separates allocation effects,
  rejected amounts and unexplained differences.
- **SQL business analysis** (`sql/analysis/`): seven business questions and
  a reference query that computes every KPI under 13 filter contexts.
- **Power BI** (`powerbi/`): a PBIP project with the semantic model in TMDL
  and the report in PBIR, so both are reviewed as text in Git. 78 DAX
  measures, one-to-many single-direction relationships, and measures that
  return blank instead of misleading values for unsupported filters.

Details: [data model](docs/data_model.md),
[ETL](docs/etl.md), [data quality](docs/data_quality.md),
[Power BI model](docs/powerbi_model.md).

## Validation results

Measured on the full synthetic load; these are results of the recorded runs,
not guarantees for other data.

| Check | Result |
| --- | --- |
| Python and PostgreSQL tests (`pytest`, with `FMCG_TEST_PG` set) | 88 passed, 0 failed, 0 skipped |
| SQL-to-DAX comparisons (`run_dax_validation.ps1`) | 335 of 335 passed |
| Clean reproduction: fresh clone, new venv without system packages, new PostgreSQL 17 cluster | data byte-identical, ETL loaded, `reference_values.sql` output identical to the committed CSV, 88 tests passed |
| Source rows in one batch | 1,430,144 received, 1,428,286 accepted, 1,372 rejected, 486 duplicates |
| Report | 3 pages, 47 native visuals (charts, tables, cards, slicers, text boxes, page navigators), no custom visuals |
| Semantic model | 17.5 MB of column segments in memory |

The SQL-to-DAX check evaluates the same KPI definitions twice: in SQL against
the warehouse and in DAX against the imported model, written independently.
The 335 comparisons cover the 13 reference contexts, 6 manual contexts (for
example partial months and unsupported filters) and the measures added for
the report pages. See [Power BI semantic model](docs/powerbi_model.md#validation).

## Local setup

Requirements: Windows (for the PowerShell scripts and Power BI Desktop),
Python 3.11 or newer, PostgreSQL 15 or newer with `psql` (developed on 17),
Power BI Desktop (developed with 2.160).

```
python -m venv .venv
.venv/Scripts/python -m pip install numpy pandas "psycopg[binary]>=3.2" pytest
.venv/Scripts/python -m fmcg_analytics.datagen.generate --out data
.venv/Scripts/python -m pytest
```

The generator writes the source extract to `data/source/` and evaluation
fixtures to `data/evaluation/` (153 MB, not in Git). Without
`FMCG_TEST_PG` the database tests are skipped.

### Database and ETL

`scripts\devdb.ps1` runs a project-local PostgreSQL server on
`localhost:54329` with generated passwords (kept in `.pgdev/`, ignored by Git)
and a read-only `fmcg_reader` role for Power BI:

```
scripts\devdb.ps1 init      # once: cluster, database, schema, read-only role
scripts\devdb.ps1 load      # generate data if missing, run the ETL
scripts\devdb.ps1 start     # after a reboot
```

Set `FMCG_PG_BIN` if PostgreSQL is not in `C:\Program Files\PostgreSQL\17\bin`.
On another server, create a database and run the scripts yourself:

```
createdb fmcg_dev
psql -d fmcg_dev -v ON_ERROR_STOP=1 --single-transaction -f sql/init.sql
python -m fmcg_analytics.etl --source data/source
```

`init.sql` only creates objects and fails without changes on a database that
already has the schemas. Each ETL run loads the whole extract as one batch;
the same input is not loaded twice, and replacing a snapshot needs
`--replace`. Connection details come from the `PG*` environment variables or
`.pgpass`; no credentials are stored in the repository.

Database tests run on databases they drop and recreate
(`fmcg_warehouse_test`, `fmcg_etl_test`) when `FMCG_TEST_PG` names a test
server, for example `FMCG_TEST_PG="host=localhost port=5432 user=postgres"`.
Set `FMCG_PSQL` if `psql` is not on `PATH`.

### Power BI

1. Start the database: `scripts\devdb.ps1 start`.
2. Open `powerbi\FMCG.pbip` in Power BI Desktop.
3. Click Home > Refresh. The first time, Desktop asks for the `fmcg_reader`
   credentials; see [Power BI semantic model](docs/powerbi_model.md#refresh).
   No Power BI account sign-in is needed.
4. With the model open, run the DAX validation:
   `powershell -NoProfile -ExecutionPolicy Bypass -File powerbi\validation\run_dax_validation.ps1`.

The model is in import mode and every refresh is a full reload of all tables.

## Repository structure

```
fmcg_analytics/   Python package: datagen (synthetic extract), etl, evaluation
sql/              warehouse DDL, reporting and data quality views, analysis queries, SQL tests
tests/            pytest suite (unit tests and PostgreSQL integration tests)
powerbi/          PBIP project: semantic model (TMDL), report (PBIR), DAX validation script
design/           report design specification, SVG wireframes, Power BI theme
docs/             requirements, KPI dictionary, model, ETL, data quality, analysis, screenshots
scripts/          devdb.ps1: local PostgreSQL server for development
```

Further documentation: [business requirements](docs/business_requirements.md),
[KPI dictionary](docs/kpi_dictionary.md),
[synthetic source data](docs/source_data.md),
[business analysis](docs/business_analysis.md),
[report design specification](design/design_spec.md).

## Known limitations

- **Synthetic data:** one generated dataset and seed. Business findings show
  the generator's rules plus chance, not real market behaviour.
- **Local only:** the report runs in Power BI Desktop against a local server
  and is not published; refresh needs the PostgreSQL server running.
- **Full reloads:** the ETL and the Power BI refresh reload everything; there
  is no incremental load.
- **Filters:** the Year slicer is single select, so the full period and
  partial months cannot be shown in the report; the DAX validation covers
  them. The warehouse table on page 2 scrolls.
- **Design:** the report was designed from static SVG wireframes; no Figma
  file exists.
- **Display language:** number and month formats follow the display language
  of Power BI Desktop. The Microsoft Store edition takes it from the Windows
  display language; its own Application language option did not persist in
  version 2.160. The DAX validation gave the same 335 results under Turkish
  and English settings.
