<#
Evaluate the Power BI measures under the SQL reference contexts and compare
them with docs/dax_reference_values.csv, plus a few manual contexts the SQL
reference does not cover (partial months, unsupported filters, previous month),
and the measures added for the report pages.

    powershell -NoProfile -ExecutionPolicy Bypass -File powerbi\validation\run_dax_validation.ps1

Needs Windows PowerShell 5.1 with the ADOMD.NET client in the GAC, and Power
BI Desktop running with only powerbi\FMCG.pbip open, refreshed from the same
fmcg_dev load that produced the reference CSV. Writes reference_queries.dax
and dax_validation_results.csv next to this script.
#>
param([int]$Port)  # local Analysis Services port; found automatically when one model is open

$ErrorActionPreference = "Stop"
$Here = $PSScriptRoot
$Root = Split-Path (Split-Path $Here -Parent) -Parent
$Invariant = [Globalization.CultureInfo]::InvariantCulture
# The reference CSV rounds to 6 decimals; a correct value differs by at most half a unit.
$Tolerance = [decimal]0.0000005

Add-Type -AssemblyName "Microsoft.AnalysisServices.AdomdClient, Version=15.0.0.0, Culture=neutral, PublicKeyToken=89845dcd8080cc91"

# Power BI Desktop runs its model in a local msmdsrv.exe on a random port.
if ($Port) {
    $port = $Port
} else {
    $engines = @(Get-Process msmdsrv -ErrorAction SilentlyContinue)
    if ($engines.Count -ne 1) {
        throw "Found $($engines.Count) running Power BI Desktop models; open only powerbi\FMCG.pbip or pass -Port."
    }
    $port = Get-NetTCPConnection -State Listen -OwningProcess $engines[0].Id |
        Where-Object LocalAddress -eq "127.0.0.1" | Select-Object -First 1 -ExpandProperty LocalPort
}
$connection = New-Object Microsoft.AnalysisServices.AdomdClient.AdomdConnection "Data Source=localhost:$port"
$connection.Open()

# SQL reference measure -> model measure
$Measures = [ordered]@{
    gross_sales = "Gross Sales"
    on_invoice_discount_rate = "On-Invoice Discount Rate %"
    net_revenue = "Net Revenue"
    gross_profit = "Gross Profit"
    gross_margin = "Gross Margin %"
    sales_volume = "Sales Volume"
    net_revenue_prior_year = "Net Revenue PY"
    growth_vs_prior_year = "Net Revenue Growth vs PY %"
    comparable_actual = "Comparable Actual"
    comparable_target = "Comparable Target"
    target_achievement = "Target Achievement %"
    volume_target_achievement = "Volume Target Achievement %"
    target_coverage_share = "Target Coverage Share %"
    closing_date = "Closing Date Key"
    closing_stock_units = "Closing Stock Units"
    closing_stock_value = "Closing Stock Value"
    closing_coverage = "Closing Stock Coverage %"
    days_of_cover = "Days of Cover"
    out_of_stock_rate = "Out-of-Stock Rate %"
    return_rate = "Return Rate %"
}
$Integers = @("closing_date", "closing_stock_units", "sales_volume")

# The same filter contexts as sql/analysis/reference_values.sql, as DAX filters.
$Contexts = [ordered]@{
    1 = @()
    2 = @("'Date'[Year] = 2024")
    3 = @("'Date'[Year] = 2025")
    4 = @("'Date'[Month Start] = DATE ( 2025, 3, 1 )")
    5 = @("Market[Market Code] = ""DE""")
    6 = @("'Date'[Year] = 2025", "Category[Category Code] = ""BEV""")
    7 = @("'Date'[Year] = 2025", "Channel[Channel Code] = ""DISC""")
    8 = @("'Date'[Year] = 2025", "Market[Market Code] = ""DE""", "Category[Category Code] = ""SNK""", "Channel[Channel Code] = ""HSM""")
    9 = @("'Date'[Year] = 2023")
    10 = @("'Date'[Year] = 2024", "Market[Market Code] = ""(unknown)""")
    11 = @("'Date'[Month Start] = DATE ( 2026, 1, 1 )")
    12 = @("'Date'[Month Start] = DATE ( 2024, 3, 1 )", "Market[Market Code] = ""DE""", "Category[Category Code] = ""PER""", "Channel[Channel Code] = ""HSM""")
    13 = @("'Date'[Month Start] = DATE ( 2024, 2, 1 )", "Market[Market Code] = ""DE""", "Category[Category Code] = ""BEV""")
}

# Contexts outside the SQL reference set. Expected values were computed with
# SQL on the same load (docs/powerbi_model.md); empty means blank.
$Manual = @(
    @{ Id = "M1"; Description = "previous month of 2025-03"; Filters = @("'Date'[Month Start] = DATE ( 2025, 3, 1 )"); Checks = [ordered]@{ "Net Revenue Previous Month" = "7752144.88"; "Net Revenue Growth vs Previous Month %" = "0.061494" } }
    @{ Id = "M2"; Description = "partial month 2025-03-01..15"; Filters = @("DATESBETWEEN ( 'Date'[Date], DATE ( 2025, 3, 1 ), DATE ( 2025, 3, 15 ) )"); Checks = [ordered]@{ "Net Revenue" = "3918870.50"; "Target Achievement %" = ""; "Comparable Actual" = ""; "Target Coverage Share %" = "" } }
    @{ Id = "M3"; Description = "customer C10001, 2025"; Filters = @("'Date'[Year] = 2025", "Customer[Customer Code] = ""C10001"""); Checks = [ordered]@{ "Net Revenue" = "3970378.72"; "Closing Stock Units" = ""; "Out-of-Stock Rate %" = ""; "Target Achievement %" = "" } }
    @{ Id = "M4"; Description = "SKU-100001, 2025"; Filters = @("'Date'[Year] = 2025", "Product[SKU] = ""SKU-100001"""); Checks = [ordered]@{ "Net Revenue" = "126115.90"; "Target Achievement %" = ""; "Comparable Actual" = "" } }
    @{ Id = "M5"; Description = "whole months 2025-01 and 2025-03"; Filters = @("'Date'[Month Start] IN { DATE ( 2025, 1, 1 ), DATE ( 2025, 3, 1 ) }"); Checks = [ordered]@{ "Target Achievement %" = "0.968907"; "Comparable Actual" = "16974353.11" } }
    @{ Id = "M6"; Description = "warehouse WH-DE01, 2025"; Filters = @("'Date'[Year] = 2025", "Warehouse[Warehouse Code] = ""WH-DE01"""); Checks = [ordered]@{ "Closing Stock Units" = "162646"; "Target Achievement %" = "" } }
)

# Measures added for the report pages (Phase 09). Expected values were computed
# with SQL on the reporting views of the same load; empty means blank.
$Added = @(
    @{ Id = "A1"; Description = "validation issues, all"; Filters = @(); Checks = [ordered]@{ "Validation Issue Count" = "3413"; "Affected Rows" = "" } }
    @{ Id = "A2"; Description = "issues: sales_lines.csv, net_mismatch"; Filters = @("'Validation Issues'[Source File] = ""sales_lines.csv""", "'Validation Issues'[Rule] = ""net_mismatch"""); Checks = [ordered]@{ "Validation Issue Count" = "243"; "Affected Rows" = "243"; "Affected Rejected Rows" = "243" } }
    @{ Id = "A3"; Description = "issues: missing_value, five columns"; Filters = @("'Validation Issues'[Rule] = ""missing_value"""); Checks = [ordered]@{ "Validation Issue Count" = "243"; "Affected Rows" = "" } }
    @{ Id = "A4"; Description = "sales reconciliation, all buckets"; Filters = @(); Checks = [ordered]@{ "Control Net" = "283214146.24"; "Loaded Net" = "282292600.38"; "Rejected Net" = "858938.23"; "Rejected Lines Without Amount" = "45"; "Controlled Buckets" = "72"; "Buckets With Unexplained Net" = "39"; "Unexplained Net (signed)" = "292695.79"; "Unexplained Net (absolute)" = "297255.69" } }
    @{ Id = "A5"; Description = "sales reconciliation, credit notes"; Filters = @("'Sales Reconciliation'[Document Type] = ""CRN"""); Checks = [ordered]@{ "Control Net" = "-953035.35"; "Loaded Net" = "-945863.75"; "Rejected Net" = "-7171.60"; "Rejected Lines Without Amount" = "0"; "Controlled Buckets" = "36"; "Buckets With Unexplained Net" = "3"; "Unexplained Net (signed)" = "-2279.95"; "Unexplained Net (absolute)" = "2279.95" } }
    @{ Id = "A6"; Description = "sales reconciliation, 2025-03"; Filters = @("'Sales Reconciliation'[Period Month] = DATE ( 2025, 3, 1 )"); Checks = [ordered]@{ "Control Net" = "8267474.57"; "Loaded Net" = "8228857.16"; "Rejected Net" = "17366.49"; "Buckets With Unexplained Net" = "1"; "Unexplained Net (signed)" = "21250.92"; "Unexplained Net (absolute)" = "21250.92" } }
    @{ Id = "A7"; Description = "reconciliation totals, both document types"; Filters = @(); Checks = [ordered]@{ "Allocation Effect Net" = "230088.16"; "Implied Net of Unreadable Lines" = "62687.79"; "Arithmetic Gap of Mismatching Lines" = "-80.16"; "Unallocatable Lines" = "121"; "Outside Period Lines" = "59"; "Overall Unexplained Net" = "62607.63"; "Residual Unexplained Net" = "0.00" } }
    @{ Id = "A8"; Description = "inventory-sales exceptions, all"; Filters = @(); Checks = [ordered]@{ "Exception Cells" = "1286"; "Shipment Difference Units" = "352316"; "Return Difference Units" = "998" } }
    @{ Id = "A9"; Description = "inventory-sales exceptions, quantity_mismatch"; Filters = @("'Inventory Sales Exceptions'[Check Status] = ""quantity_mismatch"""); Checks = [ordered]@{ "Exception Cells" = "230"; "Shipment Difference Units" = "90458" } }
    @{ Id = "A10"; Description = "data quality summary, batch 1"; Filters = @(); Checks = [ordered]@{ "Rows Received" = "1430144"; "Rows Accepted" = "1428286"; "Rows Rejected" = "1372"; "Rows Duplicate" = "486"; "Acceptance Rate %" = "0.998701"; "Clean Rate %" = "0.998202" } }
    @{ Id = "A11"; Description = "target variance, all data"; Filters = @(); Checks = [ordered]@{ "Target Variance" = "1424301.32" } }
    @{ Id = "A12"; Description = "target variance, 2025"; Filters = @("'Date'[Year] = 2025"); Checks = [ordered]@{ "Target Variance" = "-2159706" } }
    @{ Id = "A13"; Description = "target variance, 2025 BEV"; Filters = @("'Date'[Year] = 2025", "Category[Category Code] = ""BEV"""); Checks = [ordered]@{ "Target Variance" = "-54756.59" } }
    @{ Id = "A14"; Description = "target variance, 2023 (no budget)"; Filters = @("'Date'[Year] = 2023"); Checks = [ordered]@{ "Target Variance" = "" } }
    @{ Id = "A15"; Description = "target variance, rejected cell 2024-03 DE HSM PER"; Filters = @("'Date'[Month Start] = DATE ( 2024, 3, 1 )", "Market[Market Code] = ""DE""", "Category[Category Code] = ""PER""", "Channel[Channel Code] = ""HSM"""); Checks = [ordered]@{ "Target Variance" = "" } }
    @{ Id = "A16"; Description = "target variance, partial month 2025-03-01..15"; Filters = @("DATESBETWEEN ( 'Date'[Date], DATE ( 2025, 3, 1 ), DATE ( 2025, 3, 15 ) )"); Checks = [ordered]@{ "Target Variance" = "" } }
    @{ Id = "A17"; Description = "target variance, 2024-02 DE BEV"; Filters = @("'Date'[Month Start] = DATE ( 2024, 2, 1 )", "Market[Market Code] = ""DE""", "Category[Category Code] = ""BEV"""); Checks = [ordered]@{ "Target Variance" = "23388.70" } }
    @{ Id = "A18"; Description = "observed snapshot days, all"; Filters = @(); Checks = [ordered]@{ "Observed Snapshot Days" = "1182653" } }
    @{ Id = "A19"; Description = "observed snapshot days, WH-DE01 2025"; Filters = @("'Date'[Year] = 2025", "Warehouse[Warehouse Code] = ""WH-DE01"""); Checks = [ordered]@{ "Observed Snapshot Days" = "33195" } }
    @{ Id = "A20"; Description = "observed snapshot days, 2025-03"; Filters = @("'Date'[Month Start] = DATE ( 2025, 3, 1 )"); Checks = [ordered]@{ "Observed Snapshot Days" = "34614" } }
    @{ Id = "A21"; Description = "observed snapshot days, channel DISC"; Filters = @("Channel[Channel Code] = ""DISC"""); Checks = [ordered]@{ "Observed Snapshot Days" = "" } }
)
$AddedIntegers = @("Validation Issue Count", "Affected Rows", "Affected Rejected Rows", "Rejected Lines Without Amount", "Controlled Buckets",
    "Buckets With Unexplained Net", "Unallocatable Lines", "Outside Period Lines", "Exception Cells", "Shipment Difference Units",
    "Return Difference Units", "Rows Received", "Rows Accepted", "Rows Rejected", "Rows Duplicate", "Observed Snapshot Days")

function New-Query([string[]]$Filters, [string[]]$MeasureNames) {
    $filterText = if ($Filters.Count) { ", " + ($Filters -join ", ") } else { "" }
    $columns = for ($i = 0; $i -lt $MeasureNames.Count; $i++) {
        "    ""m$i"", CALCULATE ( [$($MeasureNames[$i])]$filterText )"
    }
    "EVALUATE`nROW (`n" + ($columns -join ",`n") + "`n)"
}

function Invoke-Dax([string]$Query, [int]$Count) {
    $command = $connection.CreateCommand()
    $command.CommandText = $Query
    $reader = $command.ExecuteReader()
    try {
        [void]$reader.Read()
        for ($i = 0; $i -lt $Count; $i++) { $reader.GetValue($i) }
    } finally {
        $reader.Close()
    }
}

function Compare-Value($Expected, $Observed, [bool]$Integer) {
    $observedBlank = ($Observed -is [DBNull]) -or ($null -eq $Observed)
    if ($Expected -eq "") {
        if ($observedBlank) { return @("", "", "pass") }
        return @([Convert]::ToString($Observed, $Invariant), "", "fail")
    }
    if ($observedBlank) { return @("", "", "fail") }
    $expectedValue = [decimal]::Parse($Expected, $Invariant)
    $observedValue = [decimal]$Observed
    $difference = $observedValue - $expectedValue
    $ok = if ($Integer) { $observedValue -eq $expectedValue } else { [Math]::Abs($difference) -le $Tolerance }
    return @($observedValue.ToString($Invariant), $difference.ToString($Invariant), $(if ($ok) { "pass" } else { "fail" }))
}

$reference = Import-Csv (Join-Path $Root "docs\dax_reference_values.csv")
$results = New-Object System.Collections.Generic.List[object]
$queries = New-Object System.Collections.Generic.List[string]
$started = Get-Date

# Enumerate pairs: indexing an ordered dictionary with an integer selects by
# position, not by key.
foreach ($context in $Contexts.GetEnumerator()) {
    $id = $context.Key
    $names = @($Measures.Values)
    $query = New-Query $context.Value $names
    $queries.Add("// context $id`n$query`n")
    $values = @(Invoke-Dax $query $names.Count)
    $rows = $reference | Where-Object { $_.context_id -eq "$id" }
    $i = 0
    foreach ($key in $Measures.Keys) {
        $expected = ($rows | Where-Object { $_.measure -eq $key }).value
        $observed, $difference, $result = Compare-Value $expected $values[$i] ($Integers -contains $key)
        $results.Add([pscustomobject]@{
            set = "reference"; context = "$id"; description = $rows[0].description; measure = $key
            expected = $expected; observed = $observed; difference = $difference; result = $result
        })
        $i++
    }
}

foreach ($case in $Manual) {
    $names = @($case.Checks.Keys)
    $query = New-Query $case.Filters $names
    $queries.Add("// manual context $($case.Id): $($case.Description)`n$query`n")
    $values = @(Invoke-Dax $query $names.Count)
    for ($i = 0; $i -lt $names.Count; $i++) {
        $observed, $difference, $result = Compare-Value $case.Checks[$names[$i]] $values[$i] ($names[$i] -eq "Closing Stock Units")
        $results.Add([pscustomobject]@{
            set = "manual"; context = $case.Id; description = $case.Description; measure = $names[$i]
            expected = $case.Checks[$names[$i]]; observed = $observed; difference = $difference; result = $result
        })
    }
}

foreach ($case in $Added) {
    $names = @($case.Checks.Keys)
    $query = New-Query $case.Filters $names
    $queries.Add("// added measures $($case.Id): $($case.Description)`n$query`n")
    $values = @(Invoke-Dax $query $names.Count)
    for ($i = 0; $i -lt $names.Count; $i++) {
        $observed, $difference, $result = Compare-Value $case.Checks[$names[$i]] $values[$i] ($AddedIntegers -contains $names[$i])
        $results.Add([pscustomobject]@{
            set = "added"; context = $case.Id; description = $case.Description; measure = $names[$i]
            expected = $case.Checks[$names[$i]]; observed = $observed; difference = $difference; result = $result
        })
    }
}
$connection.Close()

Set-Content -Path (Join-Path $Here "reference_queries.dax") -Value ($queries -join "`n") -Encoding UTF8
$results | Export-Csv -Path (Join-Path $Here "dax_validation_results.csv") -NoTypeInformation -Encoding UTF8
$failed = @($results | Where-Object { $_.result -eq "fail" })
"{0} comparisons in {1:n1} s: {2} passed, {3} failed" -f $results.Count, ((Get-Date) - $started).TotalSeconds, ($results.Count - $failed.Count), $failed.Count
$results | Group-Object set | ForEach-Object { "  {0}: {1} of {2} passed" -f $_.Name, @($_.Group | Where-Object result -eq "pass").Count, $_.Count }
$failed | Format-Table set, context, measure, expected, observed, difference -AutoSize
