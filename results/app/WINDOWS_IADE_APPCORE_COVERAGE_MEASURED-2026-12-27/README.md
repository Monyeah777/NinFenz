# NFStudio.App.Core coverage — Round 74 (test-depth)

Real dotnet-coverage 18.12.0 measurement after adding six real Core behavior suites:
RecordingService, DatasetService, HumanConfirmationService, ConstraintService, NumberService, FindReplaceService.
(Previously all six had 0 covered lines in the Round73 Cobertura XML.)

- line: 23,279 / 26,525 = **87.76 %** (target >=60 met; goal >=80 met)
- branch: 11,018 / 14,628 = **75.32 %** (target >=70 met; goal >=80 not met)
- branch gap remaining for the 80 goal: 685 branches (needs 11,703 covered)
- coverage XML SHA256: 567389e93827c246653855f2ea534d1bc5e3c09e7155b6ef247105c01c91af11

## Attribution (honest)

These numbers are for the current dirty worktree at HEAD 52382eb2f, which also contains
parallel agents' i18n/perf/error-concurrency edits. Round73 measured 415 files / 1,333 classes
and 25,360 lines / 13,572 branches; Round74 sees 434 files / 1,396 classes and 26,525 lines /
14,628 branches. The overall movement is therefore NOT attributable to this task alone.
The six services in scope went from 0 lines each to 431 covered lines and 287 covered branches
combined (per-file table in the baseline's `measured.round74_tests.services`).

## Measurement run caveat

The instrumented full runner exited 1 at measurement time because of three peer-owned
TransactionBoundaryTests checks (`txn: old reader is stale after another writer's save`,
`txn: conflict keeps the committed session`, `txn: busy guard wrote nothing`). All six new
test-depth suites passed (no `depth.*` failure label). Coverage counters still reflect the
whole executed suite. A clean re-run after the peer fix is expected to keep these counters.

## Per-service counters (Round73 → Round74)

| file | line before | line after | line % | branch before | branch after | branch % |
|---|---:|---:|---:|---:|---:|---:|
| RecordingService.cs | 0/92 | 89/92 | 96.74 | 0/66 | 54/66 | 81.82 |
| DatasetService.cs | 0/85 | 85/85 | 100.00 | 0/70 | 49/70 | 70.00 |
| HumanConfirmationService.cs | 0/74 | 74/74 | 100.00 | 0/44 | 30/44 | 68.18 |
| ConstraintService.cs | 0/70 | 70/70 | 100.00 | 0/68 | 58/68 | 85.29 |
| NumberService.cs | 0/66 | 66/66 | 100.00 | 0/46 | 39/46 | 84.78 |
| FindReplaceService.cs | 0/59 | 47/47 | 100.00 | 0/52 | 57/58 | 98.28 |

FindReplaceService's valid denominator changed (59→47) because Round74 Cobertura reports the
nested record types (`FindOptions`, `Edit`, `PreviewPlan`, compiler closure) separately once
they are hit; the percentage is from the Round74 XML only.

## Reproduce (Windows, .NET SDK 9.0.321, dotnet-coverage 18.12.0)

```powershell
dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo
$tmp = "$PWD/.nf-logs/appcore-cov-tmp"; $env:TEMP = $tmp; $env:TMP = $tmp   # only needed by the local sandbox
$dll = (Resolve-Path app/windows/tests/NFStudio.App.Core.Tests/bin/Release/net8.0/NFStudio.App.Core.dll).Path
dotnet-coverage collect "dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build" `
  -f cobertura -o .nf-logs/appcore-coverage.xml -if $dll --nologo
python -X utf8 scripts/windows_csharp_coverage.py --check --scope appcore `
  --cobertura results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/coverage.cobertura.xml `
  --summary-json results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/summary.json
```

`dotnet-coverage` 18.12.0 is installed under the gitignored `.nf-cache/dotnet-tools` in this workspace
(absolute `-if` path is required; a bare filename filters everything out). NFStudio.App (WinUI)
is still not measured.