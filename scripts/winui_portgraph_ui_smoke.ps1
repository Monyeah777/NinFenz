param(
    [Parameter(Mandatory=$true)][string]$Exe,
    [Parameter(Mandatory=$true)][string]$DataRoot,
    [string]$WatchState = "",
    [int]$TimeoutSec = 45
)
$ErrorActionPreference = "Stop"
$proc = $null
try {
    Add-Type -AssemblyName UIAutomationClient
    Add-Type -AssemblyName UIAutomationTypes
    $proc = Start-Process -FilePath $Exe -ArgumentList @("--data-root", $DataRoot) -PassThru
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    $hwnd = 0
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 400
        try { $proc.Refresh() } catch { break }
        if ($proc.HasExited) { throw "app exited early" }
        if ($proc.MainWindowHandle -ne 0 -and $proc.MainWindowTitle -like "NF Studio*") { $hwnd = $proc.MainWindowHandle; break }
    }
    if ($hwnd -eq 0) { throw "main window not ready" }
    Start-Sleep -Milliseconds 800
    $root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
    function Find-ById($node, $id) {
        $cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::AutomationIdProperty, $id)
        return $node.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cond)
    }
    function Wait-ById($node, $id, $seconds) {
        $end = (Get-Date).AddSeconds($seconds)
        while ((Get-Date) -lt $end) {
            $e = Find-ById $node $id
            if ($e) { return $e }
            Start-Sleep -Milliseconds 200
        }
        return $null
    }
    function Invoke-El($node) {
        $pat = $node.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
        $pat.Invoke()
    }
    function Set-El($node, $value) {
        $pat = $node.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
        $pat.SetValue($value)
    }
    $nav = Wait-ById $root "NavToggleButton" $TimeoutSec
    if (-not $nav) { throw "NavToggleButton not found" }
    Invoke-El $nav
    $hint = Wait-ById $root "GlobalSearchHint" 10
    if (-not $hint) { throw "GlobalSearchHint not found" }
    Invoke-El $hint
    Start-Sleep -Milliseconds 500
    $editCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::AutomationIdProperty, "TextBox")
    $edit = $root.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $editCond)
    if (-not $edit) { throw "global search edit not found" }
    Set-El $edit "Port Graph"
    Start-Sleep -Milliseconds 900
    $listCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::ListItem)
    $items = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $listCond)
    $target = $null
    foreach ($it in $items) { if ($it.Current.Name -like "*Port Graph*") { $target = $it; break } }
    if (-not $target) { throw "Port Graph search result not found" }
    try { Invoke-El $target } catch {
        $sel = $target.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern)
        $sel.Select()
        Start-Sleep -Milliseconds 300
    }
    $goal = Wait-ById $root "GoalBox" 15
    if (-not $goal) { throw "Port Graph page did not open" }
    $status = Wait-ById $root "StatusText" 15
    $statusDeadline = (Get-Date).AddSeconds(15)
    while ((Get-Date) -lt $statusDeadline -and -not ($status.Current.Name -like "ledger:*")) { Start-Sleep -Milliseconds 250 }
    if (-not ($status.Current.Name -like "ledger:*")) { throw "ledger status not shown: " + $status.Current.Name }
    $seeds = Wait-ById $root "SeedsBox" 10
    Set-El $goal "nf.op.canonical.out@1"
    Set-El $seeds "nf.op.canonical.in@1"
    $closureBtn = Wait-ById $root "ClosurePlanButton" 10
    Invoke-El $closureBtn
    $closureText = Wait-ById $root "ClosurePlanText" 10
    $cend = (Get-Date).AddSeconds(20)
    while ((Get-Date) -lt $cend -and -not ($closureText.Current.Name -like "closure plan:*")) { Start-Sleep -Milliseconds 250 }
    if (-not ($closureText.Current.Name -like "closure plan:*")) { throw "closure plan text missing" }
    $watchText = $null
    if ($WatchState -ne "") {
        $watchBox = Wait-ById $root "WatchStateBox" 10
        Set-El $watchBox $WatchState
        $watchBtn = Wait-ById $root "WatchStatusButton" 10
        Invoke-El $watchBtn
        $watchEl = Wait-ById $root "WatchText" 10
        $wend = (Get-Date).AddSeconds(10)
        while ((Get-Date) -lt $wend -and -not ($watchEl.Current.Name -like "watch:*")) { Start-Sleep -Milliseconds 250 }
        $watchText = $watchEl.Current.Name
    }
    @{ ok = $true; page = "Port Graph"; status_text = $status.Current.Name; closure_plan = $closureText.Current.Name; watch_status = $watchText } | ConvertTo-Json -Compress
    $code = 0
} catch {
    @{ ok = $false; error = $_.Exception.Message } | ConvertTo-Json -Compress
    $code = 1
} finally {
    if ($proc -and -not $proc.HasExited) { try { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue } catch {} }
}
exit $code
