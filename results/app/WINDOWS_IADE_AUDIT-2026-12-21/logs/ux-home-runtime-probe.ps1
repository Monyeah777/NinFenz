$ErrorActionPreference = 'Continue'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$exe = 'D:\NinFenz\app\windows\src\NFStudio.App\bin\x64\Release\net8.0-windows10.0.19041.0\NFStudio.App.exe'
$logDir = 'D:\NinFenz\results\app\WINDOWS_IADE_AUDIT-2026-12-21\logs'
$dataRoot = 'D:\NinFenz\ux-home-probe-data2'

Write-Output "dataRoot=$dataRoot"

function Start-App {
  $psi = New-Object System.Diagnostics.ProcessStartInfo
  $psi.FileName = $exe
  $psi.UseShellExecute = $false
  $psi.Environment['NFSTUDIO_HOME'] = $dataRoot
  $psi.Environment['NF_CORE_DLL'] = 'D:\NinFenz\app\core\target\release\nf_app_core.dll'
  $proc = [System.Diagnostics.Process]::Start($psi)
  $hwnd = [IntPtr]::Zero
  for ($i=0; $i -lt 80 -and $hwnd -eq [IntPtr]::Zero; $i++) { Start-Sleep -Milliseconds 500; $proc.Refresh(); $hwnd = $proc.MainWindowHandle }
  return @{ Proc = $proc; Hwnd = $hwnd }
}
function ById($root, [string]$id) {
  $c = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::AutomationIdProperty, $id)
  $e = $root.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $c)
  return $e
}
function Desc($root) {
  return $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
}
function DumpHome($root, [string]$label) {
  $els = Desc $root
  $texts = @(); $buttons = @()
  foreach ($e in $els) {
    $ct = $e.Current.ControlType.ProgrammaticName
    if ($ct -eq 'ControlType.Text') { $texts += $e.Current.Name }
    if ($ct -eq 'ControlType.Button' -or $ct -eq 'ControlType.Hyperlink') { $buttons += ('[' + $ct.Replace('ControlType.','') + '] ' + $e.Current.Name) }
  }
  Write-Output "$label descendants=$($els.Count) texts=$($texts.Count) buttons=$($buttons.Count)"
  Write-Output ("  texts: " + (($texts | Select-Object -First 40) -join ' || '))
  Write-Output ("  buttons: " + (($buttons | Select-Object -First 25) -join ' || '))
}
function FindButton($root, [string]$name) {
  $els = Desc $root
  foreach ($e in $els) {
    if ($e.Current.ControlType.ProgrammaticName -eq 'ControlType.Button' -and $e.Current.Name -eq $name) { return $e }
  }
  return $null
}
function InvokeBtn($root, [string]$name, [string]$label) {
  $b = FindButton $root $name
  if ($null -eq $b) { Write-Output ("$label button='" + $name + "' MISSING"); return $false }
  try { $pat = $b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern); $pat.Invoke(); Write-Output ("$label invoked '" + $name + "'"); return $true }
  catch { Write-Output ("$label invoke FAILED '" + $name + "': " + $_.Exception.Message); return $false }
}

$run = Start-App
$p = $run.Proc; $hwnd = $run.Hwnd
Write-Output "STARTED pid=$($p.Id) hwnd=$hwnd"
if ($hwnd -eq [IntPtr]::Zero) { Write-Output 'no window'; try { $p.Kill() } catch {}; exit 2 }
$root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
Write-Output ("windowName=" + $root.Current.Name)
$dbg = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
Write-Output ("descendantCount=" + $dbg.Count)
$dbgNames = @(); foreach ($e in $dbg) { if ($dbgNames.Count -lt 12) { $dbgNames += ($e.Current.ControlType.ProgrammaticName + ':' + $e.Current.Name + ':' + $e.Current.AutomationId) } }; Write-Output ("firstDesc=" + ($dbgNames -join ' || '))
for ($w=0; $w -lt 80 -and (ById $root 'ModeBox') -eq $null; $w++) { Start-Sleep -Milliseconds 300 }
Start-Sleep -Milliseconds 800
$title = ById $root 'PageTitleText'
if ($null -ne $title) { Write-Output ("title.automationId=" + $title.Current.AutomationId + " name=" + $title.Current.Name) } else { Write-Output 'title missing' }
DumpHome $root 'initial'
Write-Output ("modeText=" + $(if ((ById $root 'ModeText') -ne $null) { (ById $root 'ModeText').Current.Name } else { '<missing>' }))
Write-Output ("onboardingStep1=" + ((DumpHome $root 'x') -match '第 1 步'))

# walk the 3-step tour
if (InvokeBtn $root '下一步' 'tour1') { Start-Sleep -Milliseconds 500; DumpHome $root 'after-step1' }
if (InvokeBtn $root '下一步' 'tour2') { Start-Sleep -Milliseconds 500; DumpHome $root 'after-step2' }
if (InvokeBtn $root '完成导览' 'tour3') { Start-Sleep -Milliseconds 600; DumpHome $root 'after-finish' }
$settingsPath = Join-Path $dataRoot 'settings.json'
if (Test-Path $settingsPath) { $s = Get-Content $settingsPath -Raw; Write-Output ("settingsHasOnboardingDone=" + ($s -match 'HomeOnboardingDone')) } else { Write-Output 'settings.json missing after tour' }

# wait for queue after core ready
for ($i=0; $i -lt 60; $i++) {
  $all = (Desc $root | ForEach-Object { $_.Current.Name }) -join ' '
  if ($all -match '待处理' -and $all -notmatch '正在读取') { break }
  Start-Sleep -Milliseconds 500
}
DumpHome $root 'after-core'

# sample create / clear
if (InvokeBtn $root '生成试用样例' 'sample-create') { Start-Sleep -Milliseconds 900; DumpHome $root 'after-sample-create' }
$status = ById $root 'StatusText'
if ($null -ne $status) { Write-Output ("sampleStatus=" + $status.Current.Name) }
if (InvokeBtn $root '清除试用样例' 'sample-clear') { Start-Sleep -Milliseconds 600; DumpHome $root 'after-sample-clear' }
if ($null -ne $status) { Write-Output ("clearStatus=" + $status.Current.Name) }

try { $p.CloseMainWindow() | Out-Null } catch {}
Start-Sleep -Milliseconds 900
if (-not $p.HasExited) { try { $p.Kill() } catch {} }
Write-Output "firstRunClosed=$($p.HasExited)"

# second run against the same data root: onboarding must not auto-show again
Start-Sleep -Milliseconds 500
$run2 = Start-App
$p2 = $run2.Proc; $hwnd2 = $run2.Hwnd
Write-Output "STARTED2 pid=$($p2.Id) hwnd=$hwnd2"
if ($hwnd2 -eq [IntPtr]::Zero) { Write-Output 'no window second run'; try { $p2.Kill() } catch {}; exit 3 }
$root2 = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd2)
for ($w=0; $w -lt 80 -and (ById $root2 'ModeBox') -eq $null; $w++) { Start-Sleep -Milliseconds 300 }
Start-Sleep -Milliseconds 900
$names = (Desc $root2 | ForEach-Object { $_.Current.Name }) -join ' '
Write-Output ('secondRunAutoTour=' + ($names -match '第 1 步，共 3 步'))
Write-Output ('secondRunReplayLink=' + ($names -match '重看 3 步导览'))
$title2 = ById $root2 'PageTitleText'
if ($null -ne $title2) { Write-Output ("secondRunTitle=" + $title2.Current.Name) }
try { $p2.CloseMainWindow() | Out-Null } catch {}
Start-Sleep -Milliseconds 800
if (-not $p2.HasExited) { try { $p2.Kill() } catch {} }
Write-Output 'PROBE_DONE'