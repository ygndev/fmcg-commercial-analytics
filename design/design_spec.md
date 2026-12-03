# Report design specification

Design for the three report pages of the Power BI project
(`powerbi/FMCG.pbip`). The pages themselves are built in Phase 09. The company
is fictional and the data synthetic; the report carries no real-company
branding.

**Figma status:** Figma Desktop is not installed, and no Figma integration was
available in the session that produced this design. No Figma file exists.
Instead, the design is this specification plus static SVG wireframes in
`design/wireframes/`, which can be rebuilt in Figma by hand. The wireframes
show measure and field names, not values.

## Design system

| Token | Value | Use |
| --- | --- | --- |
| Canvas | 1440 x 900 | Every page |
| Primary | `#17365D` | Titles, KPI values, primary series |
| Accent | `#3979C7` | Second series, selected state, bars |
| Background | `#F4F6F9` | Page background |
| Surface | `#FFFFFF` | Cards, charts, tables |
| Positive | `#24845B` | Favourable variance (with a + sign) |
| Negative | `#BC4545` | Unfavourable variance (with a - sign) |
| Text secondary | `#4F5B6B` | Labels, axis text, notes |
| Divider | `#DDE3EA` | Card borders, table grid |
| Neutral | `#8A96A8` | Neutral chart marks only (3.0:1, too low for text) |
| Font | Segoe UI / Segoe UI Semibold | All text |

Type scale: page title 20 semibold; section heading 14 semibold; KPI value 24
semibold; KPI label and body text 12; axis, table and footnote text 10
minimum.

Grid: 24 px outer margin, 16 px gutters, cards with 1 px `#DDE3EA` border
and 4 px radius, no shadows or gradients.

### Components

Drawn in `design/wireframes/components.svg`:

| Component | Content | Rules |
| --- | --- | --- |
| Page header | Page title, scope line ("Fictional company, synthetic data"), data date from `Sales Coverage[Last Sales Date]` | 64 px high, Primary title |
| Slicer container | Field label + dropdown | 160-220 px wide, single row; only filters that the page's facts accept |
| KPI card | Label, value, context line (comparison or coverage) | Value never shown as 0 when the measure is blank; card shows "Not available" and the reason |
| Section heading | Title + one-line question it answers | Above each chart/table |
| Chart container | Section heading + native chart | Titles say what is plotted and in which unit |
| Table container | Section heading + native table/matrix | Right-aligned numbers, conditional colour only with a sign or icon |
| Coverage note | Grey text line under a visual | Used wherever a measure can be partial (targets, stock) |

### Number formats

| Type | Format | Example |
| --- | --- | --- |
| Revenue, profit, stock value | EUR, millions with 1 decimal in cards; thousands in tables | € 100.4 M |
| Rates and margins | Percent, 1 decimal (DQ rates 2 decimals) | 37.2 % |
| Units | Thousands separator, no decimals | 1,427,158 |
| Days of cover | 1 decimal | 16.9 |
| Growth / variance | Signed percent or amount | +4.5 % / -€ 0.5 M |

## Page 1: Commercial performance

Wireframe: `design/wireframes/page1_commercial.svg`.

The page answers how revenue, margin and target achievement are developing,
and how much of revenue a target comparison actually covers.

**Slicers:**

- Year: single select, because growth is defined for one year or one month.
- Market, Category, Channel: multi select.

No Product, Customer or Warehouse slicers: target measures would go blank.

| Visual | Type | Measures | Fields | Coverage warning |
| --- | --- | --- | --- | --- |
| Net Revenue | KPI card | Net Revenue | | |
| Gross Margin | KPI card | Gross Margin %, context: Gross Profit | | |
| Growth vs prior year | KPI card | Net Revenue Growth vs PY %, context: Net Revenue PY | | Blank shows "Not available: select one complete year or month" |
| Target achievement | KPI card | Target Achievement %, context: Comparable Actual vs Comparable Target | | Blank shows "Not available: no budget, incomplete month or unsupported filter" |
| Target coverage | KPI card | Target Coverage Share %, context: Comparable Actual of Net Revenue | | Below 100 %: "x % of revenue has no valid target" |
| Monthly revenue vs target | Line chart | Net Revenue, Comparable Actual, Comparable Target | Date[Month Start] | Months without a target show a gap, not a 0 |
| Market performance | Clustered bar | Net Revenue; tooltip: Net Revenue Growth vs PY %, Gross Margin % | Market[Market] | "(unknown)" market shown as its own bar |
| Category profitability | Clustered bar | Gross Margin %; tooltip: Net Revenue, Gross Profit | Category[Category] | |
| Channel performance | Table | Net Revenue, Gross Margin %, On-Invoice Discount Rate %, Return Rate % | Channel[Channel] | |

The total and the comparable scope sit side by side:

- Net Revenue counts all sales.
- Comparable Actual counts only sales in cells with a valid target, so it is
  always at most Net Revenue.
- The coverage card states the difference.

Target status by cell (`Target Coverage[Coverage Status]`) is available as a
tooltip on the monthly chart.

## Page 2: Inventory and operations

Wireframe: `design/wireframes/page2_inventory.svg`.

The page shows how much stock there is, how long it lasts, where it runs out,
and how complete the snapshots are.

**Slicers:** Date (month or range), Market, Category, Warehouse.

**No Channel or Customer slicer.** Stock has neither, so the stock measures
would be blank under such a filter.

| Visual | Type | Measures | Fields | Coverage warning |
| --- | --- | --- | --- | --- |
| Closing stock | KPI card | Closing Stock Units, context: Closing Date | | |
| Stock value | KPI card | Closing Stock Value | | |
| Days of cover | KPI card | Days of Cover | | |
| Stockout rate | KPI card | Out-of-Stock Rate % | | "Share of observed SKU-warehouse days" |
| Closing-date coverage | KPI card | Closing Stock Coverage % | | Below 100 %: "x series have no snapshot on the closing date; stock is understated, not zero" |
| Monthly stock value | Line chart | Closing Stock Value, Days of Cover (secondary axis) | Date[Month Start] | Each point is the month's closing date, not a sum of days |
| Stockout rate by category | Clustered bar | Out-of-Stock Rate % | Category[Category] | |
| Warehouse overview | Table | Closing Stock Units, Closing Stock Value, Days of Cover, Out-of-Stock Rate %, Closing Stock Coverage % | Warehouse[Warehouse] | |
| Stockout exceptions | Table, top 15 by Out-of-Stock Rate % | Out-of-Stock Rate %, Closing Stock Units, Days of Cover | Product[SKU], Product[Product], Warehouse[Warehouse] | Rates over fewer than 180 observed days are noisy (Q5 threshold); Phase 09 needs a snapshot-day count measure to apply it |

Missing snapshots are never shown as zero stock. The coverage card and the
note under the monthly chart say when a closing value is incomplete.

## Page 3: Data quality and reconciliation

Wireframe: `design/wireframes/page3_data_quality.svg`.

The page shows how much of the source was loaded, what was rejected and why,
and what the reconciliation against independent control totals shows.

**Filters:**

- The data quality tables are not related to the dimensions. Page 1 and 2
  slicers therefore do not apply and are not synced to this page.
- Each table can be filtered only by its own columns: Source File on the
  issue chart, Document Type and Bucket Status on the reconciliation table,
  Check Status on the exception chart.
- These filters are visual-level and each sits next to its visual, so it is
  clear what they affect.

| Visual | Type | Measures | Fields | Note |
| --- | --- | --- | --- | --- |
| Acceptance rate | KPI card | Acceptance Rate %, context: Rows Accepted of Rows Received | | "Accepted rows may carry warnings" |
| Clean rate | KPI card | Clean Rate % | | Shown next to acceptance, never merged |
| Rejected rows | KPI card | Rows Rejected, context: Rejection Rate % | | "Rejected rows are not loaded or repaired" |
| Duplicate rows | KPI card | Rows Duplicate, context: Duplicate Rate % | | |
| Unexplained net, by month | KPI card | Unexplained Net (signed), context: Unexplained Net (absolute) | | Both values always shown together |
| Residual after evidence | KPI card | Residual Unexplained Net, context: Overall Unexplained Net | | "0 means the totals are explained by row evidence; individual months still differ (see table)" |
| Rows by source file | Table | Rows Received, Rows Accepted, Rows Accepted With Warnings, Rows Rejected, Rows Duplicate, Acceptance Rate %, Clean Rate % | Data Quality Summary[Source File] | |
| Issues by rule | Clustered bar | **Gap G1** | Validation Issues[Rule], [Severity] | Issue counts, not row counts |
| Monthly reconciliation | Table | Unexplained Net (signed), Unexplained Net (absolute), **Gap G3** for control/loaded/rejected | Sales Reconciliation[Period Month], [Document Type], [Bucket Status] | Unallocatable and outside-period rows listed, not hidden |
| Reconciliation evidence | Card group / table | Overall Unexplained Net, Residual Unexplained Net, **Gap G4** for allocation effect, implied net, arithmetic gap | Sales Reconciliation Totals[Document Type] | |
| Inventory-sales exceptions | Clustered bar | **Gap G2** | Inventory Sales Exceptions[Check Status] | Only non-matched cells are imported |

## Measure gaps for Phase 09

The model sets `discourageImplicitMeasures`, so a visual can only aggregate a
column through an explicit measure. Page 3 needs these additions, all simple
sums or counts over existing columns:

| Gap | Table | Needed measures | Also needed |
| --- | --- | --- | --- |
| G1 | Validation Issues | Validation Issue Count = SUM(Issues); Affected Rows (per rule only; must not be summed across rules) | |
| G2 | Inventory Sales Exceptions | Exception Cells = COUNTROWS; Shipment Difference Units = SUM(Shipment Difference) | Relationships to Date, Product and Warehouse, or visible names, so the cells can be listed |
| G3 | Sales Reconciliation | Control Net, Loaded Net, Rejected Net, Rejected Lines Without Amount as SUM measures | |
| G4 | Sales Reconciliation Totals | Allocation Effect Net, Implied Net of Unreadable Lines, Arithmetic Gap of Mismatching Lines, Unallocatable Lines, Outside Period Lines | |
| G5 | Target Coverage | Target Variance = Comparable Actual - Comparable Target (for the achievement card context) | |
| G6 | Inventory | Observed Snapshot Days = COUNTROWS(Inventory), to apply the 180-day threshold in the stockout exceptions table | |

The new measures would need SQL reference values only where they are not
plain sums of a reporting view column (G5).

**Status after Phase 09:** G1, G3, G4, G5 and G6 were added as listed. G2 got
its measures but no relationships: the exception cells stay disconnected and
the page says so. Affected Rows returns blank unless exactly one rule is in
context, so it cannot be summed across rules.

## Deviations in the built report

- **Date slicer:** a single-select Year slicer (default 2025) instead of a
  month or range slicer. Growth and achievement need one complete period, and
  a year slicer keeps every selection valid. Months can still be selected by
  clicking a point in the monthly chart.
- **Page 2 monthly chart:** Days of Cover is in the tooltip, not on a
  secondary axis. Desktop did not apply the secondary axis start at 0, so the
  axis was truncated.
- **Page 2 stockout table:** top series by Out-of-Stock Rate % with at least
  180 observed days, shown as Product, Warehouse, rate and observed days.
- **Page 3 exceptions:** a small table by Check Status instead of a bar chart,
  to fit the third column of the bottom row.
- **Page 3 filters:** no visual-level slicers on the data quality tables;
  cross-filtering between their own visuals is enough for one batch.

## Interaction plan

- **Slicers** are synced between pages 1 and 2 only for fields both pages
  support (Date/Year, Market, Category). Channel stays on page 1 and
  Warehouse on page 2.
- **Cross-filtering** between visuals on the same page is on (default),
  except that KPI cards are not filter sources.
- **Drill-through** is not planned for this release.
- **Tooltips** use the default tooltip with the extra measures listed per
  visual, not custom tooltip pages.

## Accessibility

- **Contrast** (WCAG ratios, computed):
  - Body text uses Primary (`#17365D`, 12.2:1 on white) or Text secondary
    (`#4F5B6B`, 6.9:1). "Not available" text uses Text secondary.
  - Accent (`#3979C7`, 4.4:1) and Neutral (`#8A96A8`, 3.0:1) are used for
    chart marks and large text only, never for small text.
  - Positive (4.6:1) and Negative (5.2:1) pass for small text on white only,
    so variance text sits on white cards, not on the page background
    (4.3:1 and 4.8:1).
- **Not colour alone:**
  - favourable and unfavourable values carry a sign;
  - warnings are written out as text ("Not available: ...", coverage
    below 100 %);
  - Positive and Negative are never the only cue.
- **Sizes:** no text below 10 pt; KPI labels 12 pt.
- **Titles and alt text:** every visual has a title that states the measure
  and unit; alt text repeats the title and the coverage note.
- **Tab order:** follows the reading order (header, slicers, KPI cards,
  charts left to right, tables).

## Design limitations

- No Figma file; the wireframes are static SVGs and show no real values.
- Unknown-key revenue appears as "Unknown" members in market and category
  visuals. That is correct, but needs the coverage note to be understood.
- The theme is applied to the report. Desktop stored a copy under
  `powerbi/FMCG.Report/StaticResources/RegisteredResources/` and appended its
  default extended palette after the theme's eight data colours; the eight
  colours are unchanged.
