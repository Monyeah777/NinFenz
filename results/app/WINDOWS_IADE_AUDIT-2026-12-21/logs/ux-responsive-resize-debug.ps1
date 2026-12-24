$ErrorActionPreference = 'Stop'
Add-Type @"
using System; using System.Runtime.InteropServices;
public static class RProbe {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
}
"@
$exe = 'D:\NinFenz\app\windows\src\NFStudio.App\bin\x64\Release\net8.0-windows10.0.19041.0\NFStudio.App.exe'
$psi = New-Object System.Diagnostics.ProcessStartInfo; $psi.FileName = $exe; $psi.UseShellExecute = $false
$psi.Environment['NF_CORE_DLL'] = 'D:\NinFenz\app\core\target\release\nf_app_core.dll'
$p = [System.Diagnostics.Process]::Start($psi)
$hwnd = [IntPtr]::Zero
for ($i=0; $i -lt 80 -and $hwnd -eq [IntPtr]::Zero; $i++) { Start-Sleep -Milliseconds 500; $p.Refresh(); $hwnd = $p.MainWindowHandle }
Start-Sleep -Milliseconds 2500
function Report([string]$tag) {
  $p.Refresh()
  $cr = New-Object RProbe+RECT; $wr = New-Object RProbe+RECT
  $hc = $p.MainWindowHandle; $cc = [IntPtr]::Zero
  if ($hc -ne [IntPtr]::Zero) { [void][RProbe]::GetClientRect($hc,[ref]$cr); [void][RProbe]::GetWindowRect($hc,[ref]$wr) }
  Write-Host ($tag + ' exited=' + $p.HasExited + ' hwnd=' + $hc + ' client=' + ($cr.Right-$cr.Left) + 'x' + ($cr.Bottom-$cr.Top) + ' outer=' + ($wr.Right-$wr.Left) + 'x' + ($wr.Bottom-$wr.Top) + ' visible=' + $(if ($hc -ne [IntPtr]::Zero) { [RProbe]::IsWindowVisible($hc) } else { 'n/a' }) + ' iconic=' + $(if ($hc -ne [IntPtr]::Zero) { [RProbe]::IsIconic($hc) } else { 'n/a' }))
}
function Resize([int]$w,[int]$h) {
  $h0 = $p.MainWindowHandle; $cr = New-Object RProbe+RECT; $wr = New-Object RProbe+RECT
  [void][RProbe]::GetClientRect($h0,[ref]$cr); [void][RProbe]::GetWindowRect($h0,[ref]$wr)
  $ow = ($wr.Right-$wr.Left) + ($w - ($cr.Right-$cr.Left)); $oh = ($wr.Bottom-$wr.Top) + ($h - ($cr.Bottom-$cr.Top))
  $ok = [RProbe]::SetWindowPos($h0, [IntPtr]::Zero, $wr.Left, $wr.Top, $ow, $oh, 0x0014)
  Write-Host ('setwindowpos ' + $w + 'x' + $h + ' ok=' + $ok + ' requestedOuter=' + $ow + 'x' + $oh)
}
Report 'initial'
Resize 1500 960; Start-Sleep -Milliseconds 1200; Report 'after narrow1'
Resize 2049 1152; Start-Sleep -Milliseconds 1200; Report 'after wide'
Resize 1500 960; Start-Sleep -Milliseconds 1200; Report 'after narrow2'
Start-Sleep -Milliseconds 800; Report 'after narrow2 +0.8s'
Get-Content 'app/windows/src/NFStudio.App/bin/x64/Release/net8.0-windows10.0.19041.0/NFStudioData/state/window.json' -ErrorAction SilentlyContinue
if (-not $p.HasExited) { try { [void]$p.CloseMainWindow(); Start-Sleep -Milliseconds 500 } catch {}; if (-not $p.HasExited) { try { $p.Kill() } catch {} } }
