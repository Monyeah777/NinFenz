param([string]$Theme = 'Dark')
$ErrorActionPreference = 'Continue'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName System.Drawing
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class Win32Probe {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT rect);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
  [DllImport("user32.dll")] public static extern bool PrintWindow(IntPtr hWnd, IntPtr hdcBlt, uint nFlags);
}
'@
$exe = 'D:\NinFenz\app\windows\src\NFStudio.App\bin\x64\Release\net8.0-windows10.0.19041.0\NFStudio.App.exe'
$dataRoot = 'D:\NinFenz\.ux-p2-3-probe-data'
if (Test-Path $dataRoot) { Remove-Item -Recurse -Force $dataRoot }
New-Item -ItemType Directory -Path $dataRoot -Force | Out-Null
Set-Content -Path (Join-Path $dataRoot 'settings.json') -Value ('{"ShowAuditSurface":false,"RecentPages":[],"HomeOnboardingDone":true,"ScreenshotMode":false,"Theme":"' + $Theme + '"}') -Encoding ASCII
$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = $exe
$psi.UseShellExecute = $false
$psi.Environment['NFSTUDIO_HOME'] = $dataRoot
$psi.Environment['NF_CORE_DLL'] = 'D:\NinFenz\app\core\target\release\nf_app_core.dll'
$proc = [System.Diagnostics.Process]::Start($psi)
$hwnd = [IntPtr]::Zero
for ($i=0; $i -lt 100 -and $hwnd -eq [IntPtr]::Zero; $i++) { Start-Sleep -Milliseconds 400; $proc.Refresh(); $hwnd = $proc.MainWindowHandle }
Write-Output ('started pid=' + $proc.Id + ' hwnd=' + $hwnd)
if (Test-Path (Join-Path $dataRoot 'settings.json')) { Write-Output ('settings_bytes=' + (Get-Content (Join-Path $dataRoot 'settings.json') -Raw)) }
if ($hwnd -eq [IntPtr]::Zero) { try { $proc.Kill() } catch {}; try { Remove-Item -Recurse -Force $dataRoot } catch {}; exit 2 }
$root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
[Win32Probe]::ShowWindow($hwnd, 3) | Out-Null
Start-Sleep -Milliseconds 1500
function Desc($r) { return $r.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition) }
function AllNames($r) { return ((Desc $r | ForEach-Object { $_.Current.Name }) -join ' || ') }
function FindButton($r, [string]$name) {
  foreach ($e in (Desc $r)) {
    $ct = $e.Current.ControlType.ProgrammaticName
    if (($ct -eq 'ControlType.Button' -or $ct -eq 'ControlType.Hyperlink') -and $e.Current.Name -eq $name) { return $e }
  }
  return $null
}
$lib = $null
for ($w=0; $w -lt 60 -and $null -eq $lib; $w++) { Start-Sleep -Milliseconds 300; $lib = FindButton $root '资料' }
if ($null -eq $lib) {
  foreach ($e in (Desc $root)) {
    if ($e.Current.Name -like '打开导航抽屉*') {
      try { $e.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); Write-Output 'nav_toggle_invoked=true' } catch {}
      break
    }
  }
  Start-Sleep -Milliseconds 900
  $lib = FindButton $root '资料'
}
if ($null -eq $lib) {
  $toggle = $null
  foreach ($e in (Desc $root)) { if ($e.Current.Name -like '打开专家工作台*') { $toggle = $e; break } }
  if ($null -ne $toggle) {
    try { $toggle.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); Write-Output 'expert_toggle_invoked=true' } catch {}
  }
  Start-Sleep -Milliseconds 900
  $lib = FindButton $root 'Library'
}
if ($null -eq $lib) {
  $names = AllNames $root
  Write-Output ('nav_missing=true names_preview=' + $names.Substring(0, [Math]::Min(900, $names.Length)))
  try { $proc.Kill() } catch {}; try { Remove-Item -Recurse -Force $dataRoot } catch {}; exit 3
}
try { $pat = $lib.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern); $pat.Invoke(); Write-Output 'library_nav_invoked=true' }
catch { Write-Output ('library_nav_invoked=false err=' + $_.Exception.Message) }
$found = $false
for ($w=0; $w -lt 60 -and -not $found; $w++) { Start-Sleep -Milliseconds 300; $names = AllNames $root; $found = $names.Contains('还没有项目') }
$names = AllNames $root
Write-Output ('library_empty_headline=' + $names.Contains('还没有项目'))
Write-Output ('library_empty_message=' + $names.Contains('导入一份 Markdown 并装配后，项目会出现在这里。'))
Write-Output ('library_empty_cta=' + $names.Contains('去导入资料'))
$raw = $names -replace '\|\|','|'
if ($raw.Length -gt 1400) { $raw = $raw.Substring(0, 1400) }
Write-Output ('names_preview=' + $raw)
try { [Win32Probe]::SetForegroundWindow($hwnd) | Out-Null } catch {}
Start-Sleep -Milliseconds 500
$rect = New-Object Win32Probe+RECT
[Win32Probe]::GetWindowRect($hwnd, [ref]$rect) | Out-Null
$wpx = $rect.Right - $rect.Left; $hpx = $rect.Bottom - $rect.Top
Write-Output ('window_rect=' + $rect.Left + ',' + $rect.Top + ',' + $wpx + 'x' + $hpx)
if ($wpx -gt 0 -and $hpx -gt 0) {
  $bmp = New-Object System.Drawing.Bitmap $wpx, $hpx
  $g = [System.Drawing.Graphics]::FromImage($bmp)
  $hdc = $g.GetHdc()
  $ok = [Win32Probe]::PrintWindow($hwnd, $hdc, 2)
  $g.ReleaseHdc($hdc)
  Write-Output ('printwindow=' + $ok)
  if (-not $ok) { $g.CopyFromScreen($rect.Left, $rect.Top, 0, 0, (New-Object System.Drawing.Size($wpx, $hpx))) }
  $out = 'D:\NinFenz\results\app\WINDOWS_IADE_AUDIT-2026-12-21\logs\ux-p2-3-library-empty-' + $Theme.ToLower() + '.png'
  $bmp.Save($out, [System.Drawing.Imaging.ImageFormat]::Png)
  $g.Dispose(); $bmp.Dispose()
  Write-Output ('screenshot=' + $out)
}
try { $proc.Kill() } catch {}
Start-Sleep -Milliseconds 500
try { Remove-Item -Recurse -Force $dataRoot } catch {}
Write-Output 'probe_done=true'
