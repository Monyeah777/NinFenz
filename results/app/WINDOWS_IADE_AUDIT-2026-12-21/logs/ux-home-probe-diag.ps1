$ErrorActionPreference='Continue'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$exe='D:\NinFenz\app\windows\src\NFStudio.App\bin\x64\Release\net8.0-windows10.0.19041.0\NFStudio.App.exe'
$dataRoot='D:\NinFenz\ux-home-probe-data'
$psi=New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName=$exe
$psi.UseShellExecute=$false
$psi.Environment['NFSTUDIO_HOME']=$dataRoot
$psi.Environment['NF_CORE_DLL']='D:\NinFenz\app\core\target\release\nf_app_core.dll'
$p=[System.Diagnostics.Process]::Start($psi)
$hwnd=[IntPtr]::Zero
for($i=0;$i -lt 80 -and $hwnd -eq [IntPtr]::Zero;$i++){Start-Sleep -Milliseconds 500;$p.Refresh();$hwnd=$p.MainWindowHandle}
Write-Output "pid=$($p.Id) hwnd=$hwnd"
$root=[System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
Write-Output ("windowName=" + $root.Current.Name)
Start-Sleep -Milliseconds 1500
$desc=$root.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition)
Write-Output ("descCount=" + $desc.Count)
$names=@(); foreach($e in $desc){ if($names.Count -lt 30){$nm=$e.Current.Name; if($nm.Length -gt 60){$nm=$nm.Substring(0,60)}; $names += ($e.Current.ControlType.ProgrammaticName + ':' + $e.Current.AutomationId + ':' + $nm)}}
Write-Output ($names -join ' ||| ')
try{$p.CloseMainWindow()|Out-Null}catch{}
Start-Sleep -Milliseconds 600
if(-not $p.HasExited){try{$p.Kill()}catch{}}
