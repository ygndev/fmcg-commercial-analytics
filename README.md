# fmcg-commercial-analytics

Portfolio project: commercial and operational reporting for a **fictional**
European FMCG manufacturer, referred to as "the Company". The Company, its
products, customers and all data used in this project are invented. The project
is not affiliated with Procter & Gamble or any other real FMCG company or
retailer.

## Business problem

The Company sells packaged consumer goods to retailers in six eurozone markets
through four retail channels. Commercial, finance and supply chain teams each
build their own spreadsheets from ERP extracts, so revenue, margin and stock
figures differ between reports and nobody can say which number is correct.

The project builds one reporting model that:

- monitors revenue, gross profit, sales volume and target achievement;
- shows inventory availability and order service levels;
- detects data quality issues and reconciles source data with report outputs.

## Scope

In scope: sell-in sales (Company to retailer), daily inventory snapshots per
warehouse, monthly sales targets, a PostgreSQL star schema, Pandas-based loading
and data quality checks with Pytest, and a Power BI report designed from SVG
wireframes.

Out of scope: sell-out / point-of-sale data, forecasting, promotions planning,
non-euro markets, real-time refresh.

## Documentation

- [Business requirements](docs/business_requirements.md)
- [KPI dictionary](docs/kpi_dictionary.md)
- [Data model](docs/data_model.md)
- [Synthetic source data](docs/source_data.md)
- [ETL](docs/etl.md)
- [Data quality and reconciliation](docs/data_quality.md)
- [Business analysis and reference values](docs/business_analysis.md)
- [Power BI semantic model](docs/powerbi_model.md)
- [Report design specification](design/design_spec.md)

## Usage

Requires Python 3.11 or newer with NumPy, Pandas and psycopg 3; tests use
Pytest. A project-local environment keeps them apart from other projects:

```
python -m venv .venv
.venv/Scripts/python -m pip install numpy pandas "psycopg[binary]>=3.2" pytest
.venv/Scripts/python -m fmcg_analytics.datagen.generate --out data
.venv/Scripts/python -m pytest
```

The first command writes the synthetic source extract to `data/source/` and
evaluation fixtures to `data/evaluation/` (153 MB, not in Git).

### PostgreSQL warehouse

Requires PostgreSQL 15 or newer (developed on 17) and `psql`. Create an empty
database and run the scripts in one transaction:

```
createdb fmcg_dev
psql -d fmcg_dev -v ON_ERROR_STOP=1 --single-transaction -f sql/init.sql
```

`init.sql` only creates objects. On a database that already has the schemas
it fails on the first statement and rolls back; nothing is dropped. To start
over, drop the database yourself (`dropdb fmcg_dev`). Connection details come
from the usual `PG*` environment variables or a `.pgpass` file; no
credentials are stored in the repository.

The SQL tests run inside a transaction that is rolled back, and only in a
database whose name ends in `_test`:

```
psql -d fmcg_warehouse_test -v ON_ERROR_STOP=1 -f sql/tests/warehouse_tests.sql
```

Pytest runs them as well, together with the ETL integration tests, on
databases it drops and recreates (`fmcg_warehouse_test`, `fmcg_etl_test`),
when `FMCG_TEST_PG` names a test server, for example
`FMCG_TEST_PG="host=localhost port=5432 user=postgres"`. Set `FMCG_PSQL` if
`psql` is not on `PATH`. Without `FMCG_TEST_PG` these tests are skipped.

On Windows, `scripts\devdb.ps1` runs a project-local development server on
`localhost:54329` with generated passwords and a read-only `fmcg_reader`
role for Power BI (`init`, `start`, `stop`, `load`); see
[Power BI semantic model](docs/powerbi_model.md).

### Loading the warehouse

```
python -m fmcg_analytics.etl --source data/source
```

Each run loads the whole extract as one batch in a single transaction. The
same input is not loaded twice, and replacing a loaded snapshot needs
`--replace`. See [ETL](docs/etl.md) for configuration, validation rules and
rerun behaviour.

## Power BI report

`powerbi/FMCG.pbip` contains the semantic model (TMDL) and a three-page
report (PBIR) built from the [design specification](design/design_spec.md)
with native visuals and the project theme. All figures in the screenshots
come from the synthetic data; the company is fictional. The screenshots were
taken in Power BI Desktop with English (United States) display settings.

### Opening and refreshing

1. Start the local database: `scripts\devdb.ps1 start` (after `init` and
   `load` once, see above).
2. Open `powerbi\FMCG.pbip` in Power BI Desktop (developed with 2.160).
3. Click Home > Refresh. The first time, Desktop asks for the `fmcg_reader`
   credentials; see [Power BI semantic model](docs/powerbi_model.md#refresh).
   No Power BI account sign-in is needed.

The model is in import mode and every refresh is a full reload of all
tables. The report runs locally in Desktop and is not published to the
Power BI service.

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

### Validation

`powerbi\validation\run_dax_validation.ps1` compares the model open in
Desktop with SQL reference values computed on the same load. Last run:
335 of 335 comparisons passed (the 260 SQL reference and 17 manual
comparisons from Phase 07, and 58 for the measures added with the report).
The report pages (1440 x 900 canvas) were checked in Desktop for 2025, 2023,
one market, category and channel together (2025, DE, salty snacks,
hypermarkets), a warehouse, the rejected target cell and the incomplete
closing coverage of 2025, against the same SQL values. Full scope
and partial months cannot be selected with the Year slicer; they are covered
by the DAX validation only.

### Limitations

- Refresh needs the local PostgreSQL server.
- Number and month formats follow the display language of Power BI Desktop.
  The Microsoft Store edition takes it from the Windows display language.
  Its own Application language option did not persist in version 2.160.
  Results do not depend on it: the DAX validation gave the same 335 results
  under Turkish and English settings.
- The warehouse table on page 2 scrolls; not every warehouse is visible at
  once.

## Status

Phases 01-09 are complete: requirements and design, synthetic source data,
the PostgreSQL schema, the batch ETL, data quality and reconciliation views,
SQL business analysis, the Power BI semantic model, the report design
(specification, SVG wireframes and theme in `design/`, no Figma file) and
the three report pages.

## Stack

Python 3.11+, Pandas, PostgreSQL, SQL, Power BI Desktop (DAX, Power Query),
Pytest, Git.
