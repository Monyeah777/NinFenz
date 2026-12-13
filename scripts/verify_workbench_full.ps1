# Workbench full smoke suite: W1-W5 core + P2 search/repair/asset + published minimal.
$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Push-Location $repo
try {
    dotnet run --project app/windows/tests/NFStudio.WorkbenchSmoke -- core
    if ($LASTEXITCODE -ne 0) { throw "core smoke failed: $LASTEXITCODE" }
    dotnet run --project app/windows/tests/NFStudio.WorkbenchSmoke -- code
    if ($LASTEXITCODE -ne 0) { throw "code smoke failed: $LASTEXITCODE" }
    dotnet run --project app/windows/tests/NFStudio.WorkbenchSmoke -- agent
    if ($LASTEXITCODE -ne 0) { throw "agent smoke failed: $LASTEXITCODE" }
    dotnet run --project app/windows/tests/NFStudio.WorkbenchSmoke -- p2
    if ($LASTEXITCODE -ne 0) { throw "p2 smoke failed: $LASTEXITCODE" }
    dotnet run --project app/windows/tests/NFStudio.WorkbenchSmoke -- minimal
    if ($LASTEXITCODE -ne 0) { throw "minimal smoke failed: $LASTEXITCODE" }
    Write-Host "PASS verify_workbench_full"
} finally {
    Pop-Location
}
