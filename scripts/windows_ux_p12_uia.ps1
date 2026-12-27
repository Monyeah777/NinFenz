# Legacy entry point: UX P1-2 real-window UIA + keyboard injection smoke.
# Compatibility alias only. The canonical implementation is scripts/windows_ui_uia_smoke.ps1,
# which keeps every assertion this script used to make and adds structured provenance/a11y evidence.
# Use the canonical script directly for new work:
#   powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/windows_ui_uia_smoke.ps1 -OutDir <dir>
[CmdletBinding()]
param(
    [string]$Repo = '',
    [string]$Exe = '',
    [string]$CoreExe = '',
    [string]$OutDir = '',
    [string]$DataRoot = '',
    [int]$WindowWaitSec = 60,
    [int]$ReadyWaitSec = 60,
    [switch]$KeepDataRoot
)
$ErrorActionPreference = 'Stop'
if (-not $OutDir) {
    if (-not $Repo) { $Repo = Split-Path -Parent $PSScriptRoot }
    $OutDir = Join-Path $Repo '.nf-logs\ux-p12-uia-smoke'
}
$canonical = Join-Path $PSScriptRoot 'windows_ui_uia_smoke.ps1'
& $canonical -Repo $Repo -Exe $Exe -CoreExe $CoreExe -OutDir $OutDir -DataRoot $DataRoot -WindowWaitSec $WindowWaitSec -ReadyWaitSec $ReadyWaitSec -KeepDataRoot:$KeepDataRoot
exit $LASTEXITCODE
