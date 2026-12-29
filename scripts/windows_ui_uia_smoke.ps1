#requires -Version 5.1
# NF Studio WinUI real-window UIA smoke - canonical repeatable command (Windows PowerShell 5.1).
#
# What it does (no mocking, real process + real desktop):
#   1. seeds an isolated throwaway data root through the real nf-app-core.exe CLI (journal + IADE doc),
#   2. starts the Release x64 NFStudio.App.exe with child-process-only NFSTUDIO_HOME / NF_CORE_DLL,
#   3. attaches through Windows UI Automation (UIAutomationClient) to the app's real HWND,
#   4. drives one user journey: Home -> My Actions (input + Ctrl+S save) -> Workbench
#      (block edit + Ctrl+S) -> Editor build -> Share export (.md) -> Orders goal proposal,
#   5. verifies accessible names / focus / keyboard shortcuts and reads back bytes on disk,
#   6. writes winui-uia-smoke.json + winui-uia-smoke.log + winui-uia-smoke.summary.md and exits 0
#      only when every check passed.
#
# Usage:
#   powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/windows_ui_uia_smoke.ps1 -OutDir results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs
# Optional: -KeepDataRoot (retain the per-run fixture root for manual inspection), -Exe, -CoreExe, -DataRoot.
# Prerequisites: built Release x64 app (VS2022 MSBuild) + app/core/target/release/nf_app_core.dll,
#                an unlocked interactive desktop session (a real window + foreground SendKeys).
# Exit codes: 0 all checks passed; 1 check/exception failure; 2 missing prerequisite or environment.

[CmdletBinding()]
param(
    [string]$Repo = '',
    [string]$Exe = '',
    [string]$CoreExe = '',
    [string]$OutDir = '',
    [string]$DataRoot = '',
    [int]$WindowWaitSec = 60,
    [int]$ReadyWaitSec = 60,
    [switch]$KeepDataRoot
)

$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName System.Windows.Forms
Add-Type -Namespace Native.WinUiUia -Name User32 -MemberDefinition @'
[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
[DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
[DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint processId);
[DllImport("user32.dll")] public static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool fAttach);
[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
[DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr hWnd);
[DllImport("user32.dll")] public static extern bool IsWindow(IntPtr hWnd);
[DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
[DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetClassName(IntPtr hWnd, System.Text.StringBuilder sb, int nMaxCount);
[DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
'@

$script:clockStart = Get-Date
$script:startedAt = $script:clockStart.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
if (-not $Repo) { $Repo = Split-Path -Parent $PSScriptRoot }
$Repo = (Resolve-Path -LiteralPath $Repo).Path
if (-not $OutDir) { $OutDir = Join-Path $Repo '.nf-logs\winui-uia-smoke' }
if (-not (Test-Path -LiteralPath $OutDir)) { New-Item -ItemType Directory -Path $OutDir -Force | Out-Null }
$OutDir = (Resolve-Path -LiteralPath $OutDir).Path
if (-not $Exe) { $Exe = Join-Path $Repo 'app\windows\src\NFStudio.App\bin\x64\Release\net8.0-windows10.0.19041.0\NFStudio.App.exe' }
if (-not $CoreExe) { $CoreExe = Join-Path $Repo 'app\core\target\release\nf-app-core.exe' }
$CoreDll = Join-Path (Split-Path -Parent $CoreExe) 'nf_app_core.dll'

$script:checks = New-Object System.Collections.ArrayList
$script:failures = New-Object System.Collections.ArrayList
$script:logLines = New-Object System.Collections.ArrayList
$script:artifacts = New-Object System.Collections.ArrayList
$script:evidence = [ordered]@{}
$script:observations = New-Object System.Collections.ArrayList
$script:phase = 'preflight'
$script:exitCode = 2
$script:proc = $null
$script:hwnd = [IntPtr]::Zero
$script:root = $null
$script:dataRootFull = ''
$script:dataRootCreated = $false
$head = ''
$branch = ''
$dirty = @()

function Write-Log([string]$line) {
    [void]$script:logLines.Add($line)
    Write-Output $line
}
function Add-Check([string]$id, [bool]$ok, [string]$detail) {
    $entry = [ordered]@{ id = $id; ok = $ok; detail = $detail; phase = $script:phase; at = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ') }
    [void]$script:checks.Add($entry)
    if (-not $ok) { [void]$script:failures.Add($id) }
    $tag = 'FAIL'
    if ($ok) { $tag = 'PASS' }
    Write-Log ($tag + ': ' + $id + ' :: ' + $detail)
}
function Wait-Until([scriptblock]$probe, [int]$seconds = 30) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ($true) {
        try { $v = & $probe } catch { $v = $null }
        if ($v) { return $v }
        if ((Get-Date) -ge $deadline) { return $null }
        Start-Sleep -Milliseconds 250
    }
}
function Get-ElInfo($el) {
    if ($null -eq $el) { return $null }
    try {
        $c = $el.Current
        $r = $c.BoundingRectangle
        return [ordered]@{
            automationId = [string]$c.AutomationId
            name = [string]$c.Name
            controlType = [string]$c.ControlType.ProgrammaticName
            className = [string]$c.ClassName
            isEnabled = [bool]$c.IsEnabled
            isKeyboardFocusable = [bool]$c.IsKeyboardFocusable
            isOffscreen = [bool]$c.IsOffscreen
            acceleratorKey = [string]$c.AcceleratorKey
            accessKey = [string]$c.AccessKey
            helpText = [string]$c.HelpText
            bounds = [ordered]@{ x = [double]$r.X; y = [double]$r.Y; width = [double]$r.Width; height = [double]$r.Height }
        }
    } catch { return $null }
}
function ById([string]$id) {
    if ($null -eq $script:root) { return $null }
    try {
        $cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::AutomationIdProperty, $id)
        $e = $script:root.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cond)
        if ($null -ne $e) { return $e }
    } catch { }
    try {
        $all = $script:root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
        foreach ($el in $all) { if ([string]$el.Current.AutomationId -eq $id) { return $el } }
    } catch { }
    return $null
}
function WaitId([string]$id, [int]$seconds = 30) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ($true) {
        $e = ById $id
        if ($null -ne $e) { return $e }
        if ((Get-Date) -ge $deadline) { return $null }
        Start-Sleep -Milliseconds 250
    }
}
function Get-AdeNodes {
    $found = New-Object System.Collections.ArrayList
    if ($null -eq $script:root) { return @() }
    try {
        $all = $script:root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
        foreach ($e in $all) {
            try { if ([string]$e.Current.AutomationId -like 'AdeCanvasNode_*') { [void]$found.Add($e) } } catch { }
        }
    } catch { }
    return $found.ToArray()
}
function Wait-AdeNodes([int]$seconds = 15) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ($true) {
        $n = @(Get-AdeNodes)
        if ($n.Count -gt 0) { return $n }
        if ((Get-Date) -ge $deadline) { return @() }
        Start-Sleep -Milliseconds 250
    }
}
function Show-NodePane([string]$id) {
    $radio = WaitId $id 3
    if ($null -ne $radio) {
        try { $radio.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select() } catch { }
        Start-Sleep -Milliseconds 350
    }
}
function NameOf([string]$id) {
    $e = ById $id
    if ($null -eq $e) { return '' }
    try { return [string]$e.Current.Name } catch { return '' }
}
function Invoke-El($el, [string]$label) {
    if ($null -eq $el) { throw ('invoke target missing: ' + $label) }
    try {
        $p = $el.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
        $p.Invoke()
    } catch { throw ('invoke failed (' + $label + '): ' + $_.Exception.Message) }
    Start-Sleep -Milliseconds 350
}
function FindButtons([string]$pattern) {
    $found = New-Object System.Collections.ArrayList
    try {
        $cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
        $all = $script:root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
        foreach ($e in $all) {
            try { if ([string]$e.Current.Name -like $pattern) { [void]$found.Add($e) } } catch { }
        }
    } catch { }
    return $found
}
function FindButton([string]$pattern) {
    $found = FindButtons $pattern
    if ($found.Count -ge 1) { return $found[0] }
    return $null
}
function ToFront {
    try {
        $fg = [Native.WinUiUia.User32]::GetForegroundWindow()
        if ($fg -eq $script:hwnd) { return }
        [uint32]$ft = 0
        [Native.WinUiUia.User32]::GetWindowThreadProcessId($fg, [ref]$ft) | Out-Null
        $me = [Native.WinUiUia.User32]::GetCurrentThreadId()
        [Native.WinUiUia.User32]::AttachThreadInput($ft, $me, $true) | Out-Null
        try {
            [Native.WinUiUia.User32]::ShowWindow($script:hwnd, 9) | Out-Null
            [Native.WinUiUia.User32]::BringWindowToTop($script:hwnd) | Out-Null
            [Native.WinUiUia.User32]::SetForegroundWindow($script:hwnd) | Out-Null
        } finally {
            [Native.WinUiUia.User32]::AttachThreadInput($ft, $me, $false) | Out-Null
        }
    } catch { }
    Start-Sleep -Milliseconds 200
}
function Send-Keys([string]$keys) {
    ToFront
    Start-Sleep -Milliseconds 150
    [System.Windows.Forms.SendKeys]::SendWait($keys)
}
function Focused-Info {
    try {
        $fe = [System.Windows.Automation.AutomationElement]::FocusedElement
        if ($null -eq $fe) { return $null }
        return Get-ElInfo $fe
    } catch { return $null }
}
function Focus-El($el, [string]$id, [int]$seconds = 10) {
    if ($null -eq $el) { return $false }
    try { $el.SetFocus() } catch { }
    $ok = Wait-Until { $f = Focused-Info; $null -ne $f -and $f.automationId -eq $id } $seconds
    return [bool]$ok
}
function Set-Value($el, [string]$value, [string]$label) {
    if ($null -eq $el) { throw ('value target missing: ' + $label) }
    $p = $el.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
    $p.SetValue($value)
}
function Select-FirstListItem($list) {
    if ($null -eq $list) { return $null }
    $item = $list.FindFirst([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::ListItem)))
    if ($null -eq $item) { return $null }
    try { $item.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select() } catch { }
    return $item
}
function Get-Sha256([string]$path) {
    if (-not (Test-Path -LiteralPath $path)) { return '' }
    return (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash
}
function Add-Artifact([string]$kind, [string]$path) {
    if (-not (Test-Path -LiteralPath $path)) { return }
    $fi = Get-Item -LiteralPath $path
    [void]$script:artifacts.Add([ordered]@{ kind = $kind; path = $path; bytes = [long]$fi.Length; sha256 = (Get-Sha256 $path) })
}
function Get-DocText {
    return [IO.File]::ReadAllText((Join-Path $script:dataRootFull 'drafts\doc.json'))
}
function EnsureNavOpen {
    if ($null -ne (ById 'ExpertWorkbenchToggle') -or $null -ne (FindButton '工作台')) { return $true }
    $nt = ById 'NavToggleButton'
    if ($null -eq $nt) { return $false }
    Invoke-El $nt 'NavToggleButton'
    return [bool](Wait-Until { ($null -ne (ById 'ExpertWorkbenchToggle')) -or ($null -ne (FindButton '工作台')) } 10)
}
function OpenExpert {
    if (-not (EnsureNavOpen)) { return $false }
    $tog = WaitId 'ExpertWorkbenchToggle' 10
    if ($null -eq $tog) { return $false }
    Invoke-El $tog 'ExpertWorkbenchToggle'
    return [bool](Wait-Until { $null -ne (ById 'MyActionsNav') } 10)
}
function Invoke-Core([string]$op, [hashtable]$req) {
    $json = $req | ConvertTo-Json -Depth 16 -Compress
    $out = $json | & $CoreExe $op --in -
    if ($LASTEXITCODE -ne 0) { throw ('core ' + $op + ' exit ' + $LASTEXITCODE) }
    $env2 = ($out -join [Environment]::NewLine) | ConvertFrom-Json
    if (-not $env2.ok) { throw ('core op failed: ' + $op + ' ' + $env2.error.code + ' ' + $env2.error.message) }
    return $env2.result
}

try {
    $script:phase = 'preflight'
    Write-Log ('== NF Studio WinUI/UIA smoke == ' + $script:startedAt)
    if (-not (Test-Path -LiteralPath $Exe)) { throw ('missing Release app exe: ' + $Exe) }
    if (-not (Test-Path -LiteralPath $CoreExe)) { throw ('missing core exe: ' + $CoreExe) }
    if (-not (Test-Path -LiteralPath $CoreDll)) { throw ('missing core dll: ' + $CoreDll) }

    try { $head = (& git -C $Repo rev-parse HEAD 2>$null | Out-String).Trim() } catch { }
    try { $branch = (& git -C $Repo rev-parse --abbrev-ref HEAD 2>$null | Out-String).Trim() } catch { }
    try { $dirty = @(& git -C $Repo status --porcelain -- app/windows/src app/windows/tests app/tests scripts .github/workflows 2>$null) } catch { }
    Write-Log ('repo HEAD ' + $head + ' dirty paths ' + $dirty.Count)

    if (-not $DataRoot) {
        $runId = (Get-Date).ToString('yyyyMMdd-HHmmss') + '-' + $PID
        $DataRoot = Join-Path $Repo ('.nf-logs\winui-uia-runs\' + $runId)
    }
    $script:dataRootFull = [IO.Path]::GetFullPath($DataRoot)
    if (Test-Path -LiteralPath $script:dataRootFull) { throw ('DataRoot already exists; refusing to reuse a non-empty fixture root: ' + $script:dataRootFull) }
    New-Item -ItemType Directory -Path $script:dataRootFull -Force | Out-Null
    $script:dataRootCreated = $true
    Write-Log ('dataRoot ' + $script:dataRootFull)

    $nl = [Environment]::NewLine
    $docJson = '{"blocks":[{"id":"b_01","text":"Old paragraph one."},{"id":"b_02","text":"Old paragraph two."}],"schema":"nf-ai-doc/1","slots":[{"id":"SLT-01","text":"Old slot one."},{"id":"SLT-02","text":"Old slot two."}],"suggestions":[],"title":"V6-47 working document"}'
    New-Item -ItemType Directory -Path (Join-Path $script:dataRootFull 'drafts') -Force | Out-Null
    [IO.File]::WriteAllText((Join-Path $script:dataRootFull 'drafts\doc.json'), $docJson, (New-Object Text.UTF8Encoding($false)))
    $preview = Invoke-Core 'action-preview' @{ root = $script:dataRootFull; kind = 'slot-edit'; target = 'drafts/doc.json'; args = @{ slot = 'SLT-01'; text = 'New slot one (uia).' }; actor = @{ agent = 'agent:uia'; model = 'model-a'; provider = 'acme' }; at = '2026-12-26T10:00:00+08:00'; by = 'uia-harness' }
    $applied = Invoke-Core 'action-apply' @{ root = $script:dataRootFull; action_id = $preview.action_id; confirm = $true; by = 'uia-harness'; at = '2026-12-26T10:01:00+08:00' }
    $seedText = '# UIA Doc' + $nl + $nl + 'First paragraph for Ctrl+S test.' + $nl + $nl + 'Second paragraph.' + $nl
    $iade = Invoke-Core 'iade-import-text' @{ home = $script:dataRootFull; name = 'uia-doc.md'; text = $seedText; created_at = '2026-12-26T10:02:00+08:00' }
    $blockId = [string]$iade.blocks[0].id
    $seedOrdersDir = Join-Path $script:dataRootFull 'orders'
    New-Item -ItemType Directory -Path $seedOrdersDir -Force | Out-Null
    $seedOrderPath = Join-Path $seedOrdersDir 'basic.json'
    Copy-Item -LiteralPath (Join-Path $Repo 'app\fixtures\schema\valid\nf-production-order\with-combo-workbench.json') -Destination $seedOrderPath
    $seedSettings = @{ HomeOnboardingDone = $true; RecentPages = @('OrderDetailPage'); RecentOrderPath = $seedOrderPath } | ConvertTo-Json -Compress
    [IO.File]::WriteAllText((Join-Path $script:dataRootFull 'settings.json'), $seedSettings, (New-Object Text.UTF8Encoding($false)))
    $script:evidence['seed'] = [ordered]@{
        action_id = [string]$preview.action_id
        action_kind = [string]$applied.kind
        action_target = [string]$applied.target.path
        action_status = [string]$applied.status
        action_seq = $applied.seq
        iade_block_id = $blockId
        iade_block_count = @($iade.blocks).Count
    }
    Write-Log ('seeded action ' + $preview.action_id + '; iade block ' + $blockId)

    $script:phase = 'launch'
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $Exe
    $psi.UseShellExecute = $false
    $psi.WorkingDirectory = Split-Path -Parent $Exe
    $psi.EnvironmentVariables['NFSTUDIO_HOME'] = $script:dataRootFull
    $psi.EnvironmentVariables['NF_CORE_DLL'] = $CoreDll
    $proc = [System.Diagnostics.Process]::Start($psi)
    if ($null -eq $proc) { throw 'Process.Start returned null' }
    $script:proc = $proc
    $hwnd = [IntPtr]::Zero
    $deadline = (Get-Date).AddSeconds($WindowWaitSec)
    while ((Get-Date) -lt $deadline) {
        $proc.Refresh()
        if ($proc.HasExited) { break }
        if ($proc.MainWindowHandle -ne [IntPtr]::Zero) { $hwnd = $proc.MainWindowHandle; break }
        Start-Sleep -Milliseconds 400
    }
    $script:hwnd = $hwnd
    Add-Check 'launch.process_alive' (-not $proc.HasExited) ('pid=' + $proc.Id + '; hasExited=' + $proc.HasExited)
    Add-Check 'window.hwnd_created' ($hwnd -ne [IntPtr]::Zero) ('hwnd=' + $hwnd + '; childMainWindowTitle=' + $proc.MainWindowTitle)
    if ($hwnd -eq [IntPtr]::Zero) { throw 'NFStudio.App.exe did not present a top-level window' }

    $isWindow = [Native.WinUiUia.User32]::IsWindow($hwnd)
    $visible = [Native.WinUiUia.User32]::IsWindowVisible($hwnd)
    [uint32]$ownerPid = 0
    [Native.WinUiUia.User32]::GetWindowThreadProcessId($hwnd, [ref]$ownerPid) | Out-Null
    $sbClass = New-Object System.Text.StringBuilder 256
    [Native.WinUiUia.User32]::GetClassName($hwnd, $sbClass, $sbClass.Capacity) | Out-Null
    $className = $sbClass.ToString()
    $script:root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
    $rootInfo = Get-ElInfo $script:root
    $title = ''
    try { $title = [string]$script:root.Current.Name } catch { }
    Write-Log ('window: hwnd=' + $hwnd + ' class=' + $className + ' title=' + $title + ' ownerPid=' + $ownerPid + ' visible=' + $visible)
    Add-Check 'window.real_win32_window' ([bool]$isWindow -and [bool]$visible -and ($ownerPid -eq [uint32]$proc.Id) -and ($className.Length -gt 0)) ('IsWindow=' + $isWindow + '; IsWindowVisible=' + $visible + '; ownerPid=' + $ownerPid + '; class=' + $className)
    Add-Check 'window.title' ($title -eq 'NF Studio' -or $title -like 'NF Studio · *') ('uiaRootName=' + $title + '; processMainWindowTitle=' + $proc.MainWindowTitle)
    $bw = 0.0
    $bh = 0.0
    if ($null -ne $rootInfo) { $bw = $rootInfo.bounds.width; $bh = $rootInfo.bounds.height }
    Add-Check 'window.uia_root' ($null -ne $rootInfo -and $bw -gt 200 -and $bh -gt 200 -and -not $rootInfo.isOffscreen) ('controlType=' + $rootInfo.controlType + '; bounds=' + $bw + 'x' + $bh + '; offscreen=' + $rootInfo.isOffscreen)
    $script:evidence['process'] = [ordered]@{ pid = $proc.Id; exe = $Exe; mainWindowTitle = $proc.MainWindowTitle; sessionId = $proc.SessionId }
    $script:evidence['window'] = [ordered]@{ hwnd = [string]$hwnd; win32Class = $className; ownerPid = $ownerPid; isWindow = [bool]$isWindow; isVisible = [bool]$visible; uiaRoot = $rootInfo }

    $script:phase = 'a11y-initial'
    $ast = WaitId 'ActionStatusText' $ReadyWaitSec
    Add-Check 'shell.ready' ($null -ne $ast) 'ActionStatusText present in the UIA tree'
    if ($null -eq $ast) { throw 'shell never became ready' }
    $shellContext = NameOf 'ShellContextText'
    Add-Check 'a11y.shell_context_home' ($shellContext -like '主页*' -or $shellContext -like 'Home*') ('ShellContextText=' + $shellContext)
    $undoInfo = Get-ElInfo (ById 'UndoLink')
    $redoInfo = Get-ElInfo (ById 'RedoLink')
    $navInfo = Get-ElInfo (ById 'NavToggleButton')
    $helpInfo = Get-ElInfo (ById 'HelpLink')
    Add-Check 'a11y.undo_name_has_shortcut' ($null -ne $undoInfo -and $undoInfo.name -like '*Ctrl+Z*') ('name=' + $undoInfo.name + '; controlType=' + $undoInfo.controlType)
    Add-Check 'a11y.redo_name_has_shortcut' ($null -ne $redoInfo -and $redoInfo.name -like '*Ctrl+Y*') ('name=' + $redoInfo.name + '; controlType=' + $redoInfo.controlType)
    Add-Check 'a11y.nav_toggle_name_has_shortcut' ($null -ne $navInfo -and $navInfo.name -like '*Ctrl+B*') ('name=' + $navInfo.name + '; controlType=' + $navInfo.controlType)
    Add-Check 'a11y.help_link_has_name' ($null -ne $helpInfo -and $helpInfo.name.Length -gt 0 -and $helpInfo.name -notmatch '^(help|home|UxCode)\.') ('name=' + $helpInfo.name + '; controlType=' + $helpInfo.controlType)
    if ($null -ne $helpInfo -and $helpInfo.name -match '^help\.') {
        [void]$script:observations.Add('HelpLink accessible name is the raw resource key "' + $helpInfo.name + '" (not localized user text) at startup; recorded by UIA, not counted as a journey check failure.')
    }
    $rawKeyNames = @()
    try {
        $allElements = $script:root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
        foreach ($ae in $allElements) { try { $nm = [string]$ae.Current.Name; if ($nm -match '^(home|help|UxCode)[._]') { $rawKeyNames += $nm } } catch { } }
    } catch { }
    $rawKeyNames = @($rawKeyNames | Select-Object -Unique)
    Add-Check 'a11y.no_raw_home_help_resource_names' ($rawKeyNames.Count -eq 0) ('raw=' + ($rawKeyNames -join ' | '))
    $moreEl = ById 'HomeMoreExpander'
    $moreState = ''
    if ($null -ne $moreEl) { try { $moreState = $moreEl.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern).Current.ExpandCollapseState.ToString() } catch { } }
    Add-Check 'home.more_help_sample_collapsed_initially' ($null -ne $moreEl -and $moreState -eq 'Collapsed') ('state=' + $moreState + '; controlType=' + (Get-ElInfo $moreEl).controlType)
    if ($null -ne $moreEl -and $moreState -eq 'Collapsed') {
        $moreEl.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern).Expand()
        $expanded = Wait-Until { $e = ById 'HomeMoreExpander'; if ($null -eq $e) { return $false }; return $e.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern).Current.ExpandCollapseState.ToString() -eq 'Expanded' } 5
        Add-Check 'home.more_help_sample_expands' ($null -ne $expanded) ('expanded=' + [bool]$expanded)
        $moreEl.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern).Collapse()
        $collapsedAgain = Wait-Until { $e = ById 'HomeMoreExpander'; if ($null -eq $e) { return $false }; return $e.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern).Current.ExpandCollapseState.ToString() -eq 'Collapsed' } 5
        Add-Check 'home.more_help_sample_collapses_again' ($null -ne $collapsedAgain) ('collapsed=' + [bool]$collapsedAgain)
    }
    $initialFocus = Focused-Info
    $script:evidence['a11y'] = [ordered]@{}
    $script:evidence['a11y']['initial'] = [ordered]@{
        window = $rootInfo
        ShellContextText = [ordered]@{ name = $shellContext }
        UndoLink = $undoInfo
        RedoLink = $redoInfo
        NavToggleButton = $navInfo
        HelpLink = $helpInfo
        ActionStatusText = Get-ElInfo $ast
        focusedAtStartup = $initialFocus
    }

    $script:phase = 'shell-undo-redo'
    $ready = Wait-Until { (NameOf 'ActionStatusText') -like '可撤销*' } 30
    Add-Check 'shortcut.undo_hint_visible' ($null -ne $ready) ('ActionStatusText=' + (NameOf 'ActionStatusText'))
    $hint = NameOf 'ActionStatusText'
    Add-Check 'shortcut.undo_hint_names_kind_target' ($hint -like '*编辑槽位*' -and $hint -like '*drafts/doc.json*') ('ActionStatusText=' + $hint)
    $u1 = ById 'UndoLink'
    $r1 = ById 'RedoLink'
    Add-Check 'shortcut.undo_initial_enabled' ($u1.Current.IsEnabled -and -not $r1.Current.IsEnabled) ('undo=' + $u1.Current.IsEnabled + '; redo=' + $r1.Current.IsEnabled)
    $script:evidence['shortcuts'] = [ordered]@{}
    if ($null -ne $initialFocus -and $initialFocus.controlType -eq 'ControlType.Edit') {
        # Home puts keyboard focus in the path TextBox: Ctrl+Z there is the control's own text undo, by design.
        Send-Keys '^z'
        Start-Sleep -Milliseconds 900
        Add-Check 'shortcut.ctrl_z_with_text_focus_at_home_does_not_undo_shell' (((Get-DocText) -like '*New slot one (uia)*') -and ((NameOf 'ActionStatusText') -like '可撤销*')) ('focused=' + $initialFocus.automationId + '; ActionStatusText=' + (NameOf 'ActionStatusText'))
    }
    # Move keyboard focus to the real Undo button (a non-text control), then exercise the shell accelerator.
    [void](Focus-El (ById 'UndoLink') 'UndoLink' 10)
    $fu = Focused-Info
    Add-Check 'focus.undo_link' ($null -ne $fu -and $fu.automationId -eq 'UndoLink') ('FocusedElement=' + $fu.automationId + '; name=' + $fu.name)
    Send-Keys '^z'
    $undone = Wait-Until { (NameOf 'ActionStatusText') -like '已撤销*' } 20
    Add-Check 'shortcut.ctrl_z_status' ($null -ne $undone) ('ActionStatusText=' + (NameOf 'ActionStatusText'))
    $afterUndo = Get-DocText
    Add-Check 'shortcut.ctrl_z_reverted_target_bytes' (($afterUndo -like '*Old slot one*') -and ($afterUndo -notlike '*New slot one*')) 'drafts/doc.json read back after Ctrl+Z'
    $u2 = ById 'UndoLink'
    $r2 = ById 'RedoLink'
    Add-Check 'shortcut.after_undo_button_state' ((-not $u2.Current.IsEnabled) -and $r2.Current.IsEnabled) ('undo=' + $u2.Current.IsEnabled + '; redo=' + $r2.Current.IsEnabled)
    $script:evidence['shortcuts']['afterUndo'] = [ordered]@{ status = (NameOf 'ActionStatusText'); docHasOldSlot = ($afterUndo -like '*Old slot one*') }
    Send-Keys '^y'
    $redone = Wait-Until { (NameOf 'ActionStatusText') -like '已重做*' } 20
    Add-Check 'shortcut.ctrl_y_status' ($null -ne $redone) ('ActionStatusText=' + (NameOf 'ActionStatusText'))
    $afterRedo = Get-DocText
    Add-Check 'shortcut.ctrl_y_reapplied_target_bytes' ($afterRedo -like '*New slot one (uia)*') 'drafts/doc.json read back after Ctrl+Y'
    $u3 = ById 'UndoLink'
    $r3 = ById 'RedoLink'
    Add-Check 'shortcut.after_redo_button_state' ($u3.Current.IsEnabled -and -not $r3.Current.IsEnabled) ('undo=' + $u3.Current.IsEnabled + '; redo=' + $r3.Current.IsEnabled)
    Send-Keys '^z'
    [void](Wait-Until { (NameOf 'ActionStatusText') -like '已撤销*' -and (ById 'RedoLink').Current.IsEnabled } 20)
    Start-Sleep -Milliseconds 120
    Send-Keys '^+z'
    $shiftRedone = Wait-Until { (NameOf 'ActionStatusText') -like '已重做*' } 20
    Add-Check 'shortcut.ctrl_shift_z_redoes' ($null -ne $shiftRedone -and ((Get-DocText) -like '*New slot one (uia)*')) ('ActionStatusText=' + (NameOf 'ActionStatusText'))
    $script:evidence['shortcuts']['final'] = [ordered]@{ status = (NameOf 'ActionStatusText'); ctrlShiftZ = ($null -ne $shiftRedone) }

    $script:phase = 'home-recent-order'
    $homeContinue = ById 'HomeContinueButton'
    $homeContinueInfo = Get-ElInfo $homeContinue
    Add-Check 'home.continue_recent_order_names_title' ($null -ne $homeContinue -and $homeContinueInfo.name -like '*来源链示例*') ('name=' + $homeContinueInfo.name)
    if ($null -ne $homeContinue) { Invoke-El $homeContinue 'Home Continue' }
    $homeContinueLoaded = Wait-Until { $ctx = NameOf 'ShellContextText'; $title = NameOf 'TitleText'; return (($ctx -eq '生产单详情' -or $ctx -like 'Order Detail*') -and $title -like '*来源链示例*') } 20
    Add-Check 'home.continue_recent_order_loaded_same_order' ($null -ne $homeContinueLoaded) ('ShellContextText=' + (NameOf 'ShellContextText') + '; TitleText=' + (NameOf 'TitleText'))

    $script:phase = 'journey-myactions'
    $expertOpened = OpenExpert
    Add-Check 'nav.expert_workbench_opens' $expertOpened 'ExpertWorkbenchToggle opened the expert navigation overlay'
    if (-not $expertOpened) { throw 'expert workbench did not open' }
    $ma = WaitId 'MyActionsNav' 15
    if ($null -eq $ma) { throw 'MyActionsNav missing after opening expert workbench' }
    $maInfo = Get-ElInfo $ma
    Add-Check 'a11y.myactions_nav_name' ($null -ne $maInfo -and $maInfo.name.Length -gt 0) ('name=' + $maInfo.name + '; controlType=' + $maInfo.controlType)
    Invoke-El $ma 'MyActionsNav'
    $spec = WaitId 'SpecBox' 30
    if ($null -eq $spec) { throw 'MyActionsPage did not load (SpecBox missing)' }
    $ctx = NameOf 'ShellContextText'
    Add-Check 'nav.page_switched_to_my_actions' ($ctx -like '我的动作*' -or $ctx -like 'My Actions*') ('ShellContextText=' + $ctx)
    $specInfo = Get-ElInfo $spec
    Add-Check 'a11y.specbox_name' ($null -ne $specInfo -and $specInfo.name.Length -gt 0) ('name=' + $specInfo.name + '; controlType=' + $specInfo.controlType)
    $specJson = [IO.File]::ReadAllText((Join-Path $Repo 'app\fixtures\my-action\read-proof.json'))
    Set-Value $spec $specJson 'SpecBox'
    $dirtyState = Wait-Until { (NameOf 'ShellSaveText') -eq '未保存的修改' } 15
    Add-Check 'input.myactions_dirty_state' ($null -ne $dirtyState) ('ShellSaveText=' + (NameOf 'ShellSaveText'))
    $reason = WaitId 'ReasonBox' 10
    Set-Value $reason 'uia ctrl-s save' 'ReasonBox'
    $chk = WaitId 'ConfirmCheck' 10
    $tp = $chk.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern)
    $tp.Toggle()
    $toggled = Wait-Until { $c = ById 'ConfirmCheck'; if ($null -eq $c) { return $false }; $tt = $c.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern); return ($tt.Current.ToggleState.ToString() -eq 'On') } 5
    Add-Check 'input.confirm_check_toggled' ($null -ne $toggled) 'ConfirmCheck ToggleState=On'
    $focusSpec = Focus-El $spec 'SpecBox' 10
    $focused1 = Focused-Info
    Add-Check 'focus.specbox' $focusSpec ('FocusedElement=' + $focused1.automationId + '; name=' + $focused1.name)
    Send-Keys '^z'
    Start-Sleep -Milliseconds 900
    Add-Check 'shortcut.ctrl_z_in_textbox_does_not_undo_shell' (((Get-DocText) -like '*New slot one (uia)*') -and ((NameOf 'ActionStatusText') -like '可撤销*')) ('doc unchanged; ActionStatusText=' + (NameOf 'ActionStatusText'))
    $spec = WaitId 'SpecBox' 5
    Set-Value $spec $specJson 'SpecBox'
    Start-Sleep -Milliseconds 400
    [void](Focus-El $spec 'SpecBox' 10)
    Send-Keys '^s'
    $savedMa = Wait-Until { (NameOf 'ShellSaveText') -like '已保存：read-proof*' } 20
    Add-Check 'shortcut.ctrl_s_myactions_saved' ($null -ne $savedMa) ('ShellSaveText=' + (NameOf 'ShellSaveText'))
    $resultName = NameOf 'ResultText'
    Add-Check 'shortcut.ctrl_s_myactions_ran_save_op' ($resultName -match 'my-action save .*read-proof') ('ResultText=' + $resultName)
    Add-Check 'shortcut.ctrl_s_myactions_shell_state' ((NameOf 'ShellSaveText') -eq '已保存：read-proof') ('ShellSaveText=' + (NameOf 'ShellSaveText'))
    $maDir = Join-Path $script:dataRootFull 'my-actions\actions'
    $maFiles = @(Get-ChildItem -LiteralPath $maDir -File -ErrorAction SilentlyContinue)
    $maNames = @($maFiles | ForEach-Object { $_.Name }) -join ', '
    Add-Check 'input.myactions_wrote_action_file' ($maFiles.Count -eq 1) ('files=' + $maFiles.Count + ' [' + $maNames + ']')
    foreach ($mf in $maFiles) { Add-Artifact 'my-actions-action-json' $mf.FullName }
    $script:evidence['a11y']['myActions'] = [ordered]@{ SpecBox = $specInfo; MyActionsNav = $maInfo; ResultText = Get-ElInfo (ById 'ResultText') }

    $script:phase = 'journey-workbench'
    if (-not (EnsureNavOpen)) { throw 'navigation did not open after MyActions' }
    $wbBtn = Wait-Until { FindButton '工作台' } 10
    if ($null -eq $wbBtn) { throw 'workbench nav button missing' }
    Invoke-El $wbBtn 'nav workbench'
    $dl = WaitId 'DocList' 30
    if ($null -eq $dl) { throw 'Workbench DocList missing' }
    $dlInfo = Get-ElInfo $dl
    Start-Sleep -Milliseconds 700
    Add-Check 'nav.page_switched_to_workbench' ((NameOf 'ShellContextText') -like '工作台*' -or (NameOf 'ShellContextText') -like 'Workbench*') ('ShellContextText=' + (NameOf 'ShellContextText'))
    $saveCleared = Wait-Until { $n = NameOf 'ShellSaveText'; return ($n -eq '') } 10
    Add-Check 'nav.stale_shell_save_cleared' ($null -ne $saveCleared) ('ShellSaveText=' + (NameOf 'ShellSaveText'))
    Add-Check 'a11y.workbench_list_names' ($null -ne $dlInfo -and $dlInfo.name.Length -gt 0) ('DocList name=' + $dlInfo.name)
    $clearSearchInfo = Get-ElInfo (ById 'ClearSearchButton')
    Add-Check 'a11y.workbench_clear_search_name' ($null -ne $clearSearchInfo -and $clearSearchInfo.name -eq '清空当前搜索词和结果') ('name=' + $(if ($null -eq $clearSearchInfo) { '' } else { $clearSearchInfo.name }))
    $clearHistoryInfo = Get-ElInfo (ById 'ClearHistoryButton')
    Add-Check 'a11y.workbench_clear_history_name' ($null -ne $clearHistoryInfo -and $clearHistoryInfo.name -eq '清空全部搜索历史') ('name=' + $(if ($null -eq $clearHistoryInfo) { '' } else { $clearHistoryInfo.name }))
    $deleteHistoryInfo = Get-ElInfo (ById 'DeleteHistoryButton')
    Add-Check 'a11y.workbench_delete_history_name' ($null -ne $deleteHistoryInfo -and $deleteHistoryInfo.name -eq '删除选中的一条搜索历史') ('name=' + $(if ($null -eq $deleteHistoryInfo) { '' } else { $deleteHistoryInfo.name }))
    $editStructureButton = FindButton '编辑当前结构模块'
    Add-Check 'a11y.workbench_edit_structure_button_name' ($null -ne $editStructureButton) ('found=' + ($null -ne $editStructureButton))
    $editFormalButton = FindButton '编辑当前正式模块'
    Add-Check 'a11y.workbench_edit_formal_button_name' ($null -ne $editFormalButton) ('found=' + ($null -ne $editFormalButton))
    $handoffStructureButton = FindButton '把当前结构模块交给 Agent'
    Add-Check 'a11y.workbench_handoff_structure_button_name' ($null -ne $handoffStructureButton) ('found=' + ($null -ne $handoffStructureButton))
    $handoffFormalButton = FindButton '把当前正式模块交给 Agent'
    Add-Check 'a11y.workbench_handoff_formal_button_name' ($null -ne $handoffFormalButton) ('found=' + ($null -ne $handoffFormalButton))
    $floatLeftButton = FindButton '浮出左侧面板'
    Add-Check 'a11y.workbench_float_left_button_name' ($null -ne $floatLeftButton) ('found=' + ($null -ne $floatLeftButton))
    $floatCenterButton = FindButton '浮出中间面板'
    Add-Check 'a11y.workbench_float_center_button_name' ($null -ne $floatCenterButton) ('found=' + ($null -ne $floatCenterButton))
    $floatRightButton = FindButton '浮出右侧面板'
    Add-Check 'a11y.workbench_float_right_button_name' ($null -ne $floatRightButton) ('found=' + ($null -ne $floatRightButton))
    $collapseLeftButton = FindButton '收起左侧面板'
    Add-Check 'a11y.workbench_collapse_left_button_name' ($null -ne $collapseLeftButton) ('found=' + ($null -ne $collapseLeftButton))
    $collapseRightButton = FindButton '收起右侧面板'
    Add-Check 'a11y.workbench_collapse_right_button_name' ($null -ne $collapseRightButton) ('found=' + ($null -ne $collapseRightButton))
    [void](Select-FirstListItem $dl)
    Start-Sleep -Milliseconds 900
    $bl = WaitId 'BlockList' 15
    if ($null -eq $bl) { throw 'Workbench BlockList missing after selecting a doc' }
    $blInfo = Get-ElInfo $bl
    Add-Check 'a11y.workbench_blocklist_name' ($null -ne $blInfo -and $blInfo.name.Length -gt 0) ('BlockList name=' + $blInfo.name)
    [void](Select-FirstListItem $bl)
    Start-Sleep -Milliseconds 900
    $bt = WaitId 'BlockText' 15
    if ($null -eq $bt) { throw 'Workbench BlockText missing after selecting a block' }
    $btInfo = Get-ElInfo $bt
    Add-Check 'a11y.block_text_name' ($null -ne $btInfo -and $btInfo.name.Length -gt 0) ('BlockText name=' + $btInfo.name)
    Set-Value $bt 'Updated by real Ctrl+S UIA.' 'BlockText'
    $focusBlock = Focus-El $bt 'BlockText' 10
    $fb = Focused-Info
    Add-Check 'focus.block_text' $focusBlock ('FocusedElement=' + $fb.automationId + '; name=' + $fb.name)
    Send-Keys '^s'
    $wbSaved = Wait-Until { (NameOf 'ShellSaveText') -like '已保存*' } 20
    Add-Check 'shortcut.ctrl_s_workbench_saved' ($null -ne $wbSaved) ('ShellSaveText=' + (NameOf 'ShellSaveText'))
    Add-Check 'shortcut.ctrl_s_workbench_saved_block' ((NameOf 'ShellSaveText') -eq ('已保存：' + $blockId)) ('expected=已保存：' + $blockId + '; actual=' + (NameOf 'ShellSaveText'))
    $blockFiles = @(Get-ChildItem -LiteralPath (Join-Path $script:dataRootFull 'iade\blocks') -File -ErrorAction SilentlyContinue)
    $blockTextOnDisk = ''
    if ($blockFiles.Count -ge 1) { $blockTextOnDisk = [IO.File]::ReadAllText($blockFiles[0].FullName) }
    Add-Check 'workbench.block_updated_on_disk' ($blockTextOnDisk -like '*Updated by real Ctrl+S UIA*') ('blockFile=' + $blockFiles[0].Name)
    Add-Check 'workbench.status_line_visible' ((NameOf 'LeftStatus').Length -gt 0) ('LeftStatus=' + (NameOf 'LeftStatus'))
    $themeButtonInfo = Get-ElInfo (ById 'ThemeButton')
    Add-Check 'a11y.workbench_theme_button_name' ($null -ne $themeButtonInfo -and $themeButtonInfo.name -like '切换工作台主题（当前：*') ('name=' + $(if ($null -eq $themeButtonInfo) { '' } else { $themeButtonInfo.name }))
    Invoke-El (ById 'ThemeButton') 'ThemeButton'
    $themeDark = [bool](Wait-Until { return (NameOf 'ThemeButton') -like '*当前：深色*' } 5)
    Add-Check 'workbench.theme_toggle_updates_name_dark' $themeDark ('name=' + (NameOf 'ThemeButton'))
    Invoke-El (ById 'ThemeButton') 'ThemeButton'
    $themeLight = [bool](Wait-Until { return (NameOf 'ThemeButton') -like '*当前：浅色*' } 5)
    Add-Check 'workbench.theme_toggle_restores_light' $themeLight ('name=' + (NameOf 'ThemeButton'))
    $nodeOpenButton = WaitId 'NodeOpen' 10
    $nodeOpenInfo = Get-ElInfo $nodeOpenButton
    Add-Check 'a11y.node_open_named' ($null -ne $nodeOpenInfo -and $nodeOpenInfo.name -eq '自由节点') ('name=' + $(if ($null -eq $nodeOpenInfo) { '' } else { $nodeOpenInfo.name }))
    Add-Check 'a11y.node_open_help' ($null -ne $nodeOpenInfo -and $nodeOpenInfo.helpText -like '*列表、画布和详情*') ('help=' + $(if ($null -eq $nodeOpenInfo) { '' } else { $nodeOpenInfo.helpText }))
    if ($null -ne $nodeOpenButton) { Invoke-El $nodeOpenButton 'NodeOpen' }
    $adeCanvasInfo = Get-ElInfo (WaitId 'AdeGraphCanvas' 10)
    $nodeReturnInfo = Get-ElInfo (WaitId 'NodeReturn' 5)
    Add-Check 'a11y.node_return_named' ($null -ne $nodeReturnInfo -and $nodeReturnInfo.name -eq '返回正文') ('name=' + $(if ($null -eq $nodeReturnInfo) { '' } else { $nodeReturnInfo.name }))
    $nodeMoveInfo = Get-ElInfo (WaitId 'NodeMove' 5)
    Add-Check 'a11y.node_move_named' ($null -ne $nodeMoveInfo -and $nodeMoveInfo.name -eq '移动此卡') ('name=' + $(if ($null -eq $nodeMoveInfo) { '' } else { $nodeMoveInfo.name }))
    Add-Check 'a11y.node_move_help' ($null -ne $nodeMoveInfo -and $nodeMoveInfo.helpText -like '*F2*方向键*Enter*放置*') ('help=' + $(if ($null -eq $nodeMoveInfo) { '' } else { $nodeMoveInfo.helpText }))
    $nodeArrangeInfo = Get-ElInfo (WaitId 'NodeArrange' 5)
    Add-Check 'a11y.node_arrange_named' ($null -ne $nodeArrangeInfo -and $nodeArrangeInfo.name -eq '整理本图') ('name=' + $(if ($null -eq $nodeArrangeInfo) { '' } else { $nodeArrangeInfo.name }))
    Add-Check 'a11y.node_arrange_help' ($null -ne $nodeArrangeInfo -and $nodeArrangeInfo.helpText -like '*自动布局*可撤销*') ('help=' + $(if ($null -eq $nodeArrangeInfo) { '' } else { $nodeArrangeInfo.helpText }))
    Add-Check 'a11y.ade_canvas_named' ($null -ne $adeCanvasInfo -and $adeCanvasInfo.name.Length -gt 0) ('name=' + $(if ($null -eq $adeCanvasInfo) { '' } else { $adeCanvasInfo.name }))
    $adeSnap = WaitId 'AdeSnapToggle' 10
    $adeSnapInfo = Get-ElInfo $adeSnap
    Add-Check 'a11y.ade_snap_toggle_named' ($null -ne $adeSnapInfo -and $adeSnapInfo.name.Length -gt 0) ('name=' + $(if ($null -eq $adeSnapInfo) { '' } else { $adeSnapInfo.name }))
    $adeNodesNow = @(Wait-AdeNodes 15)
    $adeNode0 = if ($adeNodesNow.Count -gt 0) { $adeNodesNow[0] } else { $null }
    $adeNode0Id = if ($null -ne $adeNode0) { [string]$adeNode0.Current.AutomationId } else { '' }
    $adeNode0Info = Get-ElInfo $adeNode0
    Add-Check 'a11y.ade_canvas_node_help' ($null -ne $adeNode0Info -and $adeNode0Info.name.Length -gt 0 -and $adeNode0Info.helpText.Length -gt 0) ('name=' + $(if ($null -eq $adeNode0Info) { '' } else { $adeNode0Info.name }) + '; help=' + $(if ($null -eq $adeNode0Info) { '' } else { $adeNode0Info.helpText }))
    $adeNodeCount = @(Get-AdeNodes).Count
    Add-Check 'a11y.ade_canvas_node_count' ($adeNodeCount -ge 1) ('AdeCanvasNode_N count=' + $adeNodeCount)
    Show-NodePane 'NodeShowList'
    $nodeShowListInfo = Get-ElInfo (WaitId 'NodeShowList' 5)
    Add-Check 'a11y.node_show_list_named' ($null -ne $nodeShowListInfo -and $nodeShowListInfo.name -eq '列表') ('name=' + $(if ($null -eq $nodeShowListInfo) { '' } else { $nodeShowListInfo.name }))
    Add-Check 'a11y.node_show_list_help' ($null -ne $nodeShowListInfo -and $nodeShowListInfo.helpText -like '*搜索*筛选*选择节点*') ('help=' + $(if ($null -eq $nodeShowListInfo) { '' } else { $nodeShowListInfo.helpText }))
    $adeListEl = WaitId 'AdeGraphList' 10
    $adeListItems = $null
    if ($null -ne $adeListEl) { $adeListItems = $adeListEl.FindAll([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::ListItem))) }
    $adeListItem = $null
    if ($null -ne $adeListItems -and $adeListItems.Count -gt 0) { $adeListItem = $adeListItems[0] }
    $adeListItemName = if ($null -eq $adeListItem) { '' } else { [string]$adeListItem.Current.Name }
    $adeListItemHelp = if ($null -eq $adeListItem) { '' } else { try { [string]$adeListItem.Current.HelpText } catch { '' } }
    Add-Check 'a11y.ade_list_item_depth_relation_text' ($adeListItemName -match '层级' -and $adeListItemHelp -match '关系：') ('name=' + $adeListItemName + '; help=' + $adeListItemHelp)
    if ($null -ne $adeListItems -and $adeListItems.Count -gt 0) { try { $adeListItems[0].GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select() } catch { } }
    Start-Sleep -Milliseconds 300
    Show-NodePane 'NodeShowMap'
    $adeSelectedCount = 0
    foreach ($adeNodeEl in @(Get-AdeNodes)) { try { if ([string]$adeNodeEl.Current.ItemStatus -eq '已选中') { $adeSelectedCount++ } } catch { } }
    Add-Check 'a11y.ade_canvas_selected_status' ($adeSelectedCount -eq 1) ('selected AdeCanvasNode_N count=' + $adeSelectedCount)
    $adeSelectedBeforeId = ''
    foreach ($adeNodeEl in @(Get-AdeNodes)) { try { if ([string]$adeNodeEl.Current.ItemStatus -eq '已选中') { $adeSelectedBeforeId = [string]$adeNodeEl.Current.AutomationId } } catch { } }
    Show-NodePane 'NodeShowList'
    $adeListEl = WaitId 'AdeGraphList' 10
    $adeListItems = $null
    if ($null -ne $adeListEl) { $adeListItems = $adeListEl.FindAll([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::ListItem))) }
    $adeSelIndex = 0
    if ($null -ne $adeListItems) { for ($ai = 0; $ai -lt $adeListItems.Count; $ai++) { try { if ($adeListItems[$ai].GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Current.IsSelected) { $adeSelIndex = $ai; break } } catch { } } }
    $adeTargetIndex = if ($adeSelIndex -eq 0) { 1 } else { 0 }
    $adeTargetExists = $null -ne $adeListItems -and $adeListItems.Count -gt $adeTargetIndex
    if ($adeTargetExists) { try { $adeListItems[$adeTargetIndex].GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern).Select() } catch { } }
    Start-Sleep -Milliseconds 300
    $adeMoveItemName = ''
    if ($adeTargetExists) { try { $adeMoveItemName = [string]$adeListItems[$adeTargetIndex].Current.Name } catch { } }
    $adeMoveDepth = 1
    if ($adeMoveItemName -match '层级\s*(\d+)') { $adeMoveDepth = [int]$Matches[1] }
    $adeMoveX = 16 + ($adeMoveDepth - 1) * (208 + 70)
    $adeMoveX1 = $adeMoveX + 20
    $adeMoveX2 = $adeMoveX + 40
    Show-NodePane 'NodeShowMap'
    $adeSelectionFollowed = [bool](Wait-Until { $only = 0; $different = $false; foreach ($adeNodeEl in @(Get-AdeNodes)) { try { if ([string]$adeNodeEl.Current.ItemStatus -eq '已选中') { $only++; if ([string]$adeNodeEl.Current.AutomationId -ne $adeSelectedBeforeId) { $different = $true } } } catch { } }; return ($only -eq 1 -and $different) } 5)
    Add-Check 'a11y.ade_canvas_selected_status_follows_list_selection' $adeSelectionFollowed ('targetIndex=' + $adeTargetIndex + '; selected=' + [bool]$adeSelectionFollowed)
    $adeMoveNodeId = ''
    foreach ($adeNodeEl in @(Get-AdeNodes)) { try { if ([string]$adeNodeEl.Current.ItemStatus -eq '已选中') { $adeMoveNodeId = [string]$adeNodeEl.Current.AutomationId } } catch { } }
    Show-NodePane 'NodeShowInfo'
    $nodeShowInfoNamed = [bool](Wait-Until { (NameOf 'NodeShowInfo') -eq '详情' } 5)
    Add-Check 'a11y.node_show_info_named' $nodeShowInfoNamed ('name=' + (NameOf 'NodeShowInfo'))
    $nodeShowInfoHelpInfo = Get-ElInfo (ById 'NodeShowInfo')
    $nodeShowInfoHelp = if ($null -eq $nodeShowInfoHelpInfo) { '' } else { $nodeShowInfoHelpInfo.helpText }
    Add-Check 'a11y.node_show_info_help' ($nodeShowInfoHelp -like '*详情*关系*预览*') ('help=' + $nodeShowInfoHelp)
    $adeDetailShown = [bool](Wait-Until { return ((NameOf 'NodeIdentity') -match '层级') -and (($null -ne (FindButton '*→*')) -or ($null -ne (FindButton '*←*'))) } 5)
    Add-Check 'a11y.ade_selected_detail_depth_relation' $adeDetailShown ('NodeIdentity=' + (NameOf 'NodeIdentity') + '; relationButtons=' + (($null -ne (FindButton '*→*')) -or ($null -ne (FindButton '*←*'))))
    # In split layout the Map radio is collapsed: select List first so the map shares the screen and focus isn't left on NodePreview.
    Show-NodePane 'NodeShowList'
    Show-NodePane 'NodeShowMap'
    Start-Sleep -Milliseconds 250
    $adeSnap = WaitId 'AdeSnapToggle' 5
    $toggleBefore = ''
    if ($null -ne $adeSnap) { try { $toggleBefore = $adeSnap.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Current.ToggleState.ToString() } catch { } }
    Add-Check 'ade.snap_toggle_default_on' ($toggleBefore -eq 'On') ('ToggleState=' + $toggleBefore)
    if ($null -ne $adeSnap) { try { $adeSnap.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Toggle() } catch { } }
    $toggleOff = Wait-Until { $c = ById 'AdeSnapToggle'; if ($null -eq $c) { return $false }; return $c.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Current.ToggleState.ToString() -eq 'Off' } 5
    Add-Check 'ade.snap_toggle_off' $toggleOff ('AdeSnapToggle Off=' + [bool]$toggleOff)
    $settingsPath = Join-Path $script:dataRootFull 'settings.json'
    $offPersisted = Wait-Until { if (-not (Test-Path -LiteralPath $settingsPath)) { return $false }; return ([IO.File]::ReadAllText($settingsPath) -match '"WorkbenchSnapGuides"\s*:\s*false') } 5
    Add-Check 'ade.snap_toggle_off_persisted' $offPersisted 'settings.json WorkbenchSnapGuides=false'
    $adeSnapAgain = ById 'AdeSnapToggle'
    if ($null -ne $adeSnapAgain) { try { $adeSnapAgain.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Toggle() } catch { } }
    $toggleOn = Wait-Until { $c = ById 'AdeSnapToggle'; if ($null -eq $c) { return $false }; return $c.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern).Current.ToggleState.ToString() -eq 'On' } 5
    Add-Check 'ade.snap_toggle_restored_on' $toggleOn ('AdeSnapToggle On=' + [bool]$toggleOn)
    $onPersisted = Wait-Until { if (-not (Test-Path -LiteralPath $settingsPath)) { return $false }; return ([IO.File]::ReadAllText($settingsPath) -match '"WorkbenchSnapGuides"\s*:\s*true') } 5
    Add-Check 'ade.snap_toggle_on_persisted' $onPersisted 'settings.json WorkbenchSnapGuides=true'
    $adeNodeFocus = Focus-El (ById $adeMoveNodeId) $adeMoveNodeId 10
    Add-Check 'focus.ade_canvas_node' $adeNodeFocus ('Focused=' + (Focused-Info).automationId)
    Start-Sleep -Milliseconds 300
    $nodeBeforeMove = Get-ElInfo (ById $adeMoveNodeId)
    Send-Keys '{F2}'
    Start-Sleep -Milliseconds 250
    Send-Keys '{RIGHT}'
    Start-Sleep -Milliseconds 250
    Send-Keys '{ENTER}'
    $nodePositionsPath = Join-Path $script:dataRootFull 'workbench-node-canvas.json'
    $nodeMoveSaved = [bool](Wait-Until { if (-not (Test-Path -LiteralPath $nodePositionsPath)) { return $false }; return ([IO.File]::ReadAllText($nodePositionsPath).Length -gt 10) } 5)
    $nodePositionJson = if ($nodeMoveSaved) { [IO.File]::ReadAllText($nodePositionsPath) } else { '' }
    $nodeMoved = $nodeMoveSaved -and ($nodePositionJson -match ('"x"\s*:\s*' + $adeMoveX1 + '\b'))
    Add-Check 'ade.canvas_node_arrow_key_moves' $nodeMoved ('focused=' + (Focused-Info).automationId + '; persisted x=' + $adeMoveX1 + ' (auto x=' + $adeMoveX + ' + arrow 20)')
    Add-Check 'ade.canvas_node_move_persisted' $nodeMoveSaved 'workbench-node-canvas.json written after arrow move'
    $posBeforeContentUndo = [IO.File]::ReadAllText($nodePositionsPath)
    Send-Keys '^z'
    $contentUndone = [bool](Wait-Until { (NameOf 'ActionStatusText') -like '已撤销*' } 5)
    $posAfterContentUndo = [IO.File]::ReadAllText($nodePositionsPath)
    Add-Check 'p19.shell_content_undo_does_not_move_manual_node' ($contentUndone -and $posAfterContentUndo -eq $posBeforeContentUndo) ('contentUndone=' + $contentUndone + '; nodePositionUnchanged=' + ($posAfterContentUndo -eq $posBeforeContentUndo))
    Send-Keys '^y'
    $contentRedone = [bool](Wait-Until { (NameOf 'ActionStatusText') -like '已重做*' } 5)
    $posAfterContentRedo = [IO.File]::ReadAllText($nodePositionsPath)
    Add-Check 'p19.shell_content_redo_does_not_move_manual_node' ($contentRedone -and $posAfterContentRedo -eq $posBeforeContentUndo) ('contentRedone=' + $contentRedone + '; nodePositionUnchanged=' + ($posAfterContentRedo -eq $posBeforeContentUndo))
    $undoMoveButton = WaitId 'AdeUndoMoveButton' 5
    $undoBeforeInfo = Get-ElInfo $undoMoveButton
    Add-Check 'ade.view_undo_button_enabled_after_move' ($null -ne $undoBeforeInfo -and $undoBeforeInfo.isEnabled) ('enabled=' + $(if ($null -eq $undoBeforeInfo) { '' } else { $undoBeforeInfo.isEnabled }))
    Add-Check 'a11y.ade_view_undo_named' ($null -ne $undoBeforeInfo -and $undoBeforeInfo.name -eq '撤销移动') ('name=' + $(if ($null -eq $undoBeforeInfo) { '' } else { $undoBeforeInfo.name }))
    Add-Check 'a11y.ade_view_undo_help' ($null -ne $undoBeforeInfo -and $undoBeforeInfo.helpText -like '*只改视图*') ('help=' + $(if ($null -eq $undoBeforeInfo) { '' } else { $undoBeforeInfo.helpText }))
    if ($null -ne $undoMoveButton) { Invoke-El $undoMoveButton '撤销移动' }
    $undoCleared = [bool](Wait-Until { if (-not (Test-Path -LiteralPath $nodePositionsPath)) { return $true }; try { $uj = Get-Content -LiteralPath $nodePositionsPath -Raw | ConvertFrom-Json; return (@($uj.by_digest.PSObject.Properties).Count -eq 0) } catch { return $false } } 5)
    Add-Check 'ade.view_undo_reverts_move' $undoCleared 'workbench-node-canvas.json digest cleared after 撤销移动'
    $undoAfterInfo = Get-ElInfo (ById 'AdeUndoMoveButton')
    Add-Check 'ade.view_undo_button_disabled_when_empty' ($null -ne $undoAfterInfo -and -not $undoAfterInfo.isEnabled) ('enabled=' + $(if ($null -eq $undoAfterInfo) { '' } else { $undoAfterInfo.isEnabled }))
    $undoStatusShown = [bool](Wait-Until { (NameOf 'AdeStatus') -like '已撤销节点移动*' } 5)
    Add-Check 'ade.view_undo_status_message' $undoStatusShown ('AdeStatus=' + (NameOf 'AdeStatus'))
    $refocusAfterUndo = $false
    for ($rf = 0; $rf -lt 10 -and -not $refocusAfterUndo; $rf++) { $refocusAfterUndo = Focus-El (ById $adeMoveNodeId) $adeMoveNodeId 3; if (-not $refocusAfterUndo) { Start-Sleep -Milliseconds 250 } }
    Add-Check 'focus.ade_canvas_node_after_view_undo' $refocusAfterUndo ('focused=' + (Focused-Info).automationId)
    Send-Keys '{F2}'
    Start-Sleep -Milliseconds 250
    Send-Keys '{RIGHT}'
    Start-Sleep -Milliseconds 250
    Send-Keys '{ENTER}'
    $reMoved = [bool](Wait-Until { if (-not (Test-Path -LiteralPath $nodePositionsPath)) { return $false }; return ([IO.File]::ReadAllText($nodePositionsPath) -match ('"x"\s*:\s*' + $adeMoveX1 + '\b')) } 5)
    Add-Check 'ade.view_undo_removed_move_then_move_again' $reMoved ('x=' + $adeMoveX1 + ' persisted again before testing reset; focused=' + (Focused-Info).automationId)
    Send-Keys '{F2}'
    Start-Sleep -Milliseconds 250
    Send-Keys '{RIGHT}'
    Start-Sleep -Milliseconds 250
    Send-Keys '{ENTER}'
    $secondMoveSaved = [bool](Wait-Until { if (-not (Test-Path -LiteralPath $nodePositionsPath)) { return $false }; return ([IO.File]::ReadAllText($nodePositionsPath) -match ('"x"\s*:\s*' + $adeMoveX2 + '\b')) } 5)
    Add-Check 'ade.view_undo_second_move_saved' $secondMoveSaved 'x=48 persisted after second arrow move'
    if ($null -ne (ById 'AdeUndoMoveButton')) { Invoke-El (ById 'AdeUndoMoveButton') '撤销移动' }
    $undoToManual = [bool](Wait-Until { if (-not (Test-Path -LiteralPath $nodePositionsPath)) { return $false }; return ([IO.File]::ReadAllText($nodePositionsPath) -match ('"x"\s*:\s*' + $adeMoveX1 + '\b')) } 5)
    Add-Check 'ade.view_undo_restores_previous_manual_position' $undoToManual 'x back to ' + $adeMoveX1 + ' after undo of second move'
    if ($null -ne (ById 'AdeUndoMoveButton')) { Invoke-El (ById 'AdeUndoMoveButton') '撤销移动' }
    $undoToAuto = [bool](Wait-Until { if (-not (Test-Path -LiteralPath $nodePositionsPath)) { return $true }; try { $uj2 = Get-Content -LiteralPath $nodePositionsPath -Raw | ConvertFrom-Json; return (@($uj2.by_digest.PSObject.Properties).Count -eq 0) } catch { return $false } } 5)
    Add-Check 'ade.view_undo_second_step_returns_to_auto' $undoToAuto 'second undo removes the remaining manual digest'
    $redoButton = WaitId 'AdeRedoMoveButton' 5
    $redoAfterUndoInfo = Get-ElInfo $redoButton
    Add-Check 'ade.view_redo_button_enabled_after_undo' ($null -ne $redoAfterUndoInfo -and $redoAfterUndoInfo.isEnabled) ('enabled=' + $(if ($null -eq $redoAfterUndoInfo) { '' } else { $redoAfterUndoInfo.isEnabled }))
    Add-Check 'a11y.ade_view_redo_named' ($null -ne $redoAfterUndoInfo -and $redoAfterUndoInfo.name -eq '重做移动') ('name=' + $(if ($null -eq $redoAfterUndoInfo) { '' } else { $redoAfterUndoInfo.name }))
    Add-Check 'a11y.ade_view_redo_help' ($null -ne $redoAfterUndoInfo -and $redoAfterUndoInfo.helpText -like '*只改视图*') ('help=' + $(if ($null -eq $redoAfterUndoInfo) { '' } else { $redoAfterUndoInfo.helpText }))
    if ($null -ne $redoButton) { Invoke-El $redoButton '重做移动' }
    $redoTo28 = [bool](Wait-Until { if (-not (Test-Path -LiteralPath $nodePositionsPath)) { return $false }; return ([IO.File]::ReadAllText($nodePositionsPath) -match ('"x"\s*:\s*' + $adeMoveX1 + '\b')) } 5)
    Add-Check 'ade.view_redo_restores_first_undone_move' $redoTo28 'redone move restored x=' + $adeMoveX1
    $redoStatusShown = [bool](Wait-Until { (NameOf 'AdeStatus') -like '已重做节点移动*' } 5)
    Add-Check 'ade.view_redo_status_message' $redoStatusShown ('AdeStatus=' + (NameOf 'AdeStatus'))
    if ($null -ne (ById 'AdeRedoMoveButton')) { Invoke-El (ById 'AdeRedoMoveButton') '重做移动' }
    $redoTo48 = [bool](Wait-Until { if (-not (Test-Path -LiteralPath $nodePositionsPath)) { return $false }; return ([IO.File]::ReadAllText($nodePositionsPath) -match ('"x"\s*:\s*' + $adeMoveX2 + '\b')) } 5)
    Add-Check 'ade.view_redo_restores_second_undone_move' $redoTo48 'second redo restored x=' + $adeMoveX2
    Add-Check 'ade.view_redo_setup_manual_for_reset' $redoTo48 'manual x=' + $adeMoveX2 + ' is persisted before reset test'
    $resetDefaultButton = FindButton '整理本图'
    if ($null -ne $resetDefaultButton) { Invoke-El $resetDefaultButton '恢复默认' }
    $resetCleared = [bool](Wait-Until { if (-not (Test-Path -LiteralPath $nodePositionsPath)) { return $true }; try { $rj = Get-Content -LiteralPath $nodePositionsPath -Raw | ConvertFrom-Json; return (@($rj.by_digest.PSObject.Properties).Count -eq 0) } catch { return $false } } 5)
    Add-Check 'ade.reset_default_clears_manual_positions' ($null -ne $resetDefaultButton -and $resetCleared) ('resetVisible=' + ($null -ne $resetDefaultButton) + '; cleared=' + $resetCleared)

    foreach ($bf in $blockFiles) { Add-Artifact 'iade-blocks-json' $bf.FullName }
    $script:evidence['a11y']['workbench'] = [ordered]@{ DocList = $dlInfo; BlockList = $blInfo; BlockText = $btInfo }

    $nodeReturn = WaitId 'NodeReturn' 10
    if ($null -ne $nodeReturn) { Invoke-El $nodeReturn 'NodeReturn' }
    $nodeReturned = [bool](Wait-Until { return ($null -ne (ById 'BlockList')) -and ($null -ne (ById 'NodeOpen')) -and ($null -eq (ById 'NodeReturn')) } 8)
    Add-Check 'nav.node_workspace_return_to_body' $nodeReturned ('BlockList=' + ($null -ne (ById 'BlockList')) + '; NodeOpen=' + ($null -ne (ById 'NodeOpen')) + '; NodeReturnGone=' + ($null -eq (ById 'NodeReturn')) + '; focused=' + (Focused-Info).automationId)
    $script:phase = 'journey-editor-share'
    $expert2 = OpenExpert
    Add-Check 'nav.expert_workbench_reopens_for_editor' $expert2 'expert overlay reopened'
    if (-not $expert2) { throw 'expert workbench did not reopen for Editor' }
    $ed = Wait-Until { FindButton 'Editor' } 10
    if ($null -eq $ed) { throw 'Editor nav button missing' }
    Invoke-El $ed 'open Editor'
    $tb = WaitId 'TextBox' 20
    $titleBox = WaitId 'TitleBox' 20
    if ($null -eq $tb -or $null -eq $titleBox) { throw 'Editor controls missing' }
    $titleInfo = Get-ElInfo $titleBox
    $tbInfo = Get-ElInfo $tb
    Add-Check 'a11y.editor_title_name' ($null -ne $titleInfo -and $titleInfo.name.Length -gt 0) ('TitleBox name=' + $titleInfo.name + '; controlType=' + $titleInfo.controlType)
    Add-Check 'a11y.editor_body_name' ($null -ne $tbInfo -and $tbInfo.name.Length -gt 0) ('TextBox name=' + $tbInfo.name + '; controlType=' + $tbInfo.controlType)
    $docBody = '# Share test' + $nl + $nl + 'This is a real assembled markdown body for Ctrl+S save.'
    Set-Value $titleBox 'Share UIA' 'TitleBox'
    Set-Value $tb $docBody 'TextBox'
    Start-Sleep -Milliseconds 400
    Invoke-El (ById 'BuildButton') 'BuildButton'
    $built = Wait-Until { (NameOf 'StatusText') -like '*装配完成*' } 20
    Add-Check 'editor.build_assembled_markdown' ($null -ne $built) ('Editor StatusText=' + (NameOf 'StatusText'))
    $expert3 = OpenExpert
    Add-Check 'nav.expert_workbench_reopens_for_share' $expert3 'expert overlay reopened (share)'
    if (-not $expert3) { throw 'expert workbench did not reopen for Share' }
    $sh = WaitId 'ShareNav' 10
    if ($null -eq $sh) { throw 'ShareNav missing' }
    Invoke-El $sh 'open Share'
    $copy = WaitId 'CopyButton' 20
    if ($null -eq $copy) { throw 'SharePage did not load (CopyButton missing)' }
    $copyInfo = Get-ElInfo $copy
    Add-Check 'a11y.share_copy_name' ($null -ne $copyInfo -and $copyInfo.name.Length -gt 0) ('CopyButton name=' + $copyInfo.name + '; controlType=' + $copyInfo.controlType)
    Start-Sleep -Milliseconds 300
    $saveCleared2 = Wait-Until { $n = NameOf 'ShellSaveText'; return ($n -eq '') } 10
    Add-Check 'nav.share_no_stale_save_state' ($null -ne $saveCleared2) ('ShellSaveText=' + (NameOf 'ShellSaveText'))
    $focusCopy = Focus-El $copy 'CopyButton' 10
    $fc = Focused-Info
    Add-Check 'focus.copy_button' $focusCopy ('FocusedElement=' + $fc.automationId + '; name=' + $fc.name)
    Send-Keys '^s'
    $shareSaved = Wait-Until { (NameOf 'StatusText') -like '已保存 *' } 20
    Add-Check 'shortcut.ctrl_s_share_saved_status' ($null -ne $shareSaved) ('Share StatusText=' + (NameOf 'StatusText'))
    $shareFiles = @(Get-ChildItem -LiteralPath (Join-Path $script:dataRootFull 'share') -File -ErrorAction SilentlyContinue)
    Add-Check 'export.share_md_written' ($shareFiles.Count -eq 1 -and $shareFiles[0].Extension -eq '.md') ('files=' + $shareFiles.Count)
    if ($shareFiles.Count -ge 1) {
        $shareText = [IO.File]::ReadAllText($shareFiles[0].FullName)
        Add-Check 'export.share_md_contains_assembled_body' ($shareText -like '*real assembled markdown*') ('shareFile=' + $shareFiles[0].Name + '; bytes=' + $shareFiles[0].Length)
        Add-Check 'shortcut.ctrl_s_share_shell_state' ((NameOf 'ShellSaveText') -eq ('已保存：' + $shareFiles[0].Name)) ('ShellSaveText=' + (NameOf 'ShellSaveText'))
        Add-Artifact 'share-markdown-export' $shareFiles[0].FullName
    } else {
        Add-Check 'export.share_md_contains_assembled_body' $false 'no share/*.md file written'
        Add-Check 'shortcut.ctrl_s_share_shell_state' $false 'no share file to compare ShellSaveText with'
    }
    $script:evidence['a11y']['editor'] = [ordered]@{ TitleBox = $titleInfo; TextBox = $tbInfo; ShareCopyButton = $copyInfo }

    $script:phase = 'journey-orders-goal'
    if (-not (EnsureNavOpen)) { throw 'navigation did not open (orders)' }
    $ob = Wait-Until { FindButton '生产单' } 10
    if ($null -eq $ob) { throw 'orders nav button missing' }
    Invoke-El $ob 'nav orders'
    Start-Sleep -Milliseconds 700
    $templateListButton = WaitId 'TemplateListButton' 15
    $templateListInfo = Get-ElInfo $templateListButton
    Add-Check 'a11y.orders_template_list_button_name' ($null -ne $templateListInfo -and $templateListInfo.name -eq '查看生产模板') ('name=' + $(if ($null -eq $templateListInfo) { '' } else { $templateListInfo.name }))
    $saveTemplateButton = WaitId 'SaveTemplateButton' 10
    $saveTemplateInfo = Get-ElInfo $saveTemplateButton
    Add-Check 'orders.save_template_button_name' ($null -ne $saveTemplateInfo -and $saveTemplateInfo.name -eq '另存为模板') ('name=' + $(if ($null -eq $saveTemplateInfo) { '' } else { $saveTemplateInfo.name }))
    $instantiateTemplateButton = WaitId 'TemplateInstantiateButton' 10
    $instantiateTemplateInfo = Get-ElInfo $instantiateTemplateButton
    Add-Check 'a11y.orders_template_instantiate_button_name' ($null -ne $instantiateTemplateInfo -and $instantiateTemplateInfo.name -eq '从模板新建') ('name=' + $(if ($null -eq $instantiateTemplateInfo) { '' } else { $instantiateTemplateInfo.name }))
    if ($null -ne $instantiateTemplateButton) { Invoke-El $instantiateTemplateButton 'TemplateInstantiateButton' }
    $instantiateEmptyShown = [bool](Wait-Until { (NameOf 'StatusText') -like '*还没有可用的生产模板*' } 20)
    Add-Check 'orders.template_instantiate_empty_status' $instantiateEmptyShown ('StatusText=' + (NameOf 'StatusText'))
    if ($null -ne $templateListButton) { Invoke-El $templateListButton 'TemplateListButton' }
    $templateListShown = [bool](Wait-Until { (NameOf 'StatusText') -like '*还没有保存的生产模板*' } 30)
    Add-Check 'orders.template_list_empty_status' $templateListShown ('StatusText=' + (NameOf 'StatusText'))
    $batchListButton = WaitId 'BatchListButton' 10
    $batchListInfo = Get-ElInfo $batchListButton
    Add-Check 'a11y.orders_batch_list_button_name' ($null -ne $batchListInfo -and $batchListInfo.name -eq '查看批量批次') ('name=' + $(if ($null -eq $batchListInfo) { '' } else { $batchListInfo.name }))
    if ($null -ne $batchListButton) { Invoke-El $batchListButton 'BatchListButton' }
    $batchListEmptyShown = [bool](Wait-Until { (NameOf 'StatusText') -like '*还没有批量生产批次*' } 30)
    Add-Check 'orders.batch_list_empty_status' $batchListEmptyShown ('StatusText=' + (NameOf 'StatusText'))
    $batchPlanButton = WaitId 'BatchPlanButton' 10
    $batchPlanInfo = Get-ElInfo $batchPlanButton
    Add-Check 'orders.batch_plan_button_name' ($null -ne $batchPlanInfo -and $batchPlanInfo.name -eq '批量预检') ('name=' + $(if ($null -eq $batchPlanInfo) { '' } else { $batchPlanInfo.name }))
    $batchRunButton = WaitId 'BatchRunButton' 10
    $batchRunInfo = Get-ElInfo $batchRunButton
    Add-Check 'orders.batch_run_button_name' ($null -ne $batchRunInfo -and $batchRunInfo.name -eq '批量运行（写入）') ('name=' + $(if ($null -eq $batchRunInfo) { '' } else { $batchRunInfo.name }))
    $batchRetryButton = WaitId 'BatchRetryButton' 10
    $batchRetryInfo = Get-ElInfo $batchRetryButton
    Add-Check 'orders.batch_retry_button_name' ($null -ne $batchRetryInfo -and $batchRetryInfo.name -eq '重试失败行（写入）') ('name=' + $(if ($null -eq $batchRetryInfo) { '' } else { $batchRetryInfo.name }))
    $batchShowButton = WaitId 'BatchShowButton' 10
    $batchShowInfo = Get-ElInfo $batchShowButton
    Add-Check 'orders.batch_show_button_name' ($null -ne $batchShowInfo -and $batchShowInfo.name -eq '查看批次详情') ('name=' + $(if ($null -eq $batchShowInfo) { '' } else { $batchShowInfo.name }))
    if ($null -ne $batchPlanButton) { Invoke-El $batchPlanButton 'BatchPlanButton' }
    $batchPlanDialogOpened = [bool](Wait-Until { $null -ne (FindButton '开始预检') } 10)
    Add-Check 'orders.batch_plan_dialog_opens' $batchPlanDialogOpened ('primaryFound=' + ($null -ne (FindButton '开始预检')))
    $batchBrowse = FindButton '选择文件…'
    Add-Check 'orders.batch_source_browse_button_present' ($null -ne $batchBrowse) ('browseFound=' + ($null -ne $batchBrowse))
    $batchPlanCancel = FindButton '取消'
    if ($null -ne $batchPlanCancel) { Invoke-El $batchPlanCancel 'CancelBatchPlan' }
    Start-Sleep -Milliseconds 300
    $toggle = WaitId 'FromGoalToggleButton' 30
    if ($null -eq $toggle) { throw 'FromGoalToggleButton missing' }
    Invoke-El $toggle 'open goal panel'
    Start-Sleep -Milliseconds 500
    $sp = WaitId 'FromGoalSamplePathBox' 15
    $specp = WaitId 'FromGoalSpecPathBox' 15
    $canp = ById 'FromGoalCandidatesPathBox'
    if ($null -eq $sp -or $null -eq $specp) { throw 'goal path boxes missing' }
    $saveStmt = WaitId 'FromGoalSaveStatementButton' 10
    Add-Check 'a11y.goal_save_statement_button' ($null -ne $saveStmt -and ([string]$saveStmt.Current.Name).Length -gt 0) ('FromGoalSaveStatementButton name=' + (NameOf 'FromGoalSaveStatementButton'))
    Set-Value $sp (Join-Path $Repo 'app\fixtures\goal\sample.md') 'FromGoalSamplePathBox'
    Set-Value $specp (Join-Path $Repo 'app\fixtures\goal\spec.json') 'FromGoalSpecPathBox'
    if ($null -ne $canp) { Set-Value $canp (Join-Path $Repo 'app\fixtures\goal\candidates.json') 'FromGoalCandidatesPathBox' }
    Invoke-El (ById 'FromGoalAnalyzeButton') 'analyze goal'
    Start-Sleep -Milliseconds 1500
    $reqList = WaitId 'FromGoalRequirementsList' 15
    $reqItem = Select-FirstListItem $reqList
    if ($null -eq $reqItem) { throw 'goal requirement list has no items' }
    Start-Sleep -Milliseconds 600
    $edit = WaitId 'FromGoalEditStatementBox' 15
    if ($null -eq $edit) { throw 'FromGoalEditStatementBox missing' }
    Set-Value $edit 'Rewritten requirement for Ctrl+S UIA.' 'FromGoalEditStatementBox'
    Add-Check 'orders.proposal_has_no_durable_save_state' ((NameOf 'ShellSaveText') -eq '') ('ShellSaveText=' + (NameOf 'ShellSaveText'))
    [void](Focus-El $edit 'FromGoalEditStatementBox' 10)
    Send-Keys '^s'
    $savedGoal = Wait-Until { (NameOf 'FromGoalStatusText') -like '已改写 *' } 20
    Add-Check 'shortcut.ctrl_s_orders_goal_save_statement' ($null -ne $savedGoal) ('FromGoalStatusText=' + (NameOf 'FromGoalStatusText'))
    $req2 = ById 'FromGoalRequirementsList'
    $row2 = $null
    if ($null -ne $req2) { $row2 = $req2.FindFirst([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::ListItem))) }
    $row2Name = ''
    if ($null -ne $row2) { try { $row2Name = [string]$row2.Current.Name } catch { } }
    Add-Check 'orders.goal_requirement_row_reflects_edit' ($row2Name -like '*Rewritten requirement for Ctrl+S UIA*') ('row=' + $row2Name)
    Add-Check 'orders.proposal_edit_does_not_claim_durable_save' ((NameOf 'ShellSaveText') -eq '') ('ShellSaveText=' + (NameOf 'ShellSaveText'))

    $script:phase = 'teardown'
    $proc.Refresh()
    Add-Check 'session.process_alive_at_end' (-not $proc.HasExited) ('pid=' + $proc.Id + '; hasExited=' + $proc.HasExited)
    if (-not $proc.HasExited) {
        $closed = $proc.CloseMainWindow()
        $exited = $proc.WaitForExit(5000)
        if (-not $exited) { try { $proc.Kill() } catch { }; $proc.WaitForExit(3000) | Out-Null }
        $script:evidence['teardown'] = [ordered]@{ closeMainWindow = $closed; exitedGracefully = [bool]$exited; killed = (-not $exited); exitCode = $proc.ExitCode }
        Add-Check 'session.window_closed' ([bool]$exited) ('CloseMainWindow=' + $closed + '; exitedGracefully=' + $exited)
    }
}
catch {
    $msg = $_.Exception.Message
    Add-Check ('exception.' + $script:phase) $false $msg
    Write-Log ('EXCEPTION in phase ' + $script:phase + ': ' + $msg)
}
finally {
    if ($null -ne $script:proc) {
        try {
            $script:proc.Refresh()
            if (-not $script:proc.HasExited) {
                try { $script:proc.CloseMainWindow() | Out-Null } catch { }
                Start-Sleep -Milliseconds 800
                $script:proc.Refresh()
                if (-not $script:proc.HasExited) { try { $script:proc.Kill() } catch { } }
            }
        } catch { }
    }

    $finishedAt = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    $passed = @($script:checks | Where-Object { $_.ok }).Count
    $failed = @($script:checks | Where-Object { -not $_.ok }).Count
    $resultText = 'FAIL'
    if ($failed -eq 0 -and $passed -gt 0) { $resultText = 'PASS' }
    if ($resultText -eq 'PASS') { $script:exitCode = 0 }
    elseif ($script:phase -eq 'preflight' -and $passed -eq 0) { $script:exitCode = 2 }
    else { $script:exitCode = 1 }

    if ($script:dataRootCreated -and -not $KeepDataRoot -and $script:dataRootFull.Length -gt 0) {
        $runsRoot = [IO.Path]::GetFullPath((Join-Path $Repo '.nf-logs\winui-uia-runs')) + [IO.Path]::DirectorySeparatorChar
        if ($script:dataRootFull.StartsWith($runsRoot, [StringComparison]::OrdinalIgnoreCase)) {
            try { Remove-Item -LiteralPath $script:dataRootFull -Recurse -Force -ErrorAction SilentlyContinue } catch { }
        }
    }
    $dataRootKept = $false
    if ($script:dataRootFull.Length -gt 0) { $dataRootKept = Test-Path -LiteralPath $script:dataRootFull }

    $hostInfo = [ordered]@{
        machine = $env:COMPUTERNAME
        user = $env:USERNAME
        sessionName = $env:SESSIONNAME
        userInteractive = [Environment]::UserInteractive
        processSessionId = (Get-Process -Id $PID).SessionId
        powershell = $PSVersionTable.PSVersion.ToString()
        os = [Environment]::OSVersion.VersionString
    }
    $buildInfo = [ordered]@{
        configuration = 'Release'
        platform = 'x64'
        exe = $Exe
        exeSha256 = (Get-Sha256 $Exe)
        exeLastWriteUtc = ''
        coreExe = $CoreExe
        coreExeSha256 = (Get-Sha256 $CoreExe)
        coreDll = $CoreDll
        coreDllSha256 = (Get-Sha256 $CoreDll)
    }
    if (Test-Path -LiteralPath $Exe) { $buildInfo.exeLastWriteUtc = (Get-Item -LiteralPath $Exe).LastWriteTimeUtc.ToString('o') }
    $isolationInfo = [ordered]@{
        dataRoot = $script:dataRootFull
        dataRootKept = $dataRootKept
        env = [ordered]@{ NFSTUDIO_HOME = $script:dataRootFull; NF_CORE_DLL = $CoreDll }
        mode = 'per-run unique data root (default under .nf-logs/winui-uia-runs); NFSTUDIO_HOME and NF_CORE_DLL set on the launched child only'
        settingsSeeded = '{"HomeOnboardingDone":true}'
    }
    $report = [ordered]@{
        schema = 'nf-winui-uia-smoke/1'
        tool = 'scripts/windows_ui_uia_smoke.ps1'
        result = $resultText
        exitCode = $script:exitCode
        startedAt = $script:startedAt
        finishedAt = $finishedAt
        durationSeconds = [math]::Round(((Get-Date) - $script:clockStart).TotalSeconds, 1)
        host = $hostInfo
        repo = [ordered]@{ root = $Repo; head = $head; branch = $branch; dirtyPaths = @($dirty) }
        build = $buildInfo
        isolation = $isolationInfo
        process = $script:evidence['process']
        window = $script:evidence['window']
        seed = $script:evidence['seed']
        shortcuts = $script:evidence['shortcuts']
        a11y = $script:evidence['a11y']
        teardown = $script:evidence['teardown']
        checks = @($script:checks.ToArray())
        observations = @($script:observations.ToArray())
        artifacts = @($script:artifacts.ToArray())
        summary = [ordered]@{ total = $script:checks.Count; passed = $passed; failed = $failed; result = $resultText }
        notes = @(
            'Real process, real HWND, real UIAutomationClient tree and real foreground keyboard input (SendKeys) - no mocked UI.',
            'OrdersGoal Ctrl+S is the existing in-memory proposal SaveStatement path: it must NOT claim a durable ShellSaveText save.',
            'Requires an unlocked interactive desktop session; not runnable on a headless runner without one.'
        )
    }
    $jsonText = $report | ConvertTo-Json -Depth 16
    [IO.File]::WriteAllText((Join-Path $OutDir 'winui-uia-smoke.json'), $jsonText, (New-Object Text.UTF8Encoding($false)))

    $md = New-Object System.Text.StringBuilder
    [void]$md.AppendLine('# WinUI UIA real-window smoke - generated summary')
    [void]$md.AppendLine('')
    [void]$md.AppendLine('- result: **' + $resultText + '** (' + $passed + ' passed / ' + $failed + ' failed / ' + $script:checks.Count + ' checks)')
    [void]$md.AppendLine('- started: ' + $script:startedAt + '; finished: ' + $finishedAt)
    [void]$md.AppendLine('- repo HEAD: ' + $head + '; branch: ' + $branch + '; dirty paths recorded: ' + $dirty.Count)
    [void]$md.AppendLine('- exe: ' + $Exe)
    [void]$md.AppendLine('- exe sha256: ' + $buildInfo.exeSha256)
    [void]$md.AppendLine('- core dll sha256: ' + $buildInfo.coreDllSha256)
    [void]$md.AppendLine('- dataRoot: ' + $script:dataRootFull + ' (kept=' + $dataRootKept + ')')
    if ($null -ne $script:evidence['process']) { [void]$md.AppendLine('- process: pid=' + $script:evidence['process'].pid + '; session=' + $script:evidence['process'].sessionId) }
    if ($null -ne $script:evidence['window']) { [void]$md.AppendLine('- window: hwnd=' + $script:evidence['window'].hwnd + '; class=' + $script:evidence['window'].win32Class + '; ownerPid=' + $script:evidence['window'].ownerPid + '; isWindow=' + $script:evidence['window'].isWindow + '; isVisible=' + $script:evidence['window'].isVisible) }
    [void]$md.AppendLine('')
    [void]$md.AppendLine('| check | result | detail |')
    [void]$md.AppendLine('|---|---|---|')
    foreach ($c in $script:checks) {
        $tag = 'FAIL'
        if ($c.ok) { $tag = 'PASS' }
        $d = ([string]$c.detail).Replace('|', '/').Replace([Environment]::NewLine, ' ')
        [void]$md.AppendLine('| ' + $c.id + ' | ' + $tag + ' | ' + $d + ' |')
    }
    [void]$md.AppendLine('')
    [void]$md.AppendLine('## Artifacts (hash captured before fixture cleanup)')
    foreach ($a in $script:artifacts) { [void]$md.AppendLine('- ' + $a.kind + ': ' + $a.path + ' (' + $a.bytes + ' bytes, sha256 ' + $a.sha256 + ')') }
    [void]$md.AppendLine('')
    [void]$md.AppendLine('## Observations (non-gating)')
    if ($script:observations.Count -eq 0) { [void]$md.AppendLine('- none') }
    foreach ($ob in $script:observations) { [void]$md.AppendLine('- ' + $ob) }
    [void]$md.AppendLine('')
    [void]$md.AppendLine('## Limitations')
    foreach ($note in $report.notes) { [void]$md.AppendLine('- ' + $note) }
    [IO.File]::WriteAllText((Join-Path $OutDir 'winui-uia-smoke.summary.md'), $md.ToString(), (New-Object Text.UTF8Encoding($false)))

    [void]$script:logLines.Add('')
    [void]$script:logLines.Add('winui-uia: ' + $resultText + ' (' + $passed + ' passed / ' + $failed + ' failed)')
    [void]$script:logLines.Add('json: ' + (Join-Path $OutDir 'winui-uia-smoke.json'))
    [IO.File]::WriteAllLines((Join-Path $OutDir 'winui-uia-smoke.log'), @($script:logLines.ToArray()), (New-Object Text.UTF8Encoding($false)))
}

exit $script:exitCode
