$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type @"
using System;
using System.Runtime.InteropServices;
public static class UxResponsiveWin32 {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT rect);
  [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr hWnd, out RECT rect);
  [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr hWnd, IntPtr hWndInsertAfter, int X, int Y, int cx, int cy, uint uFlags);
  [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr hWnd, uint msg, IntPtr wParam, IntPtr lParam);
  [DllImport("user32.dll")] public static extern uint GetDpiForWindow(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hWnd);
}
"@
if (Get-Process -Name 'NFStudio.App' -ErrorAction SilentlyContinue) { Write-Output 'ABORT: another NFStudio.App instance is running'; exit 3 }
$exe = 'D:\NinFenz\app\windows\src\NFStudio.App\bin\x64\Release\net8.0-windows10.0.19041.0\NFStudio.App.exe'
$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = $exe
$psi.UseShellExecute = $false
$psi.Environment['NF_CORE_DLL'] = 'D:\NinFenz\app\core\target\release\nf_app_core.dll'
$p = [System.Diagnostics.Process]::Start($psi)
$script:fail = 0
function Check([bool]$ok, [string]$label) { if ($ok) { Write-Output ('PASS ' + $label) } else { $script:fail++; Write-Output ('FAIL ' + $label) } }
$hwnd = [IntPtr]::Zero
for ($i=0; $i -lt 80 -and $hwnd -eq [IntPtr]::Zero; $i++) { Start-Sleep -Milliseconds 500; $p.Refresh(); $hwnd = $p.MainWindowHandle }
if ($hwnd -eq [IntPtr]::Zero) { try { $p.Kill() } catch {}; Write-Output 'ABORT: no window'; exit 2 }
$script:root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
function ById([string]$id) {
  $c = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::AutomationIdProperty, $id)
  return $script:root.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $c)
}
function ByName([string]$name, $type) {
  $c1 = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::NameProperty, $name)
  $c2 = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, $type)
  $and = New-Object System.Windows.Automation.AndCondition($c1, $c2)
  return $script:root.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $and)
}
function InvokeEl($e) { $pat = $e.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern); $pat.Invoke() }
function ToggleName { $e = ById 'NavToggleButton'; if ($null -eq $e) { return '<missing>' }; return $e.Current.Name }
function NavVisible { return (ById 'ModeBox') -ne $null }
function ContextName { $e = ById 'ShellContextText'; if ($null -eq $e) { return '<missing>' }; return $e.Current.Name }
function RectOf([string]$which) {
  $r = New-Object UxResponsiveWin32+RECT
  if ($which -eq 'client') { [void][UxResponsiveWin32]::GetClientRect($hwnd, [ref]$r) } else { [void][UxResponsiveWin32]::GetWindowRect($hwnd, [ref]$r) }
  return @(($r.Right-$r.Left), ($r.Bottom-$r.Top), $r.Left, $r.Top)
}
function ResizeClient([int]$w, [int]$h) {
  $wr = RectOf 'window'; $cr = RectOf 'client'
  $ow = $wr[0] + ($w - $cr[0]); $oh = $wr[1] + ($h - $cr[1])
  [void][UxResponsiveWin32]::SetWindowPos($hwnd, [IntPtr]::Zero, $wr[2], $wr[3], $ow, $oh, 0x0014)
  Start-Sleep -Milliseconds 1300
  $after = RectOf 'client'; return @($after[0], $after[1])
}
for ($w=0; $w -lt 80 -and ($null -eq (ById 'NavToggleButton')); $w++) { Start-Sleep -Milliseconds 300 }
$dpi = [UxResponsiveWin32]::GetDpiForWindow($hwnd)
$scale = $dpi / 96.0
function Report([string]$tag) { $p.Refresh(); $h = [IntPtr]$p.MainWindowHandle; Write-Output ('STATE ' + $tag + ' exited=' + $p.HasExited + ' hwnd=' + $h + ' client=' + ((RectOf 'client') -join 'x') + ' windowRect=' + ((RectOf 'window') -join 'x') + ' visible=' + [UxResponsiveWin32]::IsWindowVisible($h) + ' iconic=' + [UxResponsiveWin32]::IsIconic($h) + ' responding=' + $p.Responding + ' threads=' + $p.Threads.Count + ' toggle=' + (ToggleName) + ' navVisible=' + (NavVisible)) }
$initial = RectOf 'client'
Report 'initial'
Write-Output ('STARTED pid=' + $p.Id + ' dpi=' + $dpi + ' scale=' + $scale + ' initialClientPx=' + ($initial -join 'x'))
Check ($null -ne (ById 'NavToggleButton')) 'nav toggle exists'
function ResizeDips([double]$dw, [double]$dh) {
  $pw = [int][math]::Round($dw * $scale); $ph = [int][math]::Round($dh * $scale)
  $got = ResizeClient $pw $ph
  Write-Host ('resize dips=' + $dw + 'x' + $dh + ' requestedPx=' + $pw + 'x' + $ph + ' clientPx=' + ($got -join 'x'))
  return $got
}
$narrow = ResizeDips 1000 640
Write-Output ('narrowToggle=' + (ToggleName) + ' navVisible=' + (NavVisible))
Check (-not (NavVisible)) 'narrow closed: nav contents hidden from UIA tree'
Check ((ToggleName) -match '打开导航') 'narrow: toggle offers to open the drawer'
InvokeEl (ById 'NavToggleButton'); Start-Sleep -Milliseconds 900
Check (NavVisible) 'narrow: drawer open reveals ModeBox / primary nav'
Report 'after drawer open'
Check ((ToggleName) -match '关闭导航') 'narrow: toggle name switches to close'
$modeEl = ById 'ModeText'
if ($null -ne $modeEl) { Write-Output ('modeText=' + $modeEl.Current.Name) } else { Write-Output 'modeText=<missing>' }
$firstPrimary = ByName '生产单' ([System.Windows.Automation.ControlType]::Button)
Check ($null -ne $firstPrimary) 'narrow drawer: primary entry 生产单 reachable'
Write-Output ('contextBeforeNav=' + (ContextName))
if ($null -ne $firstPrimary) { InvokeEl $firstPrimary; Start-Sleep -Milliseconds 1500 }
Write-Output ('afterNav context=' + (ContextName) + ' toggle=' + (ToggleName) + ' navVisible=' + (NavVisible))
Check (-not (NavVisible)) 'navigating from drawer closes it'
Check ((ContextName) -eq '生产单') 'shell context shows current primary section'
Report 'after nav to orders'
InvokeEl (ById 'NavToggleButton'); Start-Sleep -Milliseconds 800
Check (NavVisible) 'drawer reopens'
Report 'drawer reopened'
[void][UxResponsiveWin32]::PostMessage($hwnd, 0x0100, [IntPtr]0x1B, [IntPtr]0)
[void][UxResponsiveWin32]::PostMessage($hwnd, 0x0101, [IntPtr]0x1B, [IntPtr]0)
Start-Sleep -Milliseconds 900
$escClosed = -not (NavVisible)
Write-Output ('escClosedDrawerViaPostMessage=' + $escClosed + ' (informational: posted key not a real input injection)')
Report 'after postmessage esc'
if (-not $escClosed) {
  Write-Output 'escRealKeyboard=not exercised at runtime (posted WM_KEYDOWN is not a real key injection); Esc path is covered by static contract + CloseNavDrawer unit/state logic'
  InvokeEl (ById 'NavToggleButton'); Start-Sleep -Milliseconds 800
}

$wideW = if (1366 * $scale -le 2500) { 1366 } else { 1200 }
$wide = ResizeDips $wideW 768
Write-Output ('wideToggle=' + (ToggleName) + ' navVisible=' + (NavVisible) + ' context=' + (ContextName))
Report 'after wide resize'
Check ((ToggleName) -match '收起') '1366-dip window docks: toggle offers collapse'
Check (NavVisible) '1366-dip window: nav docks and is visible'
InvokeEl (ById 'NavToggleButton'); Start-Sleep -Milliseconds 900
Check (-not (NavVisible)) 'docked nav collapses to zero column'
Check ((ToggleName) -match '展开') 'collapsed docked nav offers expand'
Report 'after dock collapse'
Write-Output ('collapsedContext=' + (ContextName))
InvokeEl (ById 'NavToggleButton'); Start-Sleep -Milliseconds 900
Check (NavVisible) 'docked nav expands again'
Check ((ToggleName) -match '收起') 'expanded docked nav offers collapse again'
Report 'after dock expand'

Report 'before narrow2 resize'
$narrow2 = ResizeDips 1000 640
Report 'after narrow2 resize'
Write-Output ('narrowAgainToggle=' + (ToggleName) + ' navVisible=' + (NavVisible))
Check (-not (NavVisible)) 'back to narrow: nav not inline'
Check ((ToggleName) -match '打开导航') 'back to narrow: drawer starts closed'
InvokeEl (ById 'NavToggleButton'); Start-Sleep -Milliseconds 900
Check (NavVisible) 'narrow: drawer opens after wide round-trip'

[void](ResizeClient $initial[0] $initial[1])
try { [void]$p.CloseMainWindow(); Start-Sleep -Milliseconds 600 } catch {}
if (-not $p.HasExited) { try { $p.Kill() } catch {} }
Write-Output ('RESULT failures=' + $script:fail)
if ($script:fail -gt 0) { exit 1 } else { exit 0 }