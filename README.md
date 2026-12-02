# fmcg-commercial-analytics

Portfolio project: commercial and operational reporting for a **fictional**
European FMCG manufacturer, referred to as "the Company". The Company, its
products, customers and all data used in this project are invented. The project
is not affiliated with any real FMCG company or retailer.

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
and data quality checks with Pytest, and a Power BI report designed in Figma.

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
evaluation fixtures to `data/evaluation/` (about 160 MB, not in Git).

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

### Loading the warehouse

```
python -m fmcg_analytics.etl --source data/source
```

Each run loads the whole extract as one batch in a single transaction. The
same input is not loaded twice, and replacing a loaded snapshot needs
`--replace`. See [ETL](docs/etl.md) for configuration, validation rules and
rerun behaviour.

## Status

Phases 01-06 are complete: requirements and design, synthetic source data,
the PostgreSQL schema, the batch ETL, data quality and reconciliation views,
and SQL business analysis with reference values for the Power BI measures.
The Power BI report is not built yet.

Planned order of work:

1. ~~Synthetic source data generation~~ (done)
2. ~~PostgreSQL schema and ETL~~ (done)
3. ~~Reconciliation and data quality reporting~~ (done)
4. Report wireframes (Figma)
5. Power BI semantic model, DAX measures and report

## Stack

Python 3.11+, Pandas, PostgreSQL, SQL, Power BI Desktop (DAX, Power Query),
Figma, Pytest, Git.
