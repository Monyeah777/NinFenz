param(
    [Parameter(Mandatory=$true)][string]$Exe,
    [Parameter(Mandatory=$true)][string]$DataRoot,
    [string]$WatchState = "",
    [string]$GraphPath = "",
    [string]$PrevCheck = "",
    [string]$CurCheck = "",
    [string]$TemplatePath = "",
    [string]$OrderId = "o1",
    [string]$PlanPath = "",
    [string]$RequestsPath = "",
    [string]$BatchPath = "",
    [string]$OrdersDir = "",
    [string]$ImportRoot = "",
    [string]$ReflowRoot = "",
    [string]$DesktopRoot = "",
    [string]$ProvenancePath = "",
    [string]$Contract = "",
    [string]$ContentLen = "3",
    [string]$WritePlanPath = "",
    [string]$WriteRequestsPath = "",
    [string]$WritePlanDigest = "",
    [string]$RunPlanPath = "",
    [string]$RunRequestsPath = "",
    [string]$WatchStateLive = "",
    [string]$WatchStateDead = "",
    [string]$WatchStateReal = "",
    [string]$RefreshProbePath = "",
    [string]$TraceFile = "",
    [int]$TimeoutSec = 45
)
$ErrorActionPreference = "Stop"
function Trace($msg) {
    if ($TraceFile -ne "") {
        try { Add-Content -Path $TraceFile -Value ((Get-Date).ToString("HH:mm:ss.fff") + " " + $msg) -Encoding UTF8 } catch {}
    }
}
$proc = $null
try {
    Add-Type -AssemblyName UIAutomationClient
    Add-Type -AssemblyName UIAutomationTypes
    Trace "launch"
    $start = [System.Diagnostics.ProcessStartInfo]::new()
    $start.FileName = [System.IO.Path]::GetFullPath($Exe)
    $start.UseShellExecute = $false
    $start.Arguments = '--data-root "' + [System.IO.Path]::GetFullPath($DataRoot).TrimEnd('\') + '"'
    $proc = [System.Diagnostics.Process]::Start($start)
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    $hwnd = 0
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 400
        try { $proc.Refresh() } catch { break }
        if ($proc.HasExited) { throw "app exited early" }
        if ($proc.MainWindowHandle -ne 0 -and $proc.MainWindowTitle -like "NF Studio*") { $hwnd = $proc.MainWindowHandle; break }
    }
    if ($hwnd -eq 0) { throw "main window not ready" }
    Trace "window-ready"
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
    function Wait-TextStarts($node, $id, $prefix, $seconds) {
        $el = Wait-ById $node $id $seconds
        if (-not $el) { throw "$id not found" }
        $end = (Get-Date).AddSeconds($seconds)
        while ((Get-Date) -lt $end -and -not ($el.Current.Name.StartsWith($prefix))) { Start-Sleep -Milliseconds 200 }
        if (-not ($el.Current.Name.StartsWith($prefix))) { throw "$id text mismatch: " + $el.Current.Name }
        return $el.Current.Name
    }
    function Wait-TextExact($node, $id, $expected, $seconds) {
        $el = Wait-ById $node $id $seconds
        if (-not $el) { throw "$id not found" }
        $end = (Get-Date).AddSeconds($seconds)
        while ((Get-Date) -lt $end -and $el.Current.Name -ne $expected) { Start-Sleep -Milliseconds 200 }
        if ($el.Current.Name -ne $expected) { throw "$id text mismatch: " + $el.Current.Name }
        return $el.Current.Name
    }
    function Wait-TextContains($node, $id, $needle, $seconds) {
        $el = Wait-ById $node $id $seconds
        if (-not $el) { throw "$id not found" }
        $end = (Get-Date).AddSeconds($seconds)
        while ((Get-Date) -lt $end -and -not ($el.Current.Name.Contains($needle))) { Start-Sleep -Milliseconds 200 }
        if (-not ($el.Current.Name.Contains($needle))) { throw "$id text missing: " + $needle }
        return $el.Current.Name
    }
    function Select-ComboItem($node, $id, $itemName) {
        $combo = Wait-ById $node $id 10
        if (-not $combo) { throw "$id not found" }
        $expand = $combo.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern)
        $expand.Expand()
        Start-Sleep -Milliseconds 400
        $itemCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::ListItem)
        $items = $combo.FindAll([System.Windows.Automation.TreeScope]::Descendants, $itemCond)
        $target = $null
        foreach ($item in $items) { if ($item.Current.Name -eq $itemName) { $target = $item; break } }
        if (-not $target) { throw "$id item not found: $itemName" }
        $sel = $target.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern)
        $sel.Select()
        Start-Sleep -Milliseconds 300
        try { $expand.Collapse() } catch {}
        Start-Sleep -Milliseconds 200
    }
    # UIA ToggleState can lag behind CheckBox.IsChecked after a page refresh; normalize to Off then On
    # immediately before a confirmed write so the page reads IsChecked==true.
    function Ensure-Check($node, $id) {
        $c = Wait-ById $node $id 10
        if (-not $c) { throw "$id not found" }
        $pat = $c.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern)
        for ($i = 0; $i -lt 2; $i++) {
            if ($pat.Current.ToggleState.ToString() -eq "Off") { break }
            $pat.Toggle()
            $end = (Get-Date).AddSeconds(2)
            while ((Get-Date) -lt $end -and $pat.Current.ToggleState.ToString() -ne "Off") { Start-Sleep -Milliseconds 100 }
        }
        $pat.Toggle()
        $end = (Get-Date).AddSeconds(2)
        while ((Get-Date) -lt $end -and $pat.Current.ToggleState.ToString() -ne "On") { Start-Sleep -Milliseconds 100 }
        Start-Sleep -Milliseconds 250
    }
    function Ensure-Confirm($node) { Ensure-Check $node "ConfirmCheck" }
    function Assert-ConfirmationCleared($node, $id) {
        $box = Wait-ById $node $id 5
        if (-not $box) { throw "$id not found" }
        $pattern = $box.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern)
        $deadline = (Get-Date).AddSeconds(3)
        while ($pattern.Current.ToggleState.ToString() -ne "Off") {
            if ((Get-Date) -ge $deadline) { throw "$id kept a previous confirmation" }
            Start-Sleep -Milliseconds 100
        }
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
    Trace "page-open"
    $status = Wait-ById $root "StatusText" 15
    $statusDeadline = (Get-Date).AddSeconds(15)
    while ((Get-Date) -lt $statusDeadline -and -not ($status.Current.Name -like "ledger:*")) { Start-Sleep -Milliseconds 250 }
    if (-not ($status.Current.Name -like "ledger:*")) { throw "ledger status not shown: " + $status.Current.Name }
    Trace "ledger-read"
    $negOrderEmpty = $null
    $negTemplateEmpty = $null
    $negGraphEmpty = $null
    $negDiffEmpty = $null
    $negBatchEmpty = $null
    $negRouteEmpty = $null
    $negClosureEmpty = $null
    $negWatchEmpty = $null
    $negReadEmpty = $null
    $negStalePlanEmpty = $null
    $negReviewEmpty = $null
    $negOrderMissing = $null
    $negTemplateMissing = $null
    $negGraphMissing = $null
    $negDiffMissing = $null
    $negBatchMissing = $null
    $negReadMissing = $null
    $negStalePlanMissing = $null
    $negWatchMissing = $null
    $planBtn0 = Wait-ById $root "PlanButton" 10
    Invoke-El $planBtn0
    $negOrderEmpty = Wait-TextExact $root "PlanText" "invalid order id" 10
    $templateBtn0 = Wait-ById $root "TemplateButton" 10
    Invoke-El $templateBtn0
    $negTemplateEmpty = Wait-TextExact $root "TemplateText" "template path is required" 10
    $graphBtn0 = Wait-ById $root "GraphCheckButton" 10
    Invoke-El $graphBtn0
    $negGraphEmpty = Wait-TextExact $root "GraphCheckText" "graph path is required" 10
    $diffBtn0 = Wait-ById $root "StaleDiffButton" 10
    Invoke-El $diffBtn0
    $negDiffEmpty = Wait-TextExact $root "StaleDiffText" "previous and current graph-check paths are required" 10
    $batchBtn0 = Wait-ById $root "BatchButton" 10
    Invoke-El $batchBtn0
    $negBatchEmpty = Wait-TextExact $root "BatchText" "batch file and orders directory are required" 10
    $routeBtn0 = Wait-ById $root "RouteButton" 10
    Invoke-El $routeBtn0
    $negRouteEmpty = Wait-TextExact $root "RouteText" "contract is required" 10
    $closureBtn0 = Wait-ById $root "ClosurePlanButton" 10
    Invoke-El $closureBtn0
    $negClosureEmpty = Wait-TextExact $root "ClosurePlanText" "goal contract is required" 10
    $watchBtn0 = Wait-ById $root "WatchStatusButton" 10
    Invoke-El $watchBtn0
    $negWatchEmpty = Wait-TextExact $root "WatchText" "watch state directory is required" 10
    $readBtn0 = Wait-ById $root "ReadPlanButton" 10
    Invoke-El $readBtn0
    $negReadEmpty = Wait-TextExact $root "ReadPlanText" "plan and requests paths are required" 10
    $stalePlanBtn0 = Wait-ById $root "StalePlanButton" 10
    Invoke-El $stalePlanBtn0
    $negStalePlanEmpty = Wait-TextExact $root "StalePlanText" "plan path is required" 10
    $acceptBtn0 = Wait-ById $root "AcceptButton" 10
    Invoke-El $acceptBtn0
    $negReviewEmpty = Wait-TextExact $root "ReviewText" "select a candidate asset first" 10
    $missingFile = Join-Path $DataRoot "nf-negative-missing.json"
    $missingDir = Join-Path $DataRoot "nf-negative-no-watch"
    $orderBox0 = Wait-ById $root "OrderIdBox" 10
    Set-El $orderBox0 "nosuch"
    Invoke-El $planBtn0
    $negOrderMissing = Wait-TextStarts $root "PlanText" "order file missing: " 10
    $templateBox0 = Wait-ById $root "TemplatePathBox" 10
    Set-El $templateBox0 $missingFile
    Invoke-El $templateBtn0
    $negTemplateMissing = Wait-TextExact $root "TemplateText" "template file missing" 10
    $graphBox0 = Wait-ById $root "GraphPathBox" 10
    Set-El $graphBox0 $missingFile
    Invoke-El $graphBtn0
    $negGraphMissing = Wait-TextExact $root "GraphCheckText" "graph file missing" 10
    $prevBox0 = Wait-ById $root "PreviousCheckBox" 10
    $curBox0 = Wait-ById $root "CurrentCheckBox" 10
    Set-El $prevBox0 $missingFile
    Set-El $curBox0 $missingFile
    Invoke-El $diffBtn0
    $negDiffMissing = Wait-TextExact $root "StaleDiffText" "graph-check file missing" 10
    $batchBox0 = Wait-ById $root "BatchPathBox" 10
    $ordersBox0 = Wait-ById $root "OrdersDirBox" 10
    Set-El $batchBox0 $missingFile
    Set-El $ordersBox0 $DataRoot
    Invoke-El $batchBtn0
    $negBatchMissing = Wait-TextExact $root "BatchText" "batch file missing" 10
    $planBox0 = Wait-ById $root "PlanPathBox" 10
    $reqBox0 = Wait-ById $root "RequestsPathBox" 10
    Set-El $planBox0 $missingFile
    Set-El $reqBox0 $missingFile
    Invoke-El $readBtn0
    $negReadMissing = Wait-TextExact $root "ReadPlanText" "plan or requests file missing" 10
    Invoke-El $stalePlanBtn0
    $negStalePlanMissing = Wait-TextExact $root "StalePlanText" "plan file missing" 10
    $watchBox0 = Wait-ById $root "WatchStateBox" 10
    Set-El $watchBox0 $missingDir
    Invoke-El $watchBtn0
    $negWatchMissing = Wait-TextExact $root "WatchText" "watch state file missing" 10
    Trace "negative-pass"
    $seeds = Wait-ById $root "SeedsBox" 10
    Set-El $goal "nf.op.canonical.out@1"
    Set-El $seeds "nf.op.canonical.in@1"
    $closureBtn = Wait-ById $root "ClosurePlanButton" 10
    Invoke-El $closureBtn
    $closureText = Wait-ById $root "ClosurePlanText" 10
    $cend = (Get-Date).AddSeconds(20)
    while ((Get-Date) -lt $cend -and -not ($closureText.Current.Name -like "closure plan:*")) { Start-Sleep -Milliseconds 250 }
    if (-not ($closureText.Current.Name -like "closure plan:*")) { throw "closure plan text missing" }
    $writeClosureText = $null
    if ($WritePlanDigest -ne "") {
        Set-El $goal "nf.op.quantity-render.out@1"
        Set-El $seeds "nf.op.quantity-render.in@1"
        Ensure-Check $root "ClosureWriteCheck"
        Invoke-El $closureBtn
        $writeClosureText = Wait-TextContains $root "ClosurePlanText" ("digest=" + $WritePlanDigest) 20
    }
    Trace "closure-plan"
    $graphCheckText = $null
    if ($GraphPath -ne "") {
        $graphBox = Wait-ById $root "GraphPathBox" 10
        Set-El $graphBox $GraphPath
        $graphBtn = Wait-ById $root "GraphCheckButton" 10
        Invoke-El $graphBtn
        $graphCheckText = Wait-TextStarts $root "GraphCheckText" "graph check:" 20
    }
    $staleDiffText = $null
    if ($PrevCheck -ne "" -and $CurCheck -ne "") {
        $prevBox = Wait-ById $root "PreviousCheckBox" 10
        $curBox = Wait-ById $root "CurrentCheckBox" 10
        Set-El $prevBox $PrevCheck
        Set-El $curBox $CurCheck
        $diffBtn = Wait-ById $root "StaleDiffButton" 10
        Invoke-El $diffBtn
        $staleDiffText = Wait-TextStarts $root "StaleDiffText" "stale diff:" 20
    }
    $routeText = $null
    $routeContract = Wait-ById $root "RouteContractBox" 10
    $routeAvail = Wait-ById $root "RouteAvailableBox" 10
    Set-El $routeContract "nf.op.canonical.out@1"
    Set-El $routeAvail "nf.op.canonical.in@1"
    $routeBtn = Wait-ById $root "RouteButton" 10
    Invoke-El $routeBtn
    $routeText = Wait-TextStarts $root "RouteText" "contract route:" 20
    $writeRouteText = $null
    Set-El $routeContract "nf.op.quantity-render.out@1"
    Set-El $routeAvail "nf.op.quantity-render.in@1"
    Ensure-Check $root "RouteWriteCheck"
    Invoke-El $routeBtn
    $writeRouteText = Wait-TextContains $root "RouteText" "chosen=core_op:quantity-render" 20
    $orderText = $null
    if ($OrderId -ne "") {
        $orderBox = Wait-ById $root "OrderIdBox" 10
        Set-El $orderBox $OrderId
        $orderBtn = Wait-ById $root "PlanButton" 10
        Invoke-El $orderBtn
        $orderText = Wait-TextStarts $root "PlanText" "order route:" 20
    }
    $templateText = $null
    if ($TemplatePath -ne "") {
        $templateBox = Wait-ById $root "TemplatePathBox" 10
        Set-El $templateBox $TemplatePath
        $templateBtn = Wait-ById $root "TemplateButton" 10
        Invoke-El $templateBtn
        $templateText = Wait-TextStarts $root "TemplateText" "template route:" 20
    }
    Trace "routes"
    $readPlanText = $null
    if ($PlanPath -ne "" -and $RequestsPath -ne "") {
        $planBox = Wait-ById $root "PlanPathBox" 10
        $reqBox = Wait-ById $root "RequestsPathBox" 10
        Set-El $planBox $PlanPath
        Set-El $reqBox $RequestsPath
        $readBtn = Wait-ById $root "ReadPlanButton" 10
        Invoke-El $readBtn
        $readPlanText = Wait-TextStarts $root "ReadPlanText" "read plan:" 20
    }
    Trace "read-plan"
    $stalePlanText = $null
    if ($PlanPath -ne "" -and $RequestsPath -ne "") {
        $stalePlanBtn = Wait-ById $root "StalePlanButton" 10
        Invoke-El $stalePlanBtn
        $stalePlanText = Wait-TextStarts $root "StalePlanText" "plan stale check:" 20
    }
    $batchText = $null
    if ($BatchPath -ne "" -and $OrdersDir -ne "") {
        $batchBox = Wait-ById $root "BatchPathBox" 10
        $ordersBox = Wait-ById $root "OrdersDirBox" 10
        Set-El $batchBox $BatchPath
        Set-El $ordersBox $OrdersDir
        $batchBtn = Wait-ById $root "BatchButton" 10
        Invoke-El $batchBtn
        $batchText = Wait-TextStarts $root "BatchText" "batch route:" 20
    }
    Trace "batch"
    $candidatesHeader = Wait-TextStarts $root "CandidatesHeader" "candidates" 10
    $assetHeader = Wait-TextStarts $root "AssetListHeader" "assets" 10
    $execBtn = Wait-ById $root "ExecButton" 10
    Invoke-El $execBtn
    $execGate = Wait-TextExact $root "ExecText" "write plan requires the confirm checkbox" 10
    $lifeBtn = Wait-ById $root "LifecycleButton" 10
    Invoke-El $lifeBtn
    $lifeGate = Wait-TextExact $root "LifecycleText" "lifecycle write requires the confirm checkbox" 10
    $importBtn = Wait-ById $root "ImportButton" 10
    Invoke-El $importBtn
    $importGate = Wait-TextExact $root "ImportText" "legacy import requires the confirm checkbox" 10
    $reenterBtn = Wait-ById $root "ReenterButton" 10
    Invoke-El $reenterBtn
    $reenterGate = Wait-TextExact $root "ReenterText" "reentry write requires the confirm checkbox" 10
    Trace "gates"
    $writePlanText = $null
    if ($WritePlanPath -ne "" -and $WriteRequestsPath -ne "") {
        $planBox2 = Wait-ById $root "PlanPathBox" 10
        $reqBox2 = Wait-ById $root "RequestsPathBox" 10
        Set-El $planBox2 $WritePlanPath
        Ensure-Check $root "ExecConfirmCheck"
        Set-El $reqBox2 $WriteRequestsPath
        Assert-ConfirmationCleared $root "ExecConfirmCheck"
        Ensure-Check $root "ExecConfirmCheck"
        $execBtn2 = Wait-ById $root "ExecButton" 10
        Invoke-El $execBtn2
        $writePlanText = Wait-TextStarts $root "ExecText" "write plan: ok=true " 20
        Assert-ConfirmationCleared $root "ExecConfirmCheck"
    }
    Trace "write-plan"
    $runPlanText = $null
    $runPlanErrorText = $null
    if ($RunPlanPath -ne "" -and $RunRequestsPath -ne "") {
        Select-ComboItem $root "BucketBox" "run"
        $planBox3 = Wait-ById $root "PlanPathBox" 10
        $reqBox3 = Wait-ById $root "RequestsPathBox" 10
        Set-El $planBox3 ""
        Set-El $reqBox3 ""
        $execBtn3 = Wait-ById $root "ExecButton" 10
        Invoke-El $execBtn3
        $runPlanErrorText = Wait-TextExact $root "ExecText" "write plan requires the confirm checkbox" 10
        Set-El $planBox3 $RunPlanPath
        Set-El $reqBox3 $RunRequestsPath
        Ensure-Check $root "ExecConfirmCheck"
        Invoke-El $execBtn3
        $runPlanText = Wait-TextStarts $root "ExecText" "write plan: ok=true " 20
        Assert-ConfirmationCleared $root "ExecConfirmCheck"
    }
    Trace "run-plan"
    $importDoneText = $null
    $candidatesAfterImport = $null
    if ($ImportRoot -ne "") {
        $importRootBox = Wait-ById $root "ImportRootBox" 10
        Set-El $importRootBox $ImportRoot
        Ensure-Confirm $root
        $importBtn2 = Wait-ById $root "ImportButton" 10
        Invoke-El $importBtn2
        $importDoneText = Wait-TextStarts $root "ImportText" "import done:" 20
        $candidatesAfterImport = Wait-TextExact $root "CandidatesHeader" "candidates (candidate): 1" 10
    }
    Trace "import"
    $reviewText = $null
    $assetsAfterReview = $null
    $candidatesAfterReview = $null
    if ($ImportRoot -ne "") {
        $candList = Wait-ById $root "CandidateList" 10
        $liCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::ListItem)
        $candItems = $candList.FindAll([System.Windows.Automation.TreeScope]::Descendants, $liCond)
        if ($candItems.Count -lt 1) { throw "candidate list has no items after import" }
        $sel = $candItems[0].GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern)
        $sel.Select()
        Start-Sleep -Milliseconds 300
        $reviewerBox = Wait-ById $root "ReviewerBox" 10
        Set-El $reviewerBox "tester"
        Ensure-Confirm $root
        $acceptBtn = Wait-ById $root "AcceptButton" 10
        Invoke-El $acceptBtn
        $reviewText = Wait-TextStarts $root "ReviewText" "review done: accept " 20
        $assetsAfterReview = Wait-TextExact $root "AssetListHeader" "assets (accepted): 1" 10
        $candidatesAfterReview = Wait-TextExact $root "CandidatesHeader" "candidates (candidate): 0" 10
    }
    $lifecycleText = $null
    $assetsAfterPromote = $null
    $reenterText = $null
    $candidatesAfterReenter = $null
    $rejectText = $null
    $candidatesAfterReject = $null
    $assetIdFromList = $null
    $assetsCanonical = $null
    $markStaleText = $null
    $assetsAfterMarkStale = $null
    $refreshText = $null
    $assetsAfterRefresh = $null
    $deprecateText = $null
    $assetsAfterDeprecate = $null
    $assetsDeprecated = $null
    if ($reviewText -ne $null) {
        $acceptedId = ($reviewText -split "\s+")[-1]
        $assetIdBox = Wait-ById $root "AssetIdBox" 10
        $assetList = Wait-ById $root "AssetList" 10
        $assetSelCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::ListItem)
        $assetItems = $assetList.FindAll([System.Windows.Automation.TreeScope]::Descendants, $assetSelCond)
        if ($assetItems.Count -lt 1) { throw "asset list has no items after accept" }
        $assetSel = $assetItems[0].GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern)
        $assetSel.Select()
        $idEnd = (Get-Date).AddSeconds(5)
        while ((Get-Date) -lt $idEnd) {
            $av = $assetIdBox.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern).Current.Value
            if ($av -eq $acceptedId) { $assetIdFromList = $av; break }
            Start-Sleep -Milliseconds 150
        }
        if ($assetIdFromList -ne $acceptedId) { throw "asset selection did not fill AssetIdBox" }
        $noteBox = Wait-ById $root "LifecycleNoteBox" 10
        Set-El $noteBox "ui smoke promote"
        Ensure-Confirm $root
        $lifecycleBtn2 = Wait-ById $root "LifecycleButton" 10
        Invoke-El $lifecycleBtn2
        $lifecycleText = Wait-TextStarts $root "LifecycleText" "lifecycle done: promote " 20
        $assetsAfterPromote = Wait-TextExact $root "AssetListHeader" "assets (accepted): 0" 10
        Select-ComboItem $root "AssetFilterBox" "canonical"
        $assetsCanonical = Wait-TextExact $root "AssetListHeader" "assets (canonical): 1" 10
        Select-ComboItem $root "LifecycleActionBox" "mark-stale"
        $markStaleNoteBox = Wait-ById $root "LifecycleNoteBox" 10
        Set-El $markStaleNoteBox "ui smoke mark-stale"
        Ensure-Confirm $root
        Invoke-El $lifecycleBtn2
        $markStaleText = Wait-TextStarts $root "LifecycleText" "lifecycle done: mark-stale " 20
        $assetsAfterMarkStale = Wait-TextExact $root "AssetListHeader" "assets (canonical): 1" 10
        Select-ComboItem $root "LifecycleActionBox" "refresh"
        $refreshNoteBox = Wait-ById $root "LifecycleNoteBox" 10
        Set-El $refreshNoteBox "ui smoke refresh"
        Ensure-Confirm $root
        Invoke-El $lifecycleBtn2
        $refreshText = Wait-TextStarts $root "LifecycleText" "lifecycle done: refresh " 20
        $assetsAfterRefresh = Wait-TextExact $root "AssetListHeader" "assets (canonical): 1" 10
        Select-ComboItem $root "LifecycleActionBox" "deprecate"
        $deprecateNoteBox = Wait-ById $root "LifecycleNoteBox" 10
        Set-El $deprecateNoteBox "ui smoke deprecate"
        Ensure-Confirm $root
        Invoke-El $lifecycleBtn2
        $deprecateText = Wait-TextStarts $root "LifecycleText" "lifecycle done: deprecate " 20
        $assetsAfterDeprecate = Wait-TextExact $root "AssetListHeader" "assets (canonical): 0" 10
        Select-ComboItem $root "AssetFilterBox" "deprecated"
        $assetsDeprecated = Wait-TextExact $root "AssetListHeader" "assets (deprecated): 1" 10
        if ($ProvenancePath -ne "" -and $Contract -ne "") {
            $provBox = Wait-ById $root "ProvenancePathBox" 10
            Set-El $provBox $ProvenancePath
            $lenBox = Wait-ById $root "ContentLenBox" 10
            Set-El $lenBox $ContentLen
            $contractBox = Wait-ById $root "ContractBox" 10
            Set-El $contractBox $Contract
            Ensure-Confirm $root
            $reenterBtn2 = Wait-ById $root "ReenterButton" 10
            Invoke-El $reenterBtn2
            $reenterText = Wait-TextStarts $root "ReenterText" "reenter done: id=" 20
            $candidatesAfterReenter = Wait-TextExact $root "CandidatesHeader" "candidates (candidate): 1" 10
            $rejectCandList = Wait-ById $root "CandidateList" 10
            $rejectItems = $rejectCandList.FindAll([System.Windows.Automation.TreeScope]::Descendants, $liCond)
            if ($rejectItems.Count -lt 1) { throw "candidate list has no items before reject" }
            $rejectSel = $rejectItems[0].GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern)
            $rejectSel.Select()
            Start-Sleep -Milliseconds 300
            Ensure-Confirm $root
            $rejectBtn = Wait-ById $root "RejectButton" 10
            Invoke-El $rejectBtn
            $rejectText = Wait-TextStarts $root "ReviewText" "review done: reject " 20
            $candidatesAfterReject = Wait-TextExact $root "CandidatesHeader" "candidates (candidate): 0" 10
        }
    }
    Trace "review-lifecycle"
    $reflowText = $null
    $reflowReimportText = $null
    $candidatesAfterReflow = $null
    $desktopText = $null
    $candidatesAfterDesktop = $null
    $assetsCandidate = $null
    $assetsRejected = $null
    if ($ReflowRoot -ne "") {
        Select-ComboItem $root "ImportSourceBox" "reflow"
        $importRootBox3 = Wait-ById $root "ImportRootBox" 10
        Set-El $importRootBox3 $ReflowRoot
        Ensure-Confirm $root
        $importBtn3 = Wait-ById $root "ImportButton" 10
        Invoke-El $importBtn3
        $reflowText = Wait-TextStarts $root "ImportText" "import done: source=reflow " 20
        $candidatesAfterReflow = Wait-TextExact $root "CandidatesHeader" "candidates (candidate): 1" 10
        Ensure-Confirm $root
        Invoke-El $importBtn3
        $reflowReimportText = Wait-TextStarts $root "ImportText" "import done: source=reflow imported=0 " 20
    }
    if ($DesktopRoot -ne "") {
        Select-ComboItem $root "ImportSourceBox" "desktop"
        $importRootBox4 = Wait-ById $root "ImportRootBox" 10
        Set-El $importRootBox4 $DesktopRoot
        Ensure-Confirm $root
        $importBtn4 = Wait-ById $root "ImportButton" 10
        Invoke-El $importBtn4
        $desktopText = Wait-TextStarts $root "ImportText" "import done: source=desktop " 20
        $candidatesAfterDesktop = Wait-TextExact $root "CandidatesHeader" "candidates (candidate): 2" 10
        Select-ComboItem $root "AssetFilterBox" "candidate"
        $assetsCandidate = Wait-TextExact $root "AssetListHeader" "assets (candidate): 2" 10
        Select-ComboItem $root "AssetFilterBox" "rejected"
        $assetsRejected = Wait-TextExact $root "AssetListHeader" "assets (rejected): 1" 10
    }
    Trace "legacy-imports"
    $candidatesAfterRefresh = $null
    $refreshStatusText = $null
    if ($RefreshProbePath -ne "") {
        $probeDir = Join-Path $DataRoot "asset-ledger\candidate"
        New-Item -ItemType Directory -Force -Path $probeDir | Out-Null
        Copy-Item -Path $RefreshProbePath -Destination (Join-Path $probeDir "a_refresh-probe.json") -Force
        $refreshBtn = Wait-ById $root "RefreshButton" 10
        Invoke-El $refreshBtn
        $candidatesAfterRefresh = Wait-TextExact $root "CandidatesHeader" "candidates (candidate): 3" 10
        $refreshStatusText = (Wait-ById $root "StatusText" 5).Current.Name
    }
    Trace "refresh"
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
    Trace "watch-finished"
    $watchLiveText = $null
    if ($WatchStateLive -ne "") {
        $watchBox2 = Wait-ById $root "WatchStateBox" 10
        Set-El $watchBox2 $WatchStateLive
        $watchBtn2 = Wait-ById $root "WatchStatusButton" 10
        Invoke-El $watchBtn2
        $watchLiveText = Wait-TextStarts $root "WatchText" "watch: status=running" 10
    }
    Trace "watch-live"
    $watchDeadText = $null
    if ($WatchStateDead -ne "") {
        $watchBox3 = Wait-ById $root "WatchStateBox" 10
        Set-El $watchBox3 $WatchStateDead
        $watchBtn3 = Wait-ById $root "WatchStatusButton" 10
        Invoke-El $watchBtn3
        $watchDeadText = Wait-TextStarts $root "WatchText" "watch: status=running" 10
    }
    Trace "watch-dead"
    $watchRealText = $null
    if ($WatchStateReal -ne "") {
        $watchBox4 = Wait-ById $root "WatchStateBox" 10
        Set-El $watchBox4 $WatchStateReal
        $watchBtn4 = Wait-ById $root "WatchStatusButton" 10
        Invoke-El $watchBtn4
        $watchRealText = Wait-TextStarts $root "WatchText" "watch: status=finished" 10
    }
    Trace "watch-real"
    @{ ok = $true; page = "Port Graph"; status_text = $status.Current.Name; closure_plan = $closureText.Current.Name; watch_status = $watchText; graph_check = $graphCheckText; stale_diff = $staleDiffText; route_text = $routeText; order_text = $orderText; template_text = $templateText; read_plan_text = $readPlanText; batch_text = $batchText; candidates_header = $candidatesHeader; assets_header = $assetHeader; import_done_text = $importDoneText; candidates_after_import = $candidatesAfterImport; review_text = $reviewText; assets_after_review = $assetsAfterReview; candidates_after_review = $candidatesAfterReview; lifecycle_text = $lifecycleText; assets_after_promote = $assetsAfterPromote; reenter_text = $reenterText; candidates_after_reenter = $candidatesAfterReenter; reject_text = $rejectText; candidates_after_reject = $candidatesAfterReject; stale_plan_text = $stalePlanText; write_plan_text = $writePlanText; run_plan_text = $runPlanText; run_plan_error_text = $runPlanErrorText; watch_live_status = $watchLiveText; watch_dead_status = $watchDeadText; watch_real_status = $watchRealText; write_closure_text = $writeClosureText; write_route_text = $writeRouteText; negative = @{ order_empty = $negOrderEmpty; template_empty = $negTemplateEmpty; graph_empty = $negGraphEmpty; diff_empty = $negDiffEmpty; batch_empty = $negBatchEmpty; route_empty = $negRouteEmpty; closure_empty = $negClosureEmpty; watch_empty = $negWatchEmpty; read_empty = $negReadEmpty; stale_plan_empty = $negStalePlanEmpty; review_empty = $negReviewEmpty; order_missing = $negOrderMissing; template_missing = $negTemplateMissing; graph_missing = $negGraphMissing; diff_missing = $negDiffMissing; batch_missing = $negBatchMissing; read_missing = $negReadMissing; stale_plan_missing = $negStalePlanMissing; watch_missing = $negWatchMissing }; asset_id_from_list = $assetIdFromList; reflow_import_text = $reflowText; reflow_reimport_text = $reflowReimportText; candidates_after_reflow = $candidatesAfterReflow; desktop_import_text = $desktopText; candidates_after_desktop = $candidatesAfterDesktop; assets_candidate = $assetsCandidate; assets_rejected = $assetsRejected; candidates_after_refresh = $candidatesAfterRefresh; refresh_status_text = $refreshStatusText; assets_canonical = $assetsCanonical; mark_stale_text = $markStaleText; refresh_text = $refreshText; assets_after_mark_stale = $assetsAfterMarkStale; assets_after_refresh = $assetsAfterRefresh; deprecate_text = $deprecateText; assets_after_deprecate = $assetsAfterDeprecate; assets_deprecated = $assetsDeprecated; exec_gate = $execGate; lifecycle_gate = $lifeGate; import_gate = $importGate; reenter_gate = $reenterGate } | ConvertTo-Json -Compress
    $code = 0
} catch {
    Trace ("error: " + $_.Exception.Message)
    @{ ok = $false; error = $_.Exception.Message } | ConvertTo-Json -Compress
    $code = 1
} finally {
    if ($proc -and -not $proc.HasExited) { try { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue } catch {} }
}
exit $code
