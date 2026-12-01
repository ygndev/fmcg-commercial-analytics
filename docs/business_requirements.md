# Business requirements

All organisations, people and data described here are fictional.

## Business objectives

1. Give commercial management one trusted view of net revenue, gross profit,
   sales volume and progress against target, by market, channel and category.
2. Show whether products are available in the warehouses and how much stock
   is held.
3. Make data quality visible: every reported total can be traced back to the
   source extract, and known data problems are listed rather than hidden.

## Stakeholders

| Role | Main questions |
| --- | --- |
| Commercial Director | Are we on target this month and year to date? Where is the gap? |
| Market Sales Managers (one per market) | How is my market performing by channel and customer? |
| Category Managers | Which categories and brands drive growth and margin? |
| Finance Controller | Do report figures match the ledger? Owns margin and target definitions. |
| Supply Chain Manager | Where are we out of stock or holding too much stock? |
| BI / data team | Did the load complete, and do outputs reconcile with the source? |

## Reporting requirements

Report pages (Power BI):

| Page | Content |
| --- | --- |
| Commercial overview | Net revenue, gross profit, gross margin %, volume, growth vs prior year, target achievement |
| Market and channel | The same KPIs broken down by market, channel and customer |
| Category and product | KPIs by category, brand and SKU; on-invoice discount rate |
| Target tracking | Actual vs target by complete month, market, channel and category |
| Inventory | Closing stock, days of cover, out-of-stock rate |
| Data quality and reconciliation | Source vs warehouse vs report totals; failed checks; unknown-member rows |

General requirements:

- Filters: date (day, month, quarter, year), market, channel, category, brand.
- Time views: month to date, year to date, same period prior year.
- Currency: EUR. Volume: consumer units.
- Every KPI on a page follows the definition in the
  [KPI dictionary](kpi_dictionary.md).
- The report shows the date of the latest loaded data.
- The report states on every page that the company and data are fictional.

## Assumptions

- Six eurozone markets (Germany, France, Netherlands, Belgium, Italy, Spain);
  all amounts are in EUR, so no currency conversion is needed.
- Four channels: Hypermarkets and Supermarkets, Discounters, Convenience,
  E-commerce. Each customer (retailer account) belongs to one market and one
  channel at a time.
- Sales data is sell-in from the ERP: invoices and credit notes issued by the
  Company to retailers. Sell-out data is not available.
- Orders are delivered and invoiced on the order date from the customer's
  warehouse. Quantities that cannot be supplied from stock are lost, not
  back-ordered. The extract contains invoiced quantities only, so order fill
  rate cannot be reported.
- Off-invoice trade spend (retailer bonuses, marketing fees) is not in the
  source; only on-invoice discounts are reported.
- Returns are credit note lines with negative units and amounts that reference
  the original invoice line. Saleable returns go back into stock.
- COGS is calculated at the standard cost valid on the invoice date; standard
  costs change on effective dates.
- Each warehouse supplies exactly one market; each customer is supplied by
  one warehouse.
- Inventory is captured once per day, at end of day, per SKU and warehouse.
- Targets are an approved annual budget at month x market x channel x category,
  built from prior-year actuals. There are no reforecasts during the year.
  Budgets exist from the second year of data onwards.
- Actuals are compared with targets only for complete months. Targets are not
  pro-rated for partial months.
- The fiscal year equals the calendar year.
- Source data arrives as file extracts with control totals (line count,
  quantity, net revenue per month and document type) produced independently
  by the source system.

## Acceptance criteria

1. For each month and document type, sales lines and net revenue reconcile
   exactly (to the cent) between stages: loaded = extract - duplicates -
   rejected, and control total = loaded + rejected + a listed unexplained
   difference. Power BI measures equal the PostgreSQL fact table.
2. Every fact row resolves to a dimension row. Sales lines with codes not
   found in master data are loaded against an "Unknown" member and listed on
   the data quality page; rows with missing or invalid mandatory values are
   rejected and listed, never assigned to "Unknown".
3. Stock measures at month, quarter or year level return the last available
   daily snapshot in the period, not a sum of daily values.
4. Target measures return blank when the date filter is below month level or
   includes a month that is not complete in the loaded data.
5. Each DAX measure matches its KPI dictionary definition, checked against at
   least one hand-calculated case.
6. Automated data quality checks run with Pytest and fail on duplicates,
   missing keys, negative stock and broken control totals.
7. A user can answer "are we on target year to date, and where is the gap?"
   from the commercial overview and target tracking pages without exporting
   data.
