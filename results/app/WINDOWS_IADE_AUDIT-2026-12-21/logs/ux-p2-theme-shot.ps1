param(
  [Parameter(Mandatory=$true)][string]$Root,
  [string]$Theme = 'Light',
  [string]$Density = 'Comfortable',
  [int]$Font = 100,
  [string]$Motion = 'Allow',
  [switch]$OpenSettings
)
$ErrorActionPreference = 'Continue'
$exe = 'D:\NinFenz\app\windows\src\NFStudio.App\bin\x64\Release\net8.0-windows10.0.19041.0\NFStudio.App.exe'
$coreDll = 'D:\NinFenz\app\core\target\release\nf_app_core.dll'
New-Item -ItemType Directory -Path $Root -Force | Out-Null
$json = '{"ShowAuditSurface":false,"RecentPages":[],"HomeOnboardingDone":true,"Theme":"' + $Theme + '","Density":"' + $Density + '","FontScalePercent":' + $Font + ',"Motion":"' + $Motion + '"}'
Set-Content -Path (Join-Path $Root 'settings.json') -Value $json -Encoding ASCII
$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = $exe
$psi.UseShellExecute = $false
$psi.Environment['NFSTUDIO_HOME'] = $Root
$psi.Environment['NF_CORE_DLL'] = $coreDll
$proc = [System.Diagnostics.Process]::Start($psi)
$hwnd = [IntPtr]::Zero
for ($i=0; $i -lt 100 -and $hwnd -eq [IntPtr]::Zero; $i++) { Start-Sleep -Milliseconds 500; $proc.Refresh(); $hwnd = $proc.MainWindowHandle }
Write-Output ('shift_pid=' + $proc.Id + ' hwnd=' + $hwnd + ' root=' + $Root + ' theme=' + $Theme + ' density=' + $Density + ' font=' + $Font + ' motion=' + $Motion)
if ($hwnd -eq [IntPtr]::Zero) { exit 2 }
Start-Sleep -Milliseconds 3000
if ($OpenSettings) {
  Add-Type -AssemblyName UIAutomationClient
  Add-Type -AssemblyName UIAutomationTypes
  $uiaRoot = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
  $idp = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::AutomationIdProperty, 'NavToggleButton')
  $toggle = $uiaRoot.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $idp)
  if ($null -ne $toggle) {
    try { $tp = $toggle.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern); $tp.Invoke(); Start-Sleep -Milliseconds 800; Write-Output 'drawer_opened=true' } catch { Write-Output ('drawer_open_failed=' + $_.Exception.Message) }
  }
  $ct = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
  $nm = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty, '设置')
  $cond = New-Object System.Windows.Automation.AndCondition($ct, $nm)
  $nav = $uiaRoot.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cond)
  if ($null -ne $nav) { try { $np = $nav.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern); $np.Invoke(); Start-Sleep -Milliseconds 1800; Write-Output 'settings_opened=true' } catch { Write-Output ('settings_open_failed=' + $_.Exception.Message) } } else { Write-Output 'settings_nav_missing=true' }
}
Write-Output 'launched=true'
