$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$exe = 'D:\NinFenz\app\windows\src\NFStudio.App\bin\x64\Release\net8.0-windows10.0.19041.0\NFStudio.App.exe'
$psi = New-Object System.Diagnostics.ProcessStartInfo
$psi.FileName = $exe
$psi.UseShellExecute = $false
$psi.Environment['NF_CORE_DLL'] = 'D:\NinFenz\app\core\target\release\nf_app_core.dll'
$p = [System.Diagnostics.Process]::Start($psi)
$hwnd = [IntPtr]::Zero
for ($i=0; $i -lt 60 -and $hwnd -eq [IntPtr]::Zero; $i++) { Start-Sleep -Milliseconds 500; $p.Refresh(); $hwnd = $p.MainWindowHandle }
$root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
$script:root = $root
function ById([string]$id) {
  $c = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::AutomationIdProperty, $id)
  return $script:root.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $c)
}
function InvokeEl($e) { $e.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke() }
for ($w=0; $w -lt 80 -and (ById 'ModeBox') -eq $null; $w++) { Start-Sleep -Milliseconds 300 }
for ($i=0; $i -lt 40; $i++) { Start-Sleep -Milliseconds 400; $mt=ById 'ModeText'; if ($mt -ne $null -and $mt.Current.Name -match 'ABI') { break } }
Write-Output "mode=$(ById 'ModeText' | ForEach-Object { $_.Current.Name })"
$btnCond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty, [System.Windows.Automation.ControlType]::Button)
$btns = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $btnCond)
$names = @(); foreach ($b in $btns) { $names += $b.Current.Name }
$want = @('主页','生产单','资料','工作台','交付','资产','设置','专家工作台')
foreach ($w in $want) { Write-Output ("primaryByName=" + $w + ":" + ($names -contains $w)) }
Write-Output ("ordersNavBeforeOpen=" + ((ById 'OrdersNav') -ne $null) + " expertCloseBefore=" + ((ById 'ExpertCloseButton') -ne $null))
$toggle = ById 'ExpertWorkbenchToggle'
if ($toggle -ne $null) { InvokeEl $toggle; Start-Sleep -Milliseconds 1000 }
Write-Output ("ordersNavAfterOpen=" + ((ById 'OrdersNav') -ne $null) + " expertCloseAfter=" + ((ById 'ExpertCloseButton') -ne $null) + " expertFilter=" + ((ById 'ExpertFilterBox') -ne $null))
$btns2 = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $btnCond)
$names2 = @(); foreach ($b in $btns2) { $names2 += $b.Current.Name }
Write-Output ("buttonsAfterExpertOpen=" + $btns2.Count + " hasAssemblyView=" + ($names2 -contains '装配视图') + " hasWorkbench=" + ($names2 -contains '工作台'))
try { $p.CloseMainWindow() | Out-Null } catch {}
Start-Sleep -Milliseconds 800
if (-not $p.HasExited) { try { $p.Kill() } catch {} }
Write-Output "done"
