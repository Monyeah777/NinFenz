# UX P1-2 real-window UIA + keyboard injection smoke (Windows PowerShell 5.1, UTF-8 BOM).
# Requires: built Release x64 NFStudio.App.exe, app/core/target/release/nf-app-core.exe, a real desktop.
# It seeds a throwaway data root (under .nf-logs), drives the real window through UIA and SendKeys:
#   Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z on a seeded action journal (target bytes change),
#   text-box focus must NOT trigger the shell undo,
#   Ctrl+S on MyActions (my-action-save), Workbench (iade-update-block), Share (share/*.md),
#   OrdersGoal (order-proposal-edit in-memory proposal; page-local status only, no ShellSaveText claim).
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName System.Windows.Forms
Add-Type -Namespace Native.Uxp12 -Name Input -MemberDefinition '
[DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
[DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
[DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint processId);
[DllImport("user32.dll")] public static extern bool AttachThreadInput(uint idAttach, uint idAttachTo, bool fAttach);
[DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
[DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr hWnd);
[DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
'
$repo = Split-Path -Parent $PSScriptRoot
$exe = Join-Path $repo "app\windows\src\NFStudio.App\bin\x64\Release\net8.0-windows10.0.19041.0\NFStudio.App.exe"
$coreExe = Join-Path $repo "app\core\target\release\nf-app-core.exe"
$dataRoot = Join-Path $repo ".nf-logs\ux-p12-uia-data"
if (-not (Test-Path $exe)) { Write-Output ("missing exe: " + $exe); exit 2 }
if (-not (Test-Path $coreExe)) { Write-Output ("missing core: " + $coreExe); exit 2 }
if (Test-Path $dataRoot) { Remove-Item -Recurse -Force $dataRoot }
New-Item -ItemType Directory -Path $dataRoot -Force | Out-Null
Set-Content -Path (Join-Path $dataRoot "settings.json") -Value '{"HomeOnboardingDone":true}' -Encoding UTF8

$failures = New-Object System.Collections.ArrayList
function Check([bool]$ok, [string]$label) {
  if ($ok) { Write-Output ("PASS: " + $label) } else { [void]$script:failures.Add($label); Write-Output ("FAIL: " + $label) }
}
function Invoke-Core([string]$op, [hashtable]$req) {
  $json = $req | ConvertTo-Json -Depth 16 -Compress
  $out = $json | & $coreExe $op --in -
  if ($LASTEXITCODE -ne 0) { Write-Output ("core exit " + $LASTEXITCODE + " for " + $op); return $null }
  $env = ($out -join "`n") | ConvertFrom-Json
  if (-not $env.ok) { Write-Output ("core op failed: " + $op + " " + $env.error.code + " " + $env.error.message); return $null }
  return $env.result
}

# --- fixtures: canonical nf-ai-doc/1 + one applied slot-edit; one IADE document ---
$docJson = '{"blocks":[{"id":"b_01","text":"Old paragraph one."},{"id":"b_02","text":"Old paragraph two."}],"schema":"nf-ai-doc/1","slots":[{"id":"SLT-01","text":"Old slot one."},{"id":"SLT-02","text":"Old slot two."}],"suggestions":[],"title":"V6-47 working document"}'
New-Item -ItemType Directory -Path (Join-Path $dataRoot "drafts") -Force | Out-Null
[IO.File]::WriteAllText((Join-Path $dataRoot "drafts\doc.json"), $docJson, (New-Object Text.UTF8Encoding($false)))
$preview = Invoke-Core "action-preview" @{ root=$dataRoot; kind="slot-edit"; target="drafts/doc.json"; args=@{ slot="SLT-01"; text="New slot one (uia)." }; actor=@{ agent="agent:uia"; model="model-a"; provider="acme" }; at="2026-12-26T10:00:00+08:00"; by="uia-harness" }
if ($null -eq $preview) { Write-Output "seed action-preview failed"; exit 2 }
$applied = Invoke-Core "action-apply" @{ root=$dataRoot; action_id=$preview.action_id; confirm=$true; by="uia-harness"; at="2026-12-26T10:01:00+08:00" }
if ($null -eq $applied) { Write-Output "seed action-apply failed"; exit 2 }
$iadeSeed = Invoke-Core "iade-import-text" @{ home=$dataRoot; name="uia-doc.md"; text="# UIA Doc`n`nFirst paragraph for Ctrl+S test.`n`nSecond paragraph.`n"; created_at="2026-12-26T10:02:00+08:00" }
if ($null -eq $iadeSeed) { Write-Output "seed iade-import-text failed"; exit 2 }
$blockId = $iadeSeed.blocks[0].id
$docPath = Join-Path $dataRoot "drafts\doc.json"
$blockFile = Get-ChildItem (Join-Path $dataRoot "iade\blocks") -File | Select-Object -First 1

$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = $exe; $psi.UseShellExecute = $false
$psi.Environment["NFSTUDIO_HOME"] = $dataRoot
$psi.Environment["NF_CORE_DLL"] = (Join-Path $repo "app\core\target\release\nf_app_core.dll")
$p = [System.Diagnostics.Process]::Start($psi)
$hwnd = [IntPtr]::Zero
for ($i = 0; $i -lt 100 -and $hwnd -eq [IntPtr]::Zero; $i++) { Start-Sleep -Milliseconds 500; $p.Refresh(); $hwnd = $p.MainWindowHandle }
Write-Output ("window hwnd=" + $hwnd + " title=" + $p.MainWindowTitle)
if ($hwnd -eq [IntPtr]::Zero) { Write-Output "no window"; exit 2 }
$root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)

function ById([string]$id) { $root.FindFirst([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::AutomationIdProperty, $id))) }
function WaitId([string]$id, [int]$tries = 100) { for ($i = 0; $i -lt $tries; $i++) { $e = ById $id; if ($null -ne $e) { return $e }; Start-Sleep -Milliseconds 300 }; return $null }
function WaitUntil([scriptblock]$probe, [int]$tries = 100) { for ($i = 0; $i -lt $tries; $i++) { $v = & $probe; if ($v) { return $v }; Start-Sleep -Milliseconds 300 }; return $null }
function NameOf([string]$id) { $e = ById $id; if ($null -eq $e) { return "" }; return [string]$e.Current.Name }
function InvokeEl($e, [string]$label) { try { ($e.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)).Invoke() } catch { Write-Output ("invoke failed " + $label + ": " + $_.Exception.Message) } }
function FindButton([string]$name) { $all = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition); foreach ($e in $all) { if ($e.Current.Name -eq $name -and $e.Current.ControlType.ProgrammaticName -eq "ControlType.Button") { return $e } }; return $null }
function ToFront() {
  try { $fg = [Native.Uxp12.Input]::GetForegroundWindow(); if ($fg -eq $hwnd) { return }
    [uint32]$ft = 0; [Native.Uxp12.Input]::GetWindowThreadProcessId($fg, [ref]$ft) | Out-Null
    $me = [Native.Uxp12.Input]::GetCurrentThreadId()
    [Native.Uxp12.Input]::AttachThreadInput($ft, $me, $true) | Out-Null
    try { [Native.Uxp12.Input]::ShowWindow($hwnd, 9) | Out-Null; [Native.Uxp12.Input]::BringWindowToTop($hwnd) | Out-Null; [Native.Uxp12.Input]::SetForegroundWindow($hwnd) | Out-Null }
    finally { [Native.Uxp12.Input]::AttachThreadInput($ft, $me, $false) | Out-Null }
  } catch {}
  Start-Sleep -Milliseconds 200
}
function EnsureNavOpen() {
  if ($null -ne (ById "ExpertWorkbenchToggle") -or $null -ne (FindButton "工作台")) { return $true }
  $nt = ById "NavToggleButton"; if ($null -eq $nt) { return $false }
  InvokeEl $nt "NavToggleButton"; Start-Sleep -Milliseconds 500
  return ($null -ne (ById "ExpertWorkbenchToggle") -or $null -ne (FindButton "工作台"))
}
function OpenExpert() {
  if (-not (EnsureNavOpen)) { return $false }
  $tog = WaitId "ExpertWorkbenchToggle" 20; if ($null -eq $tog) { return $false }
  InvokeEl $tog "ExpertWorkbenchToggle"; Start-Sleep -Milliseconds 500
  return ($null -ne (ById "MyActionsNav"))
}
function SelectFirstListItem($list) {
  if ($null -eq $list) { return $null }
  $item = $list.FindFirst([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::ListItem)))
  if ($null -eq $item) { return $null }
  try { ($item.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern)).Select() } catch { Write-Output ("select failed: " + $_.Exception.Message) }
  return $item
}

try {
  [void](WaitId "ActionStatusText" 100)
  $ready = WaitUntil { (NameOf "ActionStatusText") -like "可撤销*" } 120
  Check ($null -ne $ready) "shell undo hint visible for seeded applied action"
  Check ((NameOf "ActionStatusText") -like "*编辑槽位*drafts/doc.json*") "shell undo hint names kind+target (no digest)"
  Check ((ById "UndoLink").Current.IsEnabled -and -not (ById "RedoLink").Current.IsEnabled) "undo enabled / redo disabled initially"

  ToFront
  [System.Windows.Forms.SendKeys]::SendWait("^z")
  [void](WaitUntil { (NameOf "ActionStatusText") -like "已撤销*" } 60)
  $afterUndo = Get-Content $docPath -Raw -Encoding UTF8
  Check ($afterUndo -match "Old slot one" -and $afterUndo -notmatch "New slot one") "Ctrl+Z reverted the live target file"
  Check ((NameOf "ActionStatusText") -like "*已撤销*编辑槽位*drafts/doc.json*") "Ctrl+Z shows undone state in ShellBar"
  Check ((-not (ById "UndoLink").Current.IsEnabled) -and (ById "RedoLink").Current.IsEnabled) "after Ctrl+Z undo disabled / redo enabled"
  [System.Windows.Forms.SendKeys]::SendWait("^y")
  [void](WaitUntil { (NameOf "ActionStatusText") -like "已重做*" } 60)
  $afterRedo = Get-Content $docPath -Raw -Encoding UTF8
  Check ($afterRedo -match "New slot one \(uia\)") "Ctrl+Y re-applied the target bytes"
  Check ((ById "UndoLink").Current.IsEnabled -and -not (ById "RedoLink").Current.IsEnabled) "after Ctrl+Y applied again"
  [System.Windows.Forms.SendKeys]::SendWait("^z")
  [void](WaitUntil { (NameOf "ActionStatusText") -like "已撤销*" } 60)
  [System.Windows.Forms.SendKeys]::SendWait("^+z")
  [void](WaitUntil { (NameOf "ActionStatusText") -like "已重做*" } 60)
  $afterShiftRedo = Get-Content $docPath -Raw -Encoding UTF8
  Check ($afterShiftRedo -match "New slot one \(uia\)") "Ctrl+Shift+Z redoes the undone action"

  # ---- MyActions: text-box focus must not shell-undo; Ctrl+S = my-action-save ----
  if (-not (OpenExpert)) { throw "expert workbench did not open" }
  $ma = WaitId "MyActionsNav" 40; if ($null -eq $ma) { throw "MyActionsNav missing" }
  InvokeEl $ma "MyActionsNav"
  $spec = WaitId "SpecBox" 100; if ($null -eq $spec) { throw "SpecBox missing after nav" }
  $specJson = Get-Content (Join-Path $repo "app\fixtures\my-action\read-proof.json") -Raw -Encoding UTF8
  ($spec.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)).SetValue($specJson)
  Start-Sleep -Milliseconds 500
  Check ((NameOf "ShellSaveText") -eq "未保存的修改") "MyActions edit reports Dirty via ShellSaveText"
  $reason = ById "ReasonBox"; ($reason.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)).SetValue("uia ctrl-s save")
  $chk = ById "ConfirmCheck"; ($chk.GetCurrentPattern([System.Windows.Automation.TogglePattern]::Pattern)).Toggle() | Out-Null
  try { $spec.SetFocus() } catch {}; ToFront; Start-Sleep -Milliseconds 300
  [System.Windows.Forms.SendKeys]::SendWait("^z"); Start-Sleep -Milliseconds 900
  $docAfterTextUndo = Get-Content $docPath -Raw -Encoding UTF8
  Check ($docAfterTextUndo -match "New slot one \(uia\)") "Ctrl+Z inside a focused TextBox does not shell-undo the journal target"
  Check ((NameOf "ActionStatusText") -like "可撤销*") "text-box Ctrl+Z leaves shell undo state applied"
  ($spec.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)).SetValue($specJson); Start-Sleep -Milliseconds 400
  try { $spec.SetFocus() } catch {}; ToFront; Start-Sleep -Milliseconds 200
  [System.Windows.Forms.SendKeys]::SendWait("^s")
  [void](WaitUntil { (NameOf "ShellSaveText") -like "已保存：read-proof*" } 50)
  Check ((NameOf "ResultText") -match "my-action save .*read-proof") "Ctrl+S on MyActions ran my-action-save"
  Check ((NameOf "ShellSaveText") -eq "已保存：read-proof") "ShellSaveText shows MyActions saved result"
  $maFiles = @(Get-ChildItem (Join-Path $dataRoot "my-actions\actions") -File -ErrorAction SilentlyContinue)
  Check ($maFiles.Count -eq 1) "my-action-save wrote the real action file"

  # ---- Workbench: navigate (also checks stale shell save text is cleared) ----
  if (-not (EnsureNavOpen)) { throw "nav drawer did not open" }
  $wbBtn = FindButton "工作台"; if ($null -eq $wbBtn) { throw "workbench nav button missing" }
  InvokeEl $wbBtn "nav workbench"
  $dl = WaitId "DocList" 100; if ($null -eq $dl) { throw "DocList missing" }
  Start-Sleep -Milliseconds 700
  Check ($null -eq (ById "ShellSaveText")) "navigating to another page clears the previous page save state"
  $di = SelectFirstListItem $dl; Start-Sleep -Milliseconds 900
  $bl = WaitId "BlockList" 40
  $bi = SelectFirstListItem $bl; Start-Sleep -Milliseconds 900
  $bt = ById "BlockText"; if ($null -eq $bt) { throw "BlockText missing" }
  ($bt.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)).SetValue("Updated by real Ctrl+S UIA.")
  try { $bt.SetFocus() } catch {}; ToFront; Start-Sleep -Milliseconds 200
  [System.Windows.Forms.SendKeys]::SendWait("^s")
  [void](WaitUntil { (NameOf "ShellSaveText") -like "已保存：*" } 50)
  Check ((NameOf "ShellSaveText") -eq ("已保存：" + $blockId)) "Workbench Ctrl+S saved the selected block"
  $blockTextOnDisk = Get-Content $blockFile.FullName -Raw -Encoding UTF8
  Check ($blockTextOnDisk -match "Updated by real Ctrl\+S UIA") "iade-update-block wrote the new block text to disk"
  Check ((NameOf "LeftStatus") -ne "") "Workbench status line is visible after save"

  # ---- Editor build -> Share -> Ctrl+S saves a real share/*.md ----
  if (-not (OpenExpert)) { throw "expert workbench did not open (editor)" }
  $ed = FindButton "Editor"; if ($null -eq $ed) { throw "Editor button missing" }
  InvokeEl $ed "open Editor"
  $tb = WaitId "TextBox" 100; $title = WaitId "TitleBox" 100; if ($null -eq $tb -or $null -eq $title) { throw "Editor controls missing" }
  $docText = "# Share test`n`nThis is a real assembled markdown body for Ctrl+S save."
  ($title.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)).SetValue("Share UIA")
  ($tb.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)).SetValue($docText)
  Start-Sleep -Milliseconds 400
  InvokeEl (ById "BuildButton") "BuildButton"
  $built = WaitUntil { (NameOf "StatusText") -like "*装配完成*" } 50
  Check ($null -ne $built) "Editor build populated the real workbench markdown"
  if (-not (OpenExpert)) { throw "expert workbench did not open (share)" }
  $sh = WaitId "ShareNav" 40; if ($null -eq $sh) { throw "ShareNav missing" }
  InvokeEl $sh "open Share"
  $copy = WaitId "CopyButton" 100; if ($null -eq $copy) { throw "SharePage did not load" }
  Check ($null -eq (ById "ShellSaveText")) "Share page starts without a stale save state"
  try { $copy.SetFocus() } catch {}; ToFront; Start-Sleep -Milliseconds 200
  [System.Windows.Forms.SendKeys]::SendWait("^s")
  [void](WaitUntil { (NameOf "StatusText") -like "已保存 *" } 50)
  $shareFiles = @(Get-ChildItem (Join-Path $dataRoot "share") -File -ErrorAction SilentlyContinue)
  Check ($shareFiles.Count -eq 1 -and $shareFiles[0].Extension -eq ".md") "Share Ctrl+S wrote share/*.md"
  if ($shareFiles.Count -ge 1) { Check ((Get-Content $shareFiles[0].FullName -Raw -Encoding UTF8) -match "real assembled markdown") "share markdown contains the assembled body" }
  Check ((NameOf "ShellSaveText") -eq ("已保存：" + $shareFiles[0].Name)) "ShellSaveText shows the saved share file name"

  # ---- OrdersGoal: Ctrl+S = SaveStatement (order-proposal-edit, in-memory proposal) ----
  if (-not (EnsureNavOpen)) { throw "nav drawer did not open (orders)" }
  $ob = FindButton "生产单"; if ($null -eq $ob) { throw "orders nav button missing" }
  InvokeEl $ob "nav orders"; Start-Sleep -Milliseconds 700
  $toggle = WaitId "FromGoalToggleButton" 100; if ($null -eq $toggle) { throw "FromGoalToggleButton missing" }
  InvokeEl $toggle "open goal panel"; Start-Sleep -Milliseconds 400
  $sp = WaitId "FromGoalSamplePathBox" 40; $specp = WaitId "FromGoalSpecPathBox" 40; $canp = ById "FromGoalCandidatesPathBox"
  if ($null -eq $sp -or $null -eq $specp) { throw "goal path boxes missing" }
  Check ($null -ne (WaitId "FromGoalSaveStatementButton" 20)) "OrdersGoal save statement button is present"
  ($sp.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)).SetValue((Join-Path $repo "app\fixtures\goal\sample.md"))
  ($specp.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)).SetValue((Join-Path $repo "app\fixtures\goal\spec.json"))
  if ($null -ne $canp) { ($canp.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)).SetValue((Join-Path $repo "app\fixtures\goal\candidates.json")) }
  InvokeEl (ById "FromGoalAnalyzeButton") "analyze goal"; Start-Sleep -Milliseconds 1500
  $reqList = ById "FromGoalRequirementsList"
  $reqItem = SelectFirstListItem $reqList; if ($null -eq $reqItem) { throw "goal requirement list has no items" }
  Start-Sleep -Milliseconds 600
  $edit = ById "FromGoalEditStatementBox"; if ($null -eq $edit) { throw "FromGoalEditStatementBox missing" }
  ($edit.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)).SetValue("Rewritten requirement for Ctrl+S UIA.")
  Check ($null -eq (ById "ShellSaveText")) "OrdersGoal has no durable shell save state before/after in-memory proposal edits"
  try { $edit.SetFocus() } catch {}; ToFront; Start-Sleep -Milliseconds 200
  [System.Windows.Forms.SendKeys]::SendWait("^s")
  $savedGoal = WaitUntil { (NameOf "FromGoalStatusText") -like "已改写 *" } 50
  Check ($null -ne $savedGoal) "Ctrl+S on OrdersGoal ran the same save-statement path as the button"
  $req2 = ById "FromGoalRequirementsList"
  $row2 = $req2.FindFirst([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::ListItem)))
  Check ($null -ne $row2 -and $row2.Current.Name -match "Rewritten requirement for Ctrl\+S UIA") "goal requirement row reflects the edited statement"
  Check ($null -eq (ById "ShellSaveText")) "OrdersGoal proposal edit does not claim a durable saved state in ShellSaveText"
}
catch {
  [void]$failures.Add("exception: " + $_.Exception.Message)
  Write-Output ("FAIL: exception: " + $_.Exception.Message)
}
finally {
  try { if ($null -ne $p -and -not $p.HasExited) { $p.CloseMainWindow() | Out-Null; Start-Sleep -Milliseconds 800 } } catch {}
  try { if ($null -ne $p -and -not $p.HasExited) { $p.Kill() } } catch {}
}
if ($failures.Count -gt 0) { Write-Output ("uia-p12: FAIL " + ($failures -join " | ")); exit 1 }
Write-Output "uia-p12: PASS"
exit 0