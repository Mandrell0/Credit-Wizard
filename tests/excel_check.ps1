# Opens a workbook in Excel, recalculates it (iteratively, as the model needs) and prints what the tests check:
# every cell that shows an error, and chosen rows of chosen sheets. Used by tests/test_model_build.py when Excel
# is installed (Windows only).
param([string]$Path, [string]$Rows)
$ErrorActionPreference = "Stop"
$x = New-Object -ComObject Excel.Application
$x.Visible = $false
$x.DisplayAlerts = $false
try {
    $wb = $x.Workbooks.Open($Path)
    $x.Iteration = $true
    $x.MaxIterations = 200
    $x.MaxChange = 0.0001
    $x.CalculateFull()
    foreach ($ws in $wb.Worksheets) {
        $used = $ws.UsedRange
        foreach ($c in $used.Cells) {
            $v = $c.Value2
            if ($c.HasFormula -and ($v -is [int]) -and ($v -le -2146826246) -and ($v -ge -2146826281)) {
                "ERROR`t$($ws.Name)`t$($c.Address($false, $false))`t$($c.Text)`t$($c.Formula)"
            }
        }
    }
    foreach ($spec in $Rows.Split(";")) {
        if (-not $spec) { continue }
        $parts = $spec.Split("|")
        $ws = $wb.Worksheets.Item($parts[0])
        $vals = @()
        foreach ($addr in $parts[1].Split(",")) { $vals += "$addr=$($ws.Range($addr).Value2)" }
        "ROW`t$($parts[0])`t$($vals -join "`t")"
    }
    $wb.Close($false)
} finally {
    $x.Quit()
    [System.Runtime.InteropServices.Marshal]::ReleaseComObject($x) | Out-Null
}
