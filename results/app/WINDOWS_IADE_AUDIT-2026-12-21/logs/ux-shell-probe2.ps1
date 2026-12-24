$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$exe='D:\NinFenz\app\windows\src\NFStudio.App\bin\x64\Release\net8.0-windows10.0.19041.0\NFStudio.App.exe'
$psi=New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName=$exe
$psi.UseShellExecute=$false
$psi.Environment['NF_CORE_DLL']='D:\NinFenz\app\core\target\release\nf_app_core.dll'
$p=[System.Diagnostics.Process]::Start($psi)
$hwnd=[IntPtr]::Zero
for($i=0;$i -lt 60 -and $hwnd -eq [IntPtr]::Zero;$i++){Start-Sleep -Milliseconds 500;$p.Refresh();$hwnd=$p.MainWindowHandle}
Start-Sleep -Milliseconds 2000
$root=[System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
Write-Output ("pid="+$p.Id+" hwnd="+$hwnd+" title="+$root.Current.Name)
Start-Sleep -Milliseconds 1000
try{$p.CloseMainWindow()|Out-Null}catch{}
Start-Sleep -Milliseconds 500
if(-not $p.HasExited){try{$p.Kill()}catch{}}
Write-Output 'done'
