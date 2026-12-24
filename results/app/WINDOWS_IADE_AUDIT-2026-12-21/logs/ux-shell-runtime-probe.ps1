$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$exe = 'D:\NinFenz\app\windows\src\NFStudio.App\bin\x64\Release\net8.0-windows10.0.19041.0\NFStudio.App.exe'
$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = $exe
$psi.UseShellExecute = $false
$psi.Environment['NF_CORE_DLL'] = 'D:\NinFenz\app\core\target\release\nf_app_core.dll'
$p = [System.Diagnostics.Process]::Start($psi)
$hwnd = [IntPtr]::Zero
for ($i=0; $i -lt 60 -and $hwnd -eq [IntPtr]::Zero; $i++) { Start-Sleep -Milliseconds 500; $p.Refresh(); $hwnd = $p.MainWindowHandle }
Write-Output "STARTED pid=$($p.Id) hwnd=$hwnd"
if ($hwnd -eq [IntPtr]::Zero) { try { $p.Kill() } catch {}; exit 2 }
$root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
$script:root = $root
function ById([string]$id) {
  $c = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::AutomationIdProperty, $id)
  $e = $script:root.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $c)
  if ($null -ne $e) { return $e }
  try {
    $all = $script:root.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
    foreach ($x in $all) { if ($x.Current.AutomationId -eq $id) { return $x } }
  } catch {}
  return $null
}
function TextOf([string]$id) { $e = ById $id; if ($null -eq $e) { return '<missing>' }; return $e.Current.Name }
function InvokeEl($e) { $pat = $e.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern); $pat.Invoke() }
for ($w=0; $w -lt 60 -and (ById 'ModeBox') -eq $null; $w++) { Start-Sleep -Milliseconds 300 }
Write-Output "rootName=$($root.Current.Name) modeBoxExists=$((ById 'ModeBox') -ne $null)"
Write-Output "primaryPanel=$((ById 'PrimaryNavPanel') -ne $null) expertToggle=$((ById 'ExpertWorkbenchToggle') -ne $null) searchHint=$((ById 'GlobalSearchHint') -ne $null)"
$primary = ById 'PrimaryNavPanel'
if ($primary -ne $null) {
  $btns = $primary.FindAll([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)))
  $names = @(); foreach ($b in $btns) { $names += $b.Current.Name }
  Write-Output ("primaryCount=" + $btns.Count + " names=" + ($names -join ' | '))
}
$mode = ''
for ($i=0; $i -lt 40; $i++) { Start-Sleep -Milliseconds 500; $mode = TextOf 'ModeText'; if ($mode -match 'ABI' -or $mode -match 'Degraded' -or $mode -match '不可用') { break } }
Write-Output "modeTextUponReady=$mode"
Write-Output "recentHeader=$(TextOf 'RecentHeaderText')"
$recent = ById 'RecentPanel'
if ($recent -ne $null) {
  $links = $recent.FindAll([System.Windows.Automation.TreeScope]::Children, [System.Windows.Automation.Condition]::TrueCondition)
  $rn = @(); foreach ($l in $links) { $rn += $l.Current.Name }
  Write-Output ("recentCount=" + $links.Count + " names=" + ($rn -join ' | '))
}
# switch ModeBox to Quick using UIA selection
$mb = ById 'ModeBox'
if ($mb -ne $null) {
  $ec = $mb.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern)
  $ec.Expand(); Start-Sleep -Milliseconds 600
  $quickCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty, 'Quick')
  $qi = [System.Windows.Automation.AutomationElement]::RootElement.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $quickCond)
  if ($null -eq $qi) { $qi = $mb.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $quickCond) }
  if ($qi -ne $null) {
    $sip = $qi.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern); $sip.Select(); Start-Sleep -Milliseconds 600
    Write-Output "afterQuickModeText=$(TextOf 'ModeText')"
  } else { Write-Output 'quickItem=missing' }
  try { $ec.Collapse() } catch {}
} else { Write-Output 'modeBox=missing' }
# open global search via hint
$hint = ById 'GlobalSearchHint'
if ($hint -ne $null) {
  InvokeEl $hint; Start-Sleep -Milliseconds 900
  Write-Output "searchOverlayBox=$((ById 'GlobalSearchBox') -ne $null) meta=$(TextOf 'GlobalSearchMeta')"
  $list = ById 'GlobalSearchList'
  if ($list -ne $null) {
    $items = $list.FindAll([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::ListItem)))
    $names = @(); foreach ($it in $items) { $names += $it.Current.Name }
    Write-Output ("searchListItems=" + $items.Count + " names=" + (($names | Select-Object -First 12) -join ' | '))
  }
}
# toggle search closed via same hint is not possible while covered; use expert toggle then check expert panel
$toggle = ById 'ExpertWorkbenchToggle'
if ($toggle -ne $null) {
  InvokeEl $toggle; Start-Sleep -Milliseconds 900
  $expert = ById 'ExpertWorkbenchPanel'
  Write-Output "expertPanel=$($expert -ne $null) ordersNavVisible=$((ById 'OrdersNav') -ne $null)"
  if ($expert -ne $null) {
    $bs = $expert.FindAll([System.Windows.Automation.TreeScope]::Descendants, (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)))
    Write-Output ("expertButtonsFound=" + $bs.Count)
  }
}
Start-Sleep -Milliseconds 300
try { $p.CloseMainWindow() | Out-Null } catch {}
Start-Sleep -Milliseconds 800
if (-not $p.HasExited) { try { $p.Kill() } catch {} }
Write-Output "ALIVE_AT_END=$(-not $p.HasExited)"
