$ErrorActionPreference='Continue'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$exe='D:\NinFenz\app\windows\src\NFStudio.App\bin\x64\Release\net8.0-windows10.0.19041.0\NFStudio.App.exe'
$dataRoot='D:\NinFenz\ux-home-probe-data4'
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
for($w=0;$w -lt 80 -and $null -eq ($root.FindFirst([System.Windows.Automation.TreeScope]::Descendants,(New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::AutomationIdProperty,'ModeBox'))));$w++){Start-Sleep -Milliseconds 300}
$queueRegex='待处理 \d+ 张'
$found=$false
for($i=0;$i -lt 120;$i++){
  Start-Sleep -Milliseconds 500
  $all=$root.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition)
  $names=@(); foreach($e in $all){ if($e.Current.ControlType.ProgrammaticName -eq 'ControlType.Text'){ $names += $e.Current.Name } }
  $joined=$names -join ' '
  if($joined -match $queueRegex){ $found=$true; break }
  if($joined -match '现在没有待处理' -and $i -gt 20){ break }
}
Write-Output "queueCountFound=$found"
$all=$root.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition)
$texts=@(); $btns=@()
foreach($e in $all){
  $ct=$e.Current.ControlType.ProgrammaticName
  if($ct -eq 'ControlType.Text'){ $texts += $e.Current.Name }
  if($ct -eq 'ControlType.Button'){ $btns += $e.Current.Name }
}
Write-Output ('TEXTS: ' + (($texts | Where-Object { $_ -match '待处理|下一步|还有|生产单' } | Select-Object -First 15) -join ' || '))
Write-Output ('QUEUEBUTTONS: ' + (($btns | Where-Object { $_ -match '下一步|继续|查看证据|查看原因' } | Select-Object -First 8) -join ' || '))
$target=$null
foreach($e in $all){ if($e.Current.ControlType.ProgrammaticName -eq 'ControlType.Button' -and $e.Current.Name -match '下一步：'){ $target=$e; break } }
if($null -ne $target){
  Write-Output ('INVOKE: ' + $target.Current.Name)
  try { $target.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); Start-Sleep -Milliseconds 1500 } catch { Write-Output ('invoke failed: ' + $_.Exception.Message) }
  $all2=$root.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition)
  $titles=@(); foreach($e in $all2){ if($e.Current.ControlType.ProgrammaticName -eq 'ControlType.Text'){ $titles += $e.Current.Name } }
  Write-Output ('AFTER_CLICK_TEXTS: ' + (($titles | Select-Object -First 25) -join ' || '))
} else { Write-Output 'no queue button to invoke' }
try{$p.CloseMainWindow()|Out-Null}catch{}
Start-Sleep -Milliseconds 700
if(-not $p.HasExited){try{$p.Kill()}catch{}}
Write-Output 'QUEUE_PROBE_DONE'
