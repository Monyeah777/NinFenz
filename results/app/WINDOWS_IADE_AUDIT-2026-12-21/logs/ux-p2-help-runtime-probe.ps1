$ErrorActionPreference = 'Continue'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$exe = 'D:\NinFenz\app\windows\src\NFStudio.App\bin\x64\Release\net8.0-windows10.0.19041.0\NFStudio.App.exe'
$dataRoot = 'D:\NinFenz\ux-p2-help-probe-data'
New-Item -ItemType Directory -Path $dataRoot -Force | Out-Null
Set-Content -Path (Join-Path $dataRoot 'settings.json') -Value '{"ShowAuditSurface":false,"RecentPages":[],"HomeOnboardingDone":true}' -Encoding ASCII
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
function FindNamed($r, [string]$name) {
  foreach ($e in (Desc $r)) {
    $ct = $e.Current.ControlType.ProgrammaticName
    if (($ct -eq 'ControlType.Button' -or $ct -eq 'ControlType.Hyperlink') -and $e.Current.Name -eq $name) { return $e }
  }
  return $null
}
function InvokeNamed($r, [string]$name, [string]$label) {
  $b = FindNamed $r $name
  if ($null -eq $b) { Write-Output ($label + '_missing=' + $name); return $false }
  try { $pat = $b.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern); $pat.Invoke(); Write-Output ($label + '_invoked=true'); return $true }
  catch { Write-Output ($label + '_invoke_failed=' + $_.Exception.Message); return $false }
}
for ($w=0; $w -lt 100 -and (ById $root 'HelpLink') -eq $null; $w++) { Start-Sleep -Milliseconds 300 }
Start-Sleep -Milliseconds 1200
$before = AllNames $root
Write-Output ('before_step1=' + $before.Contains('第 1 步，共 3 步'))
Write-Output ('before_replay_link=' + $before.Contains('重看 3 步导览'))
Write-Output ('before_inline_help=' + $before.Contains('快速说明'))
Write-Output ('before_inline_tip=' + $before.Contains('新建生产单，或者直接导入已有资料'))
Write-Output ('before_shell_help_link=' + ($null -ne (ById $root 'HelpLink')))
$hl = ById $root 'HelpLink'
if ($null -ne $hl) {
  try { $pat = $hl.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern); $pat.Invoke(); Write-Output 'help_link_invoked=true' }
  catch { Write-Output ('help_link_invoked=false err=' + $_.Exception.Message) }
}
Start-Sleep -Milliseconds 1500
$help = AllNames $root
Write-Output ('help_title=' + $help.Contains('帮助与快速说明'))
Write-Output ('help_quick_heading=' + $help.Contains('快速上手'))
Write-Output ('help_topic_home=' + $help.Contains('从主页开始'))
Write-Output ('help_shortcuts=' + ($help.Contains('Ctrl+K') -and $help.Contains('Ctrl+B')))
Write-Output ('help_changelog_heading=' + $help.Contains('更新日志'))
Write-Output ('help_changelog_source=' + $help.Contains('CHANGELOG.md'))
Write-Output ('help_changelog_link=' + $help.Contains('打开完整更新日志'))
Write-Output ('help_replay_link=' + $help.Contains('重看 3 步导览'))
Write-Output ('help_status_hint=' + $help.Contains('第一次用'))
if ($help.Length -gt 700) { Write-Output ('help_names_preview=' + $help.Substring(0, 700)) } else { Write-Output ('help_names_preview=' + $help) }
$replayLink = ById $root 'HelpReplayTourLink'
if ($null -ne $replayLink) { try { $pat = $replayLink.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern); $pat.Invoke(); Write-Output 'replay_invoked=true'; Start-Sleep -Milliseconds 1800 } catch { Write-Output ('replay_invoke_failed=' + $_.Exception.Message) } } else { Write-Output 'replay_link_by_id_missing=true' }
$after = AllNames $root
Write-Output ('after_step1=' + $after.Contains('第 1 步，共 3 步'))
Write-Output ('after_step1_title=' + $after.Contains('一张生产单，收好一次交付'))
Write-Output ('after_next=' + $after.Contains('下一步'))
Write-Output ('after_help_closed=' + (-not $after.Contains('快速上手')))
Write-Output ('after_help_intro_gone=' + (-not $after.Contains('第一次用，或者想再看一遍？')))
$settingsPath = Join-Path $dataRoot 'settings.json'
$settings = Get-Content $settingsPath -Raw
$settingsObj = $settings | ConvertFrom-Json
Write-Output ('settings_still_done=' + ($settingsObj.HomeOnboardingDone -eq $true))
try { $proc.Kill() } catch {}
Start-Sleep -Milliseconds 500
try { Remove-Item -Recurse -Force $dataRoot } catch {}
Write-Output 'probe_done=true'
