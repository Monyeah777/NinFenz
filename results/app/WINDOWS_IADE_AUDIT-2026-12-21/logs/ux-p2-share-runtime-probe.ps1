$ErrorActionPreference = 'Continue'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$exe = 'D:\NinFenz\ux-p2-share-out\NFStudio.App.exe'
$dataRoot = 'D:\NinFenz\ux-p2-share-probe-data'
if (Test-Path $dataRoot) { Remove-Item -Recurse -Force $dataRoot }
New-Item -ItemType Directory -Path $dataRoot -Force | Out-Null
Set-Content -Path (Join-Path $dataRoot 'settings.json') -Value '{"ShowAuditSurface":false,"RecentPages":[],"HomeOnboardingDone":true,"ScreenshotMode":false}' -Encoding ASCII
$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = $exe
$psi.UseShellExecute = $false
$psi.Environment['NFSTUDIO_HOME'] = $dataRoot
$psi.Environment['NF_CORE_DLL'] = 'D:\NinFenz\app\core\target\release\nf_app_core.dll'
$proc = [System.Diagnostics.Process]::Start($psi)
$hwnd = [IntPtr]::Zero
for ($i=0; $i -lt 80 -and $hwnd -eq [IntPtr]::Zero; $i++) { Start-Sleep -Milliseconds 500; $proc.Refresh(); $hwnd = $proc.MainWindowHandle }
Write-Output ('started pid=' + $proc.Id + ' hwnd=' + $hwnd)
if ($hwnd -eq [IntPtr]::Zero) { try { $proc.Kill() } catch {}; exit 2 }
$root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
function Desc($r) { return $r.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition) }
function ById($r, [string]$id) {
  $c = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::AutomationIdProperty, $id)
  return $r.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $c)
}
function AllNames($r) { return ((Desc $r | ForEach-Object { $_.Current.Name }) -join ' || ') }
function FindButton($r, [string]$name) {
  foreach ($e in (Desc $r)) {
    $ct = $e.Current.ControlType.ProgrammaticName
    if (($ct -eq 'ControlType.Button' -or $ct -eq 'ControlType.Hyperlink') -and $e.Current.Name -eq $name) { return $e }
  }
  return $null
}
function ClickElem($e) {
  if ($null -eq $e) { return $false }
  try { $e.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); return $true } catch { return $false }
}
function ClickId($r, [string]$id) { return (ClickElem (ById $r $id)) }
function ClickNamed($r, [string]$name) { return (ClickElem (FindButton $r $name)) }
for ($w=0; $w -lt 100 -and (ById $root 'ScreenshotModeLink') -eq $null; $w++) { Start-Sleep -Milliseconds 300 }
Start-Sleep -Milliseconds 1500
$opened = ClickId $root 'NavToggleButton'
Start-Sleep -Milliseconds 700
for ($w=0; $w -lt 60; $w++) { $m = ById $root 'ModeText'; if ($m -ne $null -and $m.Current.Name.Contains('ABI')) { break }; Start-Sleep -Milliseconds 500 }
$n0 = AllNames $root
$m0 = ById $root 'ModeText'
Write-Output ('drawer_open=' + $opened)
Write-Output ('before_link=' + ($null -ne (ById $root 'ScreenshotModeLink')))
Write-Output ('before_link_name=' + (ById $root 'ScreenshotModeLink').Current.Name)
Write-Output ('before_badge_absent=' + (-not $n0.Contains('截图模式 · 已隐藏证据与内部编号')))
Write-Output ('before_version_visible=' + ($null -ne (ById $root 'VersionText')))
Write-Output ('before_mode_has_abi=' + $(if ($null -ne $m0) { $m0.Current.Name.Contains('ABI') } else { $false }))
Write-Output ('before_mode_name=' + $(if ($null -ne $m0) { $m0.Current.Name.Replace([char]13,' ').Replace([char]10,' ') } else { '<null>' }))
Write-Output ('before_expert_toggle=' + ($null -ne (ById $root 'ExpertWorkbenchToggle')))
Write-Output ('before_primary_workbench_button=' + ($null -ne (FindButton $root '工作台')))
$closed = ClickId $root 'NavToggleButton'
Start-Sleep -Milliseconds 600
$toggle = ClickId $root 'ScreenshotModeLink'
Start-Sleep -Milliseconds 1300
$n1 = AllNames $root
$l1 = ById $root 'ScreenshotModeLink'
Write-Output ('toggle_on_invoked=' + $toggle)
Write-Output ('after_link_name=' + $(if ($null -ne $l1) { $l1.Current.Name } else { '<null>' }))
Write-Output ('after_badge_hidden_with_closed_drawer=' + (-not $n1.Contains('截图模式 · 已隐藏证据与内部编号')))
Write-Output ('after_home_still_visible=' + $n1.Contains('快速说明'))
$settings1 = Get-Content (Join-Path $dataRoot 'settings.json') -Raw | ConvertFrom-Json
Write-Output ('after_settings_screenshot=' + $settings1.ScreenshotMode)
$opened2 = ClickId $root 'NavToggleButton'
Start-Sleep -Milliseconds 700
$n1b = AllNames $root
$m1 = ById $root 'ModeText'
Write-Output ('on_drawer_open=' + $opened2)
Write-Output ('on_badge_present=' + $n1b.Contains('截图模式 · 已隐藏证据与内部编号'))
Write-Output ('on_version_hidden=' + ($null -eq (ById $root 'VersionText')))
Write-Output ('on_mode_no_abi=' + $(if ($null -ne $m1) { -not $m1.Current.Name.Contains('ABI') } else { $false }))
Write-Output ('on_mode_name=' + $(if ($null -ne $m1) { $m1.Current.Name.Replace([char]13,' ').Replace([char]10,' ') } else { '<null>' }))
Write-Output ('on_expert_toggle_hidden=' + ($null -eq (ById $root 'ExpertWorkbenchToggle')))
Write-Output ('on_primary_workbench_button=' + ($null -ne (FindButton $root '工作台')))
$orders = ClickNamed $root '生产单'
Start-Sleep -Milliseconds 1800
$n2 = AllNames $root
Write-Output ('orders_nav_invoked=' + $orders)
Write-Output ('orders_visible=' + ($n2.Contains('新建生产单') -and $n2.Contains('交付形态')))
Write-Output ('orders_address_hidden=' + ($null -eq (ById $root 'AddressBox')))
Write-Output ('orders_goal_hidden=' + ($null -eq (ById $root 'FromGoalToggleButton')))
Write-Output ('orders_search_visible=' + ($null -ne (ById $root 'SearchBox')))
$opened3 = ClickId $root 'NavToggleButton'
Start-Sleep -Milliseconds 700
$wb = ClickNamed $root '工作台'
Start-Sleep -Milliseconds 1800
$n3 = AllNames $root
Write-Output ('workbench_nav_invoked=' + $wb)
Write-Output ('mask_title=' + $n3.Contains('截图模式提示：当前页已隐藏'))
Write-Output ('mask_body=' + $n3.Contains('退出截图模式即可继续查看与编辑'))
Write-Output ('mask_exit_link=' + $n3.Contains('退出截图模式并恢复当前页'))
Write-Output ('masked_content_absent=' + ($null -eq (ById $root 'WorkspaceTitle')))
$exit = ClickNamed $root '退出截图模式并恢复当前页'
Start-Sleep -Milliseconds 1500
$n4 = AllNames $root
Write-Output ('mask_exit_invoked=' + $exit)
Write-Output ('after_exit_mask_gone=' + (-not $n4.Contains('此页在截图模式中已隐藏')))
Write-Output ('after_exit_content_visible=' + ($null -ne (ById $root 'WorkspaceTitle')))
Write-Output ('after_exit_badge_absent=' + (-not $n4.Contains('截图模式 · 已隐藏证据与内部编号')))
$settings2 = Get-Content (Join-Path $dataRoot 'settings.json') -Raw | ConvertFrom-Json
Write-Output ('after_exit_settings_screenshot=' + $settings2.ScreenshotMode)
$opened4 = ClickId $root 'NavToggleButton'
Start-Sleep -Milliseconds 700
$m4 = ById $root 'ModeText'
Write-Output ('exit_drawer_open=' + $opened4)
Write-Output ('after_exit_badge_absent_open=' + (-not (AllNames $root).Contains('截图模式 · 已隐藏证据与内部编号')))
Write-Output ('after_exit_version_visible=' + ($null -ne (ById $root 'VersionText')))
Write-Output ('after_exit_expert_toggle=' + ($null -ne (ById $root 'ExpertWorkbenchToggle')))
Write-Output ('after_exit_mode_has_abi=' + $(if ($null -ne $m4) { $m4.Current.Name.Contains('ABI') } else { $false }))
try { $proc.Kill() } catch {}
Start-Sleep -Milliseconds 500
try { Remove-Item -Recurse -Force $dataRoot } catch {}
Write-Output 'probe_done=true'