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

## Status

Phase 01 (requirements and design) is complete. There is no code, dataset,
database or report yet.

Planned order of work:

1. Synthetic source data generation (Python, Pandas)
2. PostgreSQL schema and load
3. Data quality and reconciliation checks (Pytest)
4. Report wireframes (Figma)
5. Power BI semantic model, DAX measures and report

## Stack

Python 3.12, Pandas, PostgreSQL, SQL, Power BI Desktop (DAX, Power Query),
Figma, Pytest, Git.
