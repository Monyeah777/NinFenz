param(
    [string]$Exe = "",
    [int]$Runs = 5,
    [switch]$Warm,
    [int]$TimeoutSec = 30
)
$ErrorActionPreference = "Stop"
if (-not $Exe) { $Exe = Join-Path $PSScriptRoot "src\NFStudio.App\bin\x64\Release\net8.0-windows10.0.19041.0\NFStudio.App.exe" }
if (-not (Test-Path $Exe)) { throw "exe not found: $Exe" }
$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$mode = if ($Warm) { "warm" } else { "cold" }
$out = Join-Path $repo "results\app\startup-bench-$mode-$stamp.json"
$benchBase = Join-Path $repo ".nf-logs\startup-bench"
New-Item -ItemType Directory -Force $benchBase | Out-Null
$warmHome = Join-Path $benchBase "warm"
if ($Warm) { New-Item -ItemType Directory -Force $warmHome | Out-Null }

function Get-Ms($stages, [string]$a, [string]$b) {
    if ($stages.ContainsKey($a) -and $stages.ContainsKey($b)) {
        return [math]::Round(($stages[$b] - $stages[$a]).TotalMilliseconds)
    }
    return $null
}
function Get-P($values, [double]$p) {
    if ($null -eq $values -or $values.Count -eq 0) { return $null }
    $sorted = @($values | Sort-Object)
    $i = [math]::Ceiling($p * $sorted.Count) - 1
    if ($i -lt 0) { $i = 0 }
    return $sorted[$i]
}

$rows = @()
for ($i = 0; $i -lt $Runs; $i++) {
    if ($Warm) { $homeDir = $warmHome } else { $homeDir = Join-Path $benchBase ("cold-" + [guid]::NewGuid().ToString("N")); New-Item -ItemType Directory -Force $homeDir | Out-Null }
    $psi = New-Object System.Diagnostics.ProcessStartInfo
    $psi.FileName = $Exe
    $psi.UseShellExecute = $false
    $psi.WorkingDirectory = (Split-Path -Parent $Exe)
    $psi.EnvironmentVariables["NFSTUDIO_HOME"] = $homeDir
    $beforeCount = 0
    try {
        $existing = Get-ChildItem (Join-Path $homeDir "logs") -Filter "startup-*.ndjson" -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($existing) { $beforeCount = @(Get-Content $existing.FullName -ErrorAction SilentlyContinue).Count }
    } catch { }
    $p = [System.Diagnostics.Process]::Start($psi)
    $sw = [System.Diagnostics.Stopwatch]::StartNew()
    $stages = @{}
    $ok = $false
    while ($sw.Elapsed.TotalSeconds -lt $TimeoutSec) {
        if ($p.HasExited) { break }
        $logDir = Join-Path $homeDir "logs"
        $file = Get-ChildItem $logDir -Filter "startup-*.ndjson" -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($file) {
            try {
                $allLines = @(Get-Content $file.FullName -ErrorAction Stop)
                foreach ($line in @($allLines | Select-Object -Skip $beforeCount)) {
                    try {
                        $o = $line | ConvertFrom-Json
                        if ($o.stage) { $stages[[string]$o.stage] = [DateTimeOffset]::Parse([string]$o.at) }
                    } catch { }
                }
            } catch { }
            if ($stages.ContainsKey("ready") -or $stages.ContainsKey("core_failed")) { $ok = $stages.ContainsKey("ready"); break }
        }
        Start-Sleep -Milliseconds 100
    }
    $title = ""
    try { $title = $p.MainWindowTitle } catch { }
    $exited = $p.HasExited
    if (-not $exited) { try { $p.Kill() } catch { } }
    $row = [ordered]@{
        run = $i; ok = $ok; title = $title;
        t1_ms = (Get-Ms $stages "app_ctor_begin" "window_activated")
        t2_ms = (Get-Ms $stages "app_ctor_begin" "first_frame")
        core_ms = (Get-Ms $stages "orchestrator_begin" "core_ready")
        t4_ms = (Get-Ms $stages "app_ctor_begin" "ready")
        stages = (@($stages.Keys) -join ",")
    }
    $rows += [pscustomobject]$row
    Write-Host ("run {0}: ok={1} t1={2}ms t2={3}ms core={4}ms t4={5}ms" -f $i, $ok, $row.t1_ms, $row.t2_ms, $row.core_ms, $row.t4_ms)
    if ($Warm) { Start-Sleep -Milliseconds 500 }
}

$t1 = @($rows | Where-Object { $null -ne $_.t1_ms } | ForEach-Object { $_.t1_ms })
$t2 = @($rows | Where-Object { $null -ne $_.t2_ms } | ForEach-Object { $_.t2_ms })
$t4 = @($rows | Where-Object { $null -ne $_.t4_ms } | ForEach-Object { $_.t4_ms })
$summary = [ordered]@{
    mode = $mode; runs = $Runs; ok = @($rows | Where-Object { $_.ok }).Count;
    t1_p50 = (Get-P $t1 0.5); t1_p95 = (Get-P $t1 0.95);
    t2_p50 = (Get-P $t2 0.5); t2_p95 = (Get-P $t2 0.95);
    t4_p50 = (Get-P $t4 0.5); t4_p95 = (Get-P $t4 0.95)
}
$doc = [ordered]@{ schema = "nf-startup-bench/1"; at = (Get-Date).ToString("o"); exe = $Exe; summary = $summary; rows = $rows }
New-Item -ItemType Directory -Force (Split-Path -Parent $out) | Out-Null
$doc | ConvertTo-Json -Depth 6 | Set-Content -Encoding UTF8 $out
Write-Host ("SUMMARY {0}: ok={1}/{2} T1 p50/p95={3}/{4} T2 p50/p95={5}/{6} T4 p50/p95={7}/{8}" -f $mode, $summary.ok, $Runs, $summary.t1_p50, $summary.t1_p95, $summary.t2_p50, $summary.t2_p95, $summary.t4_p50, $summary.t4_p95)
Write-Host ("wrote " + $out)
