#requires -Version 5.1
# NF Studio WorkbenchSession conflict dialog - real-window UIA smoke (Windows PowerShell 5.1).
#
# Drives the real Release x64 NFStudio.App.exe window through UIAutomationClient:
#   Home -> Workbench (3 seeded IADE docs; the auto-selected doc persists workbench-session.json)
#   -> an external writer changes workbench-session.json (preset conflict, same CAS path a 2nd window would hit)
#   -> the user selects a different doc -> stale-writer conflict -> ContentDialog appears
#   -> click [放弃本地会话更改并重新载入] -> UI selects the other writer's doc, disk stays the other version
#   -> external write again -> select doc -> dialog -> click [用本地会话覆盖已保存的会话] -> disk is overwritten with the local version.
# No mocking: real process, real HWND, real ContentDialog elements, real file bytes.
# Writes winui-uia-session-conflict.json + .log + .summary.md in -OutDir.
# Exit codes: 0 all checks passed; 1 check/exception failure; 2 missing prerequisite/environment.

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
Add-Type -Namespace Native.WinUiUiaConflict -Name User32 -MemberDefinition @'
[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
[DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
[DllImport("user32.dll")] public static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool fAttach);
[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
[DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr hWnd);
[DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
[DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint processId);
[DllImport("user32.dll")] public static extern bool IsWindow(IntPtr hWnd);
[DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
[DllImport("user32.dll", CharSet = CharSet.Unicode)] public static extern int GetClassName(IntPtr hWnd, System.Text.StringBuilder sb, int nMaxCount);
'@

$script:clockStart = Get-Date
$script:startedAt = $script:clockStart.ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
if (-not $Repo) { $Repo = Split-Path -Parent $PSScriptRoot }
$Repo = (Resolve-Path -LiteralPath $Repo).Path
if (-not $OutDir) { $OutDir = Join-Path $Repo '.nf-logs\winui-uia-session-conflict' }
if (-not (Test-Path -LiteralPath $OutDir)) { New-Item -ItemType Directory -Path $OutDir -Force | Out-Null }
$OutDir = (Resolve-Path -LiteralPath $OutDir).Path
if (-not $Exe) { $Exe = Join-Path $Repo 'app\windows\src\NFStudio.App\bin\x64\Release\net8.0-windows10.0.19041.0\NFStudio.App.exe' }
if (-not $CoreExe) { $CoreExe = Join-Path $Repo 'app\core\target\release\nf-app-core.exe' }
$CoreDll = Join-Path (Split-Path -Parent $CoreExe) 'nf_app_core.dll'

$script:checks = New-Object System.Collections.ArrayList
$script:logLines = New-Object System.Collections.ArrayList
$script:artifacts = New-Object System.Collections.ArrayList
$script:evidence = [ordered]@{}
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
    $tag = 'FAIL'
    if ($ok) { $tag = 'PASS' }
    Write-Log ($tag + ': ' + $id + ' :: ' + $detail)
}
function Wait-Until([scriptblock]$probe, [int]$seconds = 20) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ($true) {
        try { $v = & $probe } catch { $v = $null }
        if ($v) { return $v }
        if ((Get-Date) -ge $deadline) { return $null }
        Start-Sleep -Milliseconds 250
    }
}
function ToFront {
    try {
        $fg = [Native.WinUiUiaConflict.User32]::GetForegroundWindow()
        if ($fg -eq $script:hwnd) { return }
        [uint32]$ft = 0
        [Native.WinUiUiaConflict.User32]::GetWindowThreadProcessId($fg, [ref]$ft) | Out-Null
        $me = [Native.WinUiUiaConflict.User32]::GetCurrentThreadId()
        [Native.WinUiUiaConflict.User32]::AttachThreadInput($ft, $me, $true) | Out-Null
        try {
            [Native.WinUiUiaConflict.User32]::ShowWindow($script:hwnd, 9) | Out-Null
            [Native.WinUiUiaConflict.User32]::BringWindowToTop($script:hwnd) | Out-Null
            [Native.WinUiUiaConflict.User32]::SetForegroundWindow($script:hwnd) | Out-Null
        } finally {
            [Native.WinUiUiaConflict.User32]::AttachThreadInput($ft, $me, $false) | Out-Null
        }
    } catch { }
    Start-Sleep -Milliseconds 200
}
function Send-Shortcut([string]$keys) {
    ToFront
    Start-Sleep -Milliseconds 150
    [System.Windows.Forms.SendKeys]::SendWait($keys)
}
function Is-GlobalSearchOpen {
    $e = ById 'GlobalSearchBox'
    if ($null -eq $e) { return $false }
    $info = Get-ElInfo $e
    return ($null -ne $info -and -not $info.isOffscreen -and $info.bounds.width -gt 0 -and $info.bounds.height -gt 0)
}

function Get-ElInfo($el) {
    if ($null -eq $el) { return $null }
    try {
        $c = $el.Current
        return [ordered]@{
            automationId = [string]$c.AutomationId
            name = [string]$c.Name
            controlType = [string]$c.ControlType.ProgrammaticName
            className = [string]$c.ClassName
            isEnabled = [bool]$c.IsEnabled
            isOffscreen = [bool]$c.IsOffscreen
            bounds = [ordered]@{ x = [double]$c.BoundingRectangle.X; y = [double]$c.BoundingRectangle.Y; width = [double]$c.BoundingRectangle.Width; height = [double]$c.BoundingRectangle.Height }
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
function WaitId([string]$id, [int]$seconds = 20) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ($true) {
        $e = ById $id
        if ($null -ne $e) { return $e }
        if ((Get-Date) -ge $deadline) { return $null }
        Start-Sleep -Milliseconds 250
    }
}
function NameOf([string]$id) {
    $e = ById $id
    if ($null -eq $e) { return '' }
    try { return [string]$e.Current.Name } catch { return '' }
}
function Invoke-El($el, [string]$label) {
    if ($null -eq $el) { throw ('invoke target missing: ' + $label) }
    try { $p = $el.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern); $p.Invoke() }
    catch { throw ('invoke failed (' + $label + '): ' + $_.Exception.Message) }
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
function Find-ElementByName([string]$name, [string]$controlType = '') {
    try {
        $all = $script:root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
        foreach ($e in $all) {
            try {
                if ([string]$e.Current.Name -ne $name) { continue }
                if ($controlType.Length -gt 0 -and [string]$e.Current.ControlType.ProgrammaticName -ne $controlType) { continue }
                return $e
            } catch { }
        }
    } catch { }
    return $null
}
function Get-AllButtonInfos {
    $out = @()
    try {
        $cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
        $all = $script:root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
        foreach ($e in $all) {
            $i = Get-ElInfo $e
            if ($null -ne $i) { $out += [ordered]@{ automationId = $i.automationId; name = $i.name; isEnabled = $i.isEnabled; isOffscreen = $i.isOffscreen } }
        }
    } catch { }
    return $out
}
function Get-DocItems {
    $dl = ById 'DocList'
    if ($null -eq $dl) { return @() }
    try {
        $cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::ListItem)
        $arr = $dl.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
        $out = @()
        foreach ($e in $arr) { $out += $e }
        return $out
    } catch { return @() }
}
function Select-DocByPrefix([string]$prefix) {
    foreach ($it in @(Get-DocItems)) {
        try {
            if (([string]$it.Current.Name) -like ($prefix + '*')) {
                $p = $it.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern)
                $p.Select()
                return $it
            }
        } catch { }
    }
    return $null
}
function Get-SelectedDocName {
    foreach ($it in @(Get-DocItems)) {
        try {
            $p = $it.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern)
            if ($p.Current.IsSelected) { return [string]$it.Current.Name }
        } catch { }
    }
    return ''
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
function SessionPath { return (Join-Path $script:dataRootFull 'workbench-session.json') }
function ConflictLogPath { return (Join-Path $script:dataRootFull 'logs\workbench-session-conflicts.ndjson') }
function Read-SessionDocId {
    $p = SessionPath
    if (-not (Test-Path -LiteralPath $p)) { return '' }
    try { $o = [IO.File]::ReadAllText($p) | ConvertFrom-Json; if ($null -eq $o.document_id) { return '' }; return [string]$o.document_id } catch { return '' }
}
function Write-ExternalSession([string]$docId, [string]$tag) {
    $p = SessionPath
    $o = [IO.File]::ReadAllText($p) | ConvertFrom-Json
    $o.document_id = $docId
    $o.updated_at = [DateTimeOffset]::UtcNow.ToString('o')
    $text = $o | ConvertTo-Json -Depth 12
    [IO.File]::WriteAllText($p, $text, (New-Object Text.UTF8Encoding($false)))
    $script:evidence['externalWrites'][$tag] = [ordered]@{ document_id = $docId; sha256 = (Get-Sha256 $p); bytes = $text.Length; at = [DateTimeOffset]::UtcNow.ToString('o') }
}
function Get-ConflictLines {
    $p = ConflictLogPath
    if (-not (Test-Path -LiteralPath $p)) { return @() }
    $lines = @([IO.File]::ReadAllLines($p) | Where-Object { $_.Trim().Length -gt 0 })
    return $lines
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
    Write-Log ('== NF Studio WinUI/UIA WorkbenchSession conflict smoke == ' + $script:startedAt)
    if (-not (Test-Path -LiteralPath $Exe)) { throw ('missing Release app exe: ' + $Exe) }
    if (-not (Test-Path -LiteralPath $CoreExe)) { throw ('missing core exe: ' + $CoreExe) }
    if (-not (Test-Path -LiteralPath $CoreDll)) { throw ('missing core dll: ' + $CoreDll) }
    try { $head = (& git -C $Repo rev-parse HEAD 2>$null | Out-String).Trim() } catch { }
    try { $branch = (& git -C $Repo rev-parse --abbrev-ref HEAD 2>$null | Out-String).Trim() } catch { }
    try { $dirty = @(& git -C $Repo status --porcelain -- app/windows/src app/windows/tests app/tests scripts .github/workflows 2>$null) } catch { }
    Write-Log ('repo HEAD ' + $head + ' dirty paths ' + $dirty.Count)

    if (-not $DataRoot) {
        $runId = (Get-Date).ToString('yyyyMMdd-HHmmss') + '-' + $PID
        $DataRoot = Join-Path $Repo ('.nf-logs\winui-uia-runs\conflict-' + $runId)
    }
    $script:dataRootFull = [IO.Path]::GetFullPath($DataRoot)
    if (Test-Path -LiteralPath $script:dataRootFull) { throw ('DataRoot already exists; refusing to reuse a non-empty fixture root: ' + $script:dataRootFull) }
    New-Item -ItemType Directory -Path $script:dataRootFull -Force | Out-Null
    $script:dataRootCreated = $true
    Write-Log ('dataRoot ' + $script:dataRootFull)

    $nl = [Environment]::NewLine
    $docs = @()
    foreach ($letter in @('A', 'B', 'C')) {
        $docName = 'uia-doc-' + $letter + '.md'
        $text = '# Doc ' + $letter + $nl + $nl + 'Alpha ' + $letter + ' body.' + $nl
        $res = Invoke-Core 'iade-import-text' @{ home = $script:dataRootFull; name = $docName; text = $text; created_at = '2026-12-26T10:02:00+08:00' }
        $docs += [ordered]@{ letter = $letter; name = $docName; id = [string]$res.document.id; block_id = [string]$res.blocks[0].id }
    }
    $docA = $docs[0]
    $docB = $docs[1]
    $docC = $docs[2]
    [IO.File]::WriteAllText((Join-Path $script:dataRootFull 'settings.json'), '{"HomeOnboardingDone":true}', (New-Object Text.UTF8Encoding($false)))
    $script:evidence['seed'] = [ordered]@{ documents = $docs }
    Write-Log ('seeded docs A=' + $docA.id + ' B=' + $docB.id + ' C=' + $docC.id)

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

    $isWindow = [Native.WinUiUiaConflict.User32]::IsWindow($hwnd)
    $visible = [Native.WinUiUiaConflict.User32]::IsWindowVisible($hwnd)
    [uint32]$ownerPid = 0
    [Native.WinUiUiaConflict.User32]::GetWindowThreadProcessId($hwnd, [ref]$ownerPid) | Out-Null
    $sbClass = New-Object System.Text.StringBuilder 256
    [Native.WinUiUiaConflict.User32]::GetClassName($hwnd, $sbClass, $sbClass.Capacity) | Out-Null
    $className = $sbClass.ToString()
    $script:root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
    $rootInfo = Get-ElInfo $script:root
    $title = ''
    try { $title = [string]$script:root.Current.Name } catch { }
    Add-Check 'window.real_win32_window' ([bool]$isWindow -and [bool]$visible -and ($ownerPid -eq [uint32]$proc.Id) -and ($className.Length -gt 0)) ('IsWindow=' + $isWindow + '; IsWindowVisible=' + $visible + '; ownerPid=' + $ownerPid + '; class=' + $className)
    Add-Check 'window.uia_root' ($null -ne $rootInfo -and $title -eq 'NF Studio' -and $rootInfo.bounds.width -gt 200 -and $rootInfo.bounds.height -gt 200 -and -not $rootInfo.isOffscreen) ('name=' + $title + '; controlType=' + $rootInfo.controlType + '; bounds=' + $rootInfo.bounds.width + 'x' + $rootInfo.bounds.height + '; offscreen=' + $rootInfo.isOffscreen)
    $script:evidence['process'] = [ordered]@{ pid = $proc.Id; exe = $Exe; mainWindowTitle = $proc.MainWindowTitle; sessionId = $proc.SessionId }
    $script:evidence['window'] = [ordered]@{ hwnd = [string]$hwnd; win32Class = $className; ownerPid = $ownerPid; isWindow = [bool]$isWindow; isVisible = [bool]$visible; uiaRoot = $rootInfo }

    $script:phase = 'nav-workbench'
    $ast = WaitId 'ActionStatusText' $ReadyWaitSec
    Add-Check 'shell.ready' ($null -ne $ast) 'ActionStatusText present in the UIA tree'
    if ($null -eq $ast) { throw 'shell never became ready' }
    if ($null -eq (ById 'ExpertWorkbenchToggle') -and $null -eq (FindButton '工作台')) {
        $nt = ById 'NavToggleButton'
        if ($null -ne $nt) { Invoke-El $nt 'NavToggleButton' }
    }
    $wbBtn = Wait-Until { FindButton '工作台' } 10
    if ($null -eq $wbBtn) {
        $tog = WaitId 'ExpertWorkbenchToggle' 10
        if ($null -ne $tog) { Invoke-El $tog 'ExpertWorkbenchToggle' }
        $wbBtn = Wait-Until { FindButton '工作台' } 10
    }
    if ($null -eq $wbBtn) { throw 'workbench nav button not found' }
    Invoke-El $wbBtn 'nav workbench'
    $dl = WaitId 'DocList' 30
    if ($null -eq $dl) { throw 'Workbench DocList did not appear' }
    $listed = Wait-Until { if (@(Get-DocItems).Count -ge 3) { return $true }; return $false } 15
    Start-Sleep -Milliseconds 1200
    $docItemNames = @()
    foreach ($it in @(Get-DocItems)) { try { $docItemNames += [string]$it.Current.Name } catch { } }
    Add-Check 'workbench.three_docs_listed' ($null -ne $listed -and $docItemNames.Count -eq 3) ('items=' + ($docItemNames -join ' | '))
    Add-Check 'workbench.context_is_workbench' ((NameOf 'ShellContextText') -like '工作台*' -or (NameOf 'ShellContextText') -like 'Workbench*') ('ShellContextText=' + (NameOf 'ShellContextText'))
    $script:evidence['workbench'] = [ordered]@{ docItemNames = $docItemNames }

    $initSaved = Wait-Until { if ((Read-SessionDocId) -eq $docA.id) { return $true }; return $false } 15
    Add-Check 'conflict.initial_session_auto_saved' ($null -ne $initSaved) ('disk document_id=' + (Read-SessionDocId) + '; expected=' + $docA.id)
    $selName0 = Get-SelectedDocName
    Add-Check 'workbench.initial_selection_doc_a' ($selName0 -like ($docA.name + '*')) ('selected=' + $selName0)
    $script:evidence['initialSession'] = [ordered]@{ document_id = (Read-SessionDocId); selectedDoc = $selName0; sha256 = (Get-Sha256 (SessionPath)); raw = [IO.File]::ReadAllText((SessionPath)) }

    # ---- Conflict 1: dialog appears, user clicks Primary "重新载入" ----
    $script:phase = 'conflict-reload'
    $script:evidence['externalWrites'] = [ordered]@{}
    $shaBefore = Get-Sha256 (SessionPath)
    Write-ExternalSession $docB.id 'reload'
    Start-Sleep -Milliseconds 400
    Add-Check 'conflict.preset_external_writer_changed_session' ((Read-SessionDocId) -eq $docB.id -and (Get-Sha256 (SessionPath)) -ne $shaBefore) ('document_id=' + (Read-SessionDocId) + ' (doc B); sha changed')
    $pickedC = Select-DocByPrefix ($docC.name + ' ')
    if ($null -eq $pickedC) { $pickedC = Select-DocByPrefix $docC.name }
    Add-Check 'conflict.local_change_doc_c_selected' ($null -ne $pickedC) ('tried ' + $docC.name)
    if ($null -eq $pickedC) { throw 'doc C list item not found' }
    $titleZh = '另一窗口已修改工作台会话'
    $dlgTitleEl = Wait-Until { Find-ElementByName $titleZh } 15
    Add-Check 'conflict.dialog_title_appears' ($null -ne $dlgTitleEl) ('found element name=' + $titleZh)
    $allBtnInfos = @(Get-AllButtonInfos)
    $btnReload = ById 'PrimaryButton'
    if ($null -eq $btnReload) { $btnReload = Find-ElementByName '放弃本地会话更改并重新载入' 'ControlType.Button' }
    $btnKeep = ById 'SecondaryButton'
    if ($null -eq $btnKeep) { $btnKeep = Find-ElementByName '用本地会话覆盖已保存的会话' 'ControlType.Button' }
    Add-Check 'conflict.dialog_buttons_present' ($null -ne $btnReload -and $null -ne $btnKeep) ('primaryId=PrimaryButton found=' + ($null -ne $btnReload) + '; primaryName=' + (Get-ElInfo $btnReload).name + '; secondaryName=' + (Get-ElInfo $btnKeep).name)
    $searchClosedBefore = -not (Is-GlobalSearchOpen)
    Add-Check 'conflict.global_search_closed_before_shortcut' $searchClosedBefore ('searchVisible=' + (-not $searchClosedBefore))
    Send-Shortcut '^k'
    Start-Sleep -Milliseconds 500
    $searchStillClosed = -not (Is-GlobalSearchOpen)
    $dialogStillVisible = $null -ne (Find-ElementByName $titleZh)
    Add-Check 'conflict.ctrl_k_blocked_by_modal_dialog' ($searchStillClosed -and $dialogStillVisible) ('searchClosed=' + $searchStillClosed + '; dialogStillVisible=' + $dialogStillVisible)
    Write-Log ('dialog buttons: ' + (($allBtnInfos | ForEach-Object { $_.automationId + '=' + $_.name }) -join ' | '))
    Add-Check 'conflict.disk_not_overwritten_before_choice' ((Read-SessionDocId) -eq $docB.id) ('disk still document_id=' + (Read-SessionDocId) + ' (doc B), not local doc C')
    $lines1 = @(Get-ConflictLines)
    Add-Check 'conflict.stale_writer_logged' ($lines1.Count -ge 1) ('conflict log lines=' + $lines1.Count)
    $lastObj = $null
    if ($lines1.Count -ge 1) { try { $lastObj = $lines1[-1] | ConvertFrom-Json } catch { } }
    Add-Check 'conflict.reason_is_stale_writer' ($null -ne $lastObj -and [string]$lastObj.reason -eq 'stale-writer' -and $lastObj.kept_current -eq $true) ('reason=' + $lastObj.reason + '; kept_current=' + $lastObj.kept_current + '; log=' + (($lines1[-1]) -replace '\s+', ' '))
    $script:evidence['dialogReload'] = [ordered]@{ title = Get-ElInfo $dlgTitleEl; reloadButton = Get-ElInfo $btnReload; keepLocalButton = Get-ElInfo $btnKeep; allButtons = $allBtnInfos; conflictLogCount = $lines1.Count; conflictLogLast = $lastObj }
    if ($null -eq $dlgTitleEl -or $null -eq $btnReload) { throw 'reload conflict dialog did not appear' }
    [void]$btnReload.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
    $gone1 = Wait-Until { if ($null -eq (Find-ElementByName $titleZh)) { return $true }; return $false } 20
    Add-Check 'conflict.dialog_closed_after_reload' ($null -ne $gone1) 'dialog title element gone after clicking 重新载入'
    $reloadStatus = Wait-Until { (NameOf 'LeftStatus') -like '*已重新载入*' } 20
    Add-Check 'conflict.reload_status_message' ($null -ne $reloadStatus) ('LeftStatus=' + (NameOf 'LeftStatus'))
    Add-Check 'conflict.reload_disk_is_other_window_version' ((Read-SessionDocId) -eq $docB.id) ('disk document_id=' + (Read-SessionDocId) + '; expected doc B ' + $docB.id + ' (local doc C was ' + $docC.id + ')')
    $afterReloadSel = Get-SelectedDocName
    Add-Check 'conflict.reload_ui_selected_doc_b' ($afterReloadSel -like ($docB.name + '*')) ('selected=' + $afterReloadSel)
    $script:evidence['reloadOutcome'] = [ordered]@{ status = (NameOf 'LeftStatus'); diskDocumentId = (Read-SessionDocId); selectedDoc = $afterReloadSel; sha256 = (Get-Sha256 (SessionPath)); raw = [IO.File]::ReadAllText((SessionPath)) }

    # ---- Conflict 2: dialog appears again, user clicks Secondary "保留本地" ----
    $script:phase = 'conflict-keep-local'
    Start-Sleep -Milliseconds 500
    Write-ExternalSession $docA.id 'keepLocal'
    Start-Sleep -Milliseconds 400
    Add-Check 'conflict.second_external_writer_changed_session' ((Read-SessionDocId) -eq $docA.id) ('document_id=' + (Read-SessionDocId) + ' (doc A)')
    $pickedC2 = Select-DocByPrefix $docC.name
    if ($null -eq $pickedC2) { throw 'doc C list item not found (2nd conflict)' }
    $dlgTitleEl2 = Wait-Until { Find-ElementByName $titleZh } 15
    Add-Check 'conflict.second_dialog_title_appears' ($null -ne $dlgTitleEl2) ('found element name=' + $titleZh)
    $allBtnInfos2 = @(Get-AllButtonInfos)
    $btnReload2 = ById 'PrimaryButton'
    if ($null -eq $btnReload2) { $btnReload2 = Find-ElementByName '放弃本地会话更改并重新载入' 'ControlType.Button' }
    $btnKeep2 = ById 'SecondaryButton'
    if ($null -eq $btnKeep2) { $btnKeep2 = Find-ElementByName '用本地会话覆盖已保存的会话' 'ControlType.Button' }
    Add-Check 'conflict.second_dialog_buttons_present' ($null -ne $btnReload2 -and $null -ne $btnKeep2) ('primaryId=PrimaryButton found=' + ($null -ne $btnReload2) + '; primaryName=' + (Get-ElInfo $btnReload2).name + '; secondaryName=' + (Get-ElInfo $btnKeep2).name)
    Write-Log ('dialog buttons (2): ' + (($allBtnInfos2 | ForEach-Object { $_.automationId + '=' + $_.name }) -join ' | '))
    Add-Check 'conflict.second_disk_not_overwritten_before_choice' ((Read-SessionDocId) -eq $docA.id) ('disk still document_id=' + (Read-SessionDocId) + ' (doc A), not local doc C')
    $lines2 = @(Get-ConflictLines)
    Add-Check 'conflict.second_stale_writer_logged' ($lines2.Count -ge $lines1.Count + 1) ('conflict log lines=' + $lines2.Count)
    $lastObj2 = $null
    if ($lines2.Count -ge 1) { try { $lastObj2 = $lines2[-1] | ConvertFrom-Json } catch { } }
    Add-Check 'conflict.second_reason_is_stale_writer' ($null -ne $lastObj2 -and [string]$lastObj2.reason -eq 'stale-writer' -and $lastObj2.kept_current -eq $true) ('reason=' + $lastObj2.reason + '; kept_current=' + $lastObj2.kept_current)
    $script:evidence['dialogKeepLocal'] = [ordered]@{ title = Get-ElInfo $dlgTitleEl2; reloadButton = Get-ElInfo $btnReload2; keepLocalButton = Get-ElInfo $btnKeep2; allButtons = $allBtnInfos2; conflictLogCount = $lines2.Count; conflictLogLast = $lastObj2 }
    if ($null -eq $dlgTitleEl2 -or $null -eq $btnKeep2) { throw 'keep-local conflict dialog did not appear' }
    [void]$btnKeep2.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
    $gone2 = Wait-Until { if ($null -eq (Find-ElementByName $titleZh)) { return $true }; return $false } 20
    Add-Check 'conflict.dialog_closed_after_keep_local' ($null -ne $gone2) 'dialog title element gone after clicking 保留本地'
    $keptStatus = Wait-Until { (NameOf 'LeftStatus') -like '已按你的选择保留本地*' } 20
    Add-Check 'conflict.keep_local_status_message' ($null -ne $keptStatus) ('LeftStatus=' + (NameOf 'LeftStatus'))
    $diskWaitC = Wait-Until { if ((Read-SessionDocId) -eq $docC.id) { return $true }; return $false } 20
    Add-Check 'conflict.keep_local_disk_overwritten_with_local' ($null -ne $diskWaitC) ('disk document_id=' + (Read-SessionDocId) + '; expected local doc C ' + $docC.id + ' (other writer had doc A ' + $docA.id + ')')
    $afterKeepSel = Get-SelectedDocName
    Add-Check 'conflict.keep_local_ui_selected_doc_c' ($afterKeepSel -like ($docC.name + '*')) ('selected=' + $afterKeepSel)
    $script:evidence['keepLocalOutcome'] = [ordered]@{ status = (NameOf 'LeftStatus'); diskDocumentId = (Read-SessionDocId); selectedDoc = $afterKeepSel; sha256 = (Get-Sha256 (SessionPath)); raw = [IO.File]::ReadAllText((SessionPath)) }
    $finalLines = @(Get-ConflictLines)
    $logObjects = @()
    foreach ($l in $finalLines) { try { $logObjects += ($l | ConvertFrom-Json) } catch { } }
    $script:evidence['conflictLog'] = [ordered]@{ path = (ConflictLogPath); count = $finalLines.Count; entries = $logObjects }
    Add-Artifact 'workbench-session-final' (SessionPath)
    Add-Artifact 'workbench-session-conflict-log' (ConflictLogPath)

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
        configuration = 'Release'; platform = 'x64'
        exe = $Exe; exeSha256 = (Get-Sha256 $Exe)
        coreExe = $CoreExe; coreExeSha256 = (Get-Sha256 $CoreExe)
        coreDll = $CoreDll; coreDllSha256 = (Get-Sha256 $CoreDll)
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
        schema = 'nf-winui-uia-session-conflict/1'
        tool = 'scripts/windows_ui_uia_session_conflict.ps1'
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
        initialSession = $script:evidence['initialSession']
        externalWrites = $script:evidence['externalWrites']
        dialogReload = $script:evidence['dialogReload']
        reloadOutcome = $script:evidence['reloadOutcome']
        dialogKeepLocal = $script:evidence['dialogKeepLocal']
        keepLocalOutcome = $script:evidence['keepLocalOutcome']
        conflictLog = $script:evidence['conflictLog']
        teardown = $script:evidence['teardown']
        checks = @($script:checks.ToArray())
        artifacts = @($script:artifacts.ToArray())
        summary = [ordered]@{ total = $script:checks.Count; passed = $passed; failed = $failed; result = $resultText }
        notes = @(
            'Real NFStudio.App.exe window + UIAutomationClient tree + real ContentDialog buttons (InvokePattern). No mocked dialog.',
            'Conflict is preset by an external writer of .nf-logs/.../workbench-session.json between the page baseline load and a doc selection. It exercises the same stale-writer CAS path a second window would hit; two real windows were not launched in this run.',
            'After choosing Reload the disk keeps the other writer version and the UI selects that doc; after choosing KeepLocal the local doc selection is written over the other writer version (verified by reading document_id from disk).',
            'Requires an unlocked interactive desktop session.'
        )
    }
    $jsonText = $report | ConvertTo-Json -Depth 16
    [IO.File]::WriteAllText((Join-Path $OutDir 'winui-uia-session-conflict.json'), $jsonText, (New-Object Text.UTF8Encoding($false)))

    $md = New-Object System.Text.StringBuilder
    [void]$md.AppendLine('# WinUI UIA WorkbenchSession conflict smoke - generated summary')
    [void]$md.AppendLine('')
    [void]$md.AppendLine('- result: **' + $resultText + '** (' + $passed + ' passed / ' + $failed + ' failed / ' + $script:checks.Count + ' checks)')
    [void]$md.AppendLine('- started: ' + $script:startedAt + '; finished: ' + $finishedAt)
    [void]$md.AppendLine('- repo HEAD: ' + $head + '; branch: ' + $branch + '; dirty paths recorded: ' + $dirty.Count)
    [void]$md.AppendLine('- exe: ' + $Exe)
    [void]$md.AppendLine('- exe sha256: ' + $buildInfo.exeSha256)
    [void]$md.AppendLine('- dataRoot: ' + $script:dataRootFull + ' (kept=' + $dataRootKept + ')')
    if ($null -ne $script:evidence['process']) { [void]$md.AppendLine('- process: pid=' + $script:evidence['process'].pid + '; session=' + $script:evidence['process'].sessionId) }
    if ($null -ne $script:evidence['window']) { [void]$md.AppendLine('- window: hwnd=' + $script:evidence['window'].hwnd + '; class=' + $script:evidence['window'].win32Class + '; ownerPid=' + $script:evidence['window'].ownerPid) }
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
    [void]$md.AppendLine('## Artifacts')
    foreach ($a in $script:artifacts) { [void]$md.AppendLine('- ' + $a.kind + ': ' + $a.path + ' (' + $a.bytes + ' bytes, sha256 ' + $a.sha256 + ')') }
    [void]$md.AppendLine('')
    [void]$md.AppendLine('## Notes')
    foreach ($note in $report.notes) { [void]$md.AppendLine('- ' + $note) }
    [IO.File]::WriteAllText((Join-Path $OutDir 'winui-uia-session-conflict.summary.md'), $md.ToString(), (New-Object Text.UTF8Encoding($false)))

    [void]$script:logLines.Add('')
    [void]$script:logLines.Add('winui-uia-session-conflict: ' + $resultText + ' (' + $passed + ' passed / ' + $failed + ' failed)')
    [void]$script:logLines.Add('json: ' + (Join-Path $OutDir 'winui-uia-session-conflict.json'))
    [IO.File]::WriteAllLines((Join-Path $OutDir 'winui-uia-session-conflict.log'), @($script:logLines.ToArray()), (New-Object Text.UTF8Encoding($false)))
}

exit $script:exitCode
