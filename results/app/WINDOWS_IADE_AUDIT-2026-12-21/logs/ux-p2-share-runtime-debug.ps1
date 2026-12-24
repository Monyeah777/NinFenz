$ErrorActionPreference = 'Continue'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$exe = 'D:\NinFenz\app\windows\src\NFStudio.App\bin\x64\Release\net8.0-windows10.0.19041.0\NFStudio.App.exe'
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
function Dump($r, [string]$label) {
  Write-Output ('--- dump ' + $label)
  foreach ($e in (Desc $r)) {
    $ct = $e.Current.ControlType.ProgrammaticName
    $id = $e.Current.AutomationId
    $n = $e.Current.Name
    if ($id.Length -gt 0 -or $n -match '截图|模式|ABI|专家|版本|快速说明|生产单|工作台|隐藏') {
      if ($n.Length -gt 110) { $n = $n.Substring(0,110) }
      Write-Output ($ct + ' | id=' + $id + ' | name=' + $n)
    }
  }
}
for ($w=0; $w -lt 100 -and (ById $root 'ScreenshotModeLink') -eq $null; $w++) { Start-Sleep -Milliseconds 300 }
Start-Sleep -Milliseconds 2500
Dump $root 'before-toggle'
$link0 = ById $root 'ScreenshotModeLink'
if ($null -ne $link0) { try { $link0.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); Write-Output 'toggle_invoked=true' } catch { Write-Output ('toggle_err=' + $_.Exception.Message) } }
Start-Sleep -Milliseconds 1500
Dump $root 'after-toggle'
$wb = $null
foreach ($e in (Desc $root)) { $ct=$e.Current.ControlType.ProgrammaticName; if (($ct -eq 'ControlType.Button' -or $ct -eq 'ControlType.Hyperlink') -and $e.Current.Name -eq '工作台') { $wb = $e; break } }
if ($null -eq $wb) { Write-Output 'wb_button_missing=true' } else { Write-Output ('wb_button_id=' + $wb.Current.AutomationId + ' ct=' + $wb.Current.ControlType.ProgrammaticName); try { $wb.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); Write-Output 'wb_invoked=true' } catch { Write-Output ('wb_err=' + $_.Exception.Message) } }
Start-Sleep -Milliseconds 2500
Dump $root 'after-wb-nav'
try { $proc.Kill() } catch {}
Start-Sleep -Milliseconds 500
try { Remove-Item -Recurse -Force $dataRoot } catch {}
Write-Output 'debug_done=true'