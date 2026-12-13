# IADE P2 reproducible smoke: paging search, repair, default asset export.
# Requires: Windows desktop available; Windows App Runtime 1.7; built Debug app.
$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Push-Location $repo
try {
    dotnet run --project app/windows/tests/NFStudio.WorkbenchSmoke -- p2
    if ($LASTEXITCODE -ne 0) { throw "P2 smoke failed: exit $LASTEXITCODE" }

    $assetRoot = Join-Path $repo ".nf-logs/workbench-smoke-home/assets"
    $manifest = Get-ChildItem $assetRoot -Recurse -Filter manifest.json -File |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if (-not $manifest) { throw "P2 asset manifest not found" }
    $json = Get-Content $manifest.FullName -Raw | ConvertFrom-Json
    if ($json.schema -ne "nf-iade-asset/1") { throw "P2 asset schema mismatch: $($json.schema)" }
    if (-not (Test-Path (Join-Path $manifest.DirectoryName "content.md"))) { throw "P2 asset content.md missing" }
    Write-Host ("P2 asset manifest OK: {0} ({1})" -f $manifest.FullName, $json.digest)
} finally {
    Pop-Location
}
