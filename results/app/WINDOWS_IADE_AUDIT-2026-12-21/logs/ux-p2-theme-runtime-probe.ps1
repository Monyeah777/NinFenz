$ErrorActionPreference = 'Continue'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$exe = 'D:\NinFenz\app\windows\src\NFStudio.App\bin\x64\Release\net8.0-windows10.0.19041.0\NFStudio.App.exe'
$dataRoot = 'D:\NinFenz\.nf-cache\ux-p2-theme-probe-data'
$coreDll = 'D:\NinFenz\app\core\target\release\nf_app_core.dll'
if (Test-Path $dataRoot) { Remove-Item -Recurse -Force $dataRoot }
New-Item -ItemType Directory -Path $dataRoot -Force | Out-Null
$settingsPath = Join-Path $dataRoot 'settings.json'
Set-Content -Path $settingsPath -Value '{"ShowAuditSurface":false,"RecentPages":[],"HomeOnboardingDone":true}' -Encoding ASCII
$proc = $null
$root = $null
function Start-App {
  $psi = New-Object System.Diagnostics.ProcessStartInfo
  $psi.FileName = $exe
  $psi.UseShellExecute = $false
  $psi.Environment['NFSTUDIO_HOME'] = $dataRoot
  $psi.Environment['NF_CORE_DLL'] = $coreDll
  $script:proc = [System.Diagnostics.Process]::Start($psi)
  $hwnd = [IntPtr]::Zero
  for ($i=0; $i -lt 100 -and $hwnd -eq [IntPtr]::Zero; $i++) { Start-Sleep -Milliseconds 500; $script:proc.Refresh(); $hwnd = $script:proc.MainWindowHandle }
  Write-Host ('started pid=' + $script:proc.Id + ' hwnd=' + $hwnd)
  if ($hwnd -eq [IntPtr]::Zero) { return $false }
  $script:root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
  return $true
}
function Stop-App { if ($script:proc -ne $null) { try { $script:proc.Kill() } catch {}; Start-Sleep -Milliseconds 700 } }
function Cond-Id([string]$id) { return New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::AutomationIdProperty, $id) }
function ById($r, [string]$id) { return $r.FindFirst([System.Windows.Automation.TreeScope]::Descendants, (Cond-Id $id)) }
function Wait-Id($r, [string]$id, [int]$loops=60) { for ($i=0; $i -lt $loops; $i++) { $e = ById $r $id; if ($null -ne $e) { return $e }; Start-Sleep -Milliseconds 300 }; return $null }
function Find-ButtonNamed($r, [string]$name) {
  $ct = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
  $nm = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty, $name)
  $cond = New-Object System.Windows.Automation.AndCondition($ct, $nm)
  $all = $r.FindAll([System.Windows.Automation.TreeScope]::Descendants, $cond)
  foreach ($e in $all) { if (-not $e.Current.IsOffscreen) { return $e } }
  if ($all.Count -gt 0) { return $all[0] }
  return $null
}
function Invoke-El($el, [string]$label) {
  if ($null -eq $el) { Write-Host ($label + '_missing=true'); return $false }
  try { $p = $el.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern); $p.Invoke(); Write-Host ($label + '_invoked=true'); return $true }
  catch { Write-Host ($label + '_invoke_failed=' + $_.Exception.Message); return $false }
}
function Wait-ButtonNamed($r, [string]$name, [int]$loops=80) {
  for ($i=0; $i -lt $loops; $i++) { $b = Find-ButtonNamed $r $name; if ($null -ne $b) { return $b }; Start-Sleep -Milliseconds 300 }
  return $null
}
function Dump-Buttons($r) {
  $all = $r.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
  $names = @()
  foreach ($e in $all) { if ($e.Current.ControlType.ProgrammaticName -eq 'ControlType.Button' -and -not $e.Current.IsOffscreen) { $names += $e.Current.Name } }
  Write-Host ('visible_button_names=' + (($names | Select-Object -First 30) -join ' | '))
}
function Open-NavItem([string]$name) {
  $b = Wait-ButtonNamed $script:root $name 6
  if ($null -eq $b) {
    $toggle = Wait-Id $script:root 'NavToggleButton' 20
    if ($null -ne $toggle) {
      Invoke-El $toggle 'nav_toggle' | Out-Null
      Start-Sleep -Milliseconds 700
      $b = Wait-ButtonNamed $script:root $name 20
    }
  }
  return $b
}
function Open-Settings {
  $nav = Open-NavItem '设置'
  if ($null -eq $nav) { Write-Host 'settings_nav_missing=true'; Dump-Buttons $script:root; return $false }
  $p = $nav.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
  $p.Invoke()
  Write-Host 'settings_nav_invoked=true'
  $tb = Wait-Id $script:root 'ThemeBox' 80
  Write-Host ('theme_box_found=' + ($null -ne $tb))
  if ($null -eq $tb) { Dump-Names $script:root }
  return ($null -ne $tb)
}
function Dump-Names($r) {
  $all = $r.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
  $rows = @()
  foreach ($e in $all) {
    $id = $e.Current.AutomationId
    $nm = $e.Current.Name
    if ($id -match 'Theme|Appearance|Settings|Font|Motion|Density' -or $nm -match '主题|外观|字体|动效|密度') { $rows += ($e.Current.ControlType.ProgrammaticName + '|' + $id + '|' + $nm) }
  }
  Write-Host ('dump_count=' + $all.Count)
  Write-Host ('dump_rows=' + (($rows | Select-Object -First 40) -join ' ;; '))
}
function Combo-Selection($r, [string]$id) {
  $c = ById $r $id
  if ($null -eq $c) { return '<missing>' }
  try { $sp = $c.GetCurrentPattern([System.Windows.Automation.SelectionPattern]::Pattern); $sel = $sp.Current.GetSelection(); if ($sel.Length -gt 0) { return $sel[0].Current.Name }; return '<none>' }
  catch { return '<err:' + $_.Exception.Message + '>' }
}
function Select-ComboItem($r, [string]$id, [string]$itemName) {
  $combo = ById $r $id
  if ($null -eq $combo) { Write-Host ('combo_missing=' + $id); return $false }
  $ec = $null
  try { $ec = $combo.GetCurrentPattern([System.Windows.Automation.ExpandCollapsePattern]::Pattern); $ec.Expand(); Start-Sleep -Milliseconds 600 } catch { Write-Host ('expand_failed=' + $id + ' ' + $_.Exception.Message) }
  $ct = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::ListItem)
  $nm = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty, $itemName)
  $cond = New-Object System.Windows.Automation.AndCondition($ct, $nm)
  $it = $combo.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cond)
  if ($null -eq $it) { $it = $r.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cond) }
  if ($null -eq $it) { $it = [System.Windows.Automation.AutomationElement]::RootElement.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cond) }
  if ($null -eq $it) { Write-Host ('item_missing=' + $id + ':' + $itemName); if ($null -ne $ec) { try { $ec.Collapse() } catch {} }; return $false }
  try { $si = $it.GetCurrentPattern([System.Windows.Automation.SelectionItemPattern]::Pattern); $si.Select(); Start-Sleep -Milliseconds 500; Write-Host ('selected=' + $id + ':' + $itemName) }
  catch { Write-Host ('select_failed=' + $id + ' ' + $_.Exception.Message); return $false }
  if ($null -ne $ec) { try { $ec.Collapse() } catch {} }
  return $true
}
function Read-Settings { try { return Get-Content $settingsPath -Raw | ConvertFrom-Json } catch { return $null } }

Write-Output '=== PHASE A: first launch (fresh settings) ==='
if (-not (Start-App)) { Write-Output 'start_failed=true'; exit 2 }
$opened = Open-Settings
if (-not $opened) { Stop-App; exit 3 }
Start-Sleep -Milliseconds 800
Write-Output ('initial_theme_selection=' + (Combo-Selection $root 'ThemeBox'))
Write-Output ('initial_density_selection=' + (Combo-Selection $root 'AppearanceDensityBox'))
Write-Output ('initial_motion_selection=' + (Combo-Selection $root 'AppearanceMotionBox'))
$fsv = ById $root 'AppearanceFontScaleValue'
if ($null -ne $fsv) { Write-Output ('initial_font_scale_readout=' + $fsv.Current.Name) } else { Write-Output 'initial_font_scale_readout=<missing>' }

$okTheme = Select-ComboItem $root 'ThemeBox' 'Dark'
Start-Sleep -Milliseconds 700
$s1 = Read-Settings
Write-Output ('theme_persisted=' + ($s1.Theme -eq 'Dark') + ' value=' + $s1.Theme)

$okDensity = Select-ComboItem $root 'AppearanceDensityBox' '紧凑'
Start-Sleep -Milliseconds 700
$s2 = Read-Settings
Write-Output ('density_persisted=' + ($s2.Density -eq 'Compact') + ' value=' + $s2.Density)

$inc = ById $root 'AppearanceFontScaleIncrease'
Invoke-El $inc 'font_inc_1' | Out-Null
Start-Sleep -Milliseconds 800
$inc = ById $root 'AppearanceFontScaleIncrease'
Invoke-El $inc 'font_inc_2' | Out-Null
Start-Sleep -Milliseconds 1100
$s3 = Read-Settings
$fsv = ById $root 'AppearanceFontScaleValue'
Write-Output ('font_scale_persisted=' + ($s3.FontScalePercent -eq 120) + ' value=' + $s3.FontScalePercent)
if ($null -ne $fsv) { Write-Output ('font_scale_readout=' + $fsv.Current.Name) }

$okMotion = Select-ComboItem $root 'AppearanceMotionBox' '减少动效'
Start-Sleep -Milliseconds 900
$s4 = Read-Settings
Write-Output ('motion_persisted=' + ($s4.Motion -eq 'Reduce') + ' value=' + $s4.Motion)
Write-Output ('theme_clicked=' + $okTheme + ' density_clicked=' + $okDensity + ' motion_clicked=' + $okMotion)
$fsvAfter = ById $root 'AppearanceFontScaleValue'
if ($null -ne $fsvAfter) { Write-Output ('font_scale_readout_after=' + $fsvAfter.Current.Name) }

Write-Output '=== reload: navigate away and back ==='
$homeBtn = Open-NavItem '主页'
Invoke-El $homeBtn 'home_nav' | Out-Null
Start-Sleep -Milliseconds 1200
$opened2 = Open-Settings
Start-Sleep -Milliseconds 900
Write-Output ('reloaded_theme_selection=' + (Combo-Selection $root 'ThemeBox'))
Write-Output ('reloaded_density_selection=' + (Combo-Selection $root 'AppearanceDensityBox'))
Write-Output ('reloaded_motion_selection=' + (Combo-Selection $root 'AppearanceMotionBox'))
$fsv2 = ById $root 'AppearanceFontScaleValue'
if ($null -ne $fsv2) { Write-Output ('reloaded_font_scale_readout=' + $fsv2.Current.Name) }
Stop-App

Write-Output '=== PHASE B: second launch with persisted settings.json ==='
$before = Read-Settings
Write-Output ('persisted_file_theme=' + $before.Theme + ' density=' + $before.Density + ' font=' + $before.FontScalePercent + ' motion=' + $before.Motion)
if (-not (Start-App)) { Write-Output 'second_start_failed=true'; exit 4 }
$opened3 = Open-Settings
if (-not $opened3) { Stop-App; exit 5 }
Start-Sleep -Milliseconds 1000
Write-Output ('restart_theme_selection=' + (Combo-Selection $root 'ThemeBox'))
Write-Output ('restart_density_selection=' + (Combo-Selection $root 'AppearanceDensityBox'))
Write-Output ('restart_motion_selection=' + (Combo-Selection $root 'AppearanceMotionBox'))
$fsv3 = ById $root 'AppearanceFontScaleValue'
if ($null -ne $fsv3) { Write-Output ('restart_font_scale_readout=' + $fsv3.Current.Name) }
$after = Read-Settings
Write-Output ('restart_settings_unchanged=' + (($after.Theme -eq $before.Theme) -and ($after.Density -eq $before.Density) -and ($after.FontScalePercent -eq $before.FontScalePercent) -and ($after.Motion -eq $before.Motion)))
Stop-App
Write-Output 'probe_done=true'
