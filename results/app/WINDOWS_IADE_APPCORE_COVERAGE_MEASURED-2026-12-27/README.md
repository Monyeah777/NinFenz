# NFStudio.App.Core coverage — Round75 branch-80 (2026-12-27)

Real dotnet-coverage 18.12.0 measurement of the existing console runner at HEAD adcf6ec06
(dirty worktree also carrying parallel agents' edits and tests).

- line: **24,517 / 26,656 = 91.98 %** (Round74 87.76 %; line target >=60 and goal >=80 met)
- branch: **12,105 / 14,756 = 82.03 %** (Round74 75.32 %; branch target >=70 met, goal >=80 met)
- Round74 branch gap to 80 %: 685 branches. Round75 is above the 80 % goal by 300 covered branches.
- classes / files: 1,400 / 434 (Round74: 1,396 / 434)
- runner: plain `dotnet run` PASS exit 0 (~82 s); instrumented coverage run PASS exit 0 (86 s)
- coverage XML SHA256: DCF285723A8F1E329B45D2A1FB46A8586B6B2D32BA6DE0CABFE6214A60539C7B

## What changed (branch-80)

Added managed `CoreClient.CreateForTest` contract suites for 22 thin Studio control-plane wrappers
that previously had only 1 covered branch each. Each test asserts the real wire op id, argument
trimming/omission for optional fields, confirm/reason write gates, success and error envelope
propagation, and invalid-JSON boundaries. Registered in `Program.cs` (12 new test files + helper;
628 `check(...)` assertion sites).

Also fixed `ProtectionLockService.Create(...)` when `digest` is left blank: it attached the caller's
`target` JsonNode to its pending create request and then passed the same node into `Digest(target)`,
which threw `InvalidOperationException` (node already has a parent) before any core op. Create now
clones `target` for the digest probe and for the request, so the documented blank-digest recompute
path works and the caller's target remains reusable. Tests cover digest recompute, missing digest
result, digest failure short-circuit, and target reuse after the call.

## Attribution (honest)

Whole-suite counters include parallel agents' edits on the same dirty worktree at HEAD adcf6ec06.
Round74 had 26,525 valid lines / 14,628 valid branches; Round75 sees 26,656 / 14,756, and several
files changed denominators (ProductionOrderService branches 554->672, WorkbenchSessionStore 28->44,
ActionUndo 130->124, Localization 18->12).

The 22 wrapper files targeted here contribute **+1,004 covered lines / +907 covered branches**
(per-file Round74 XML -> Round75 XML delta). The remaining movement comes from parallel agents'
source/test edits (e.g. StartupDiag +70 branches, ProductionOrderService +69, WorkbenchCodeOps +21,
WorkbenchSessionStore +13, AccessibilityZoomLayout +10) and small drops elsewhere
(Localization -4, ActionUndo -6). Totals are therefore NOT attributable to branch-80 alone.

## Per-wrapper counters (Round74 -> Round75)

| file | line before | line after | line % | branch before | branch after | branch % |
|---|---:|---:|---:|---:|---:|---:|
| AiActionsService.cs | 4/51 | 51/51 | 100.00 | 1/68 | 67/68 | 98.53 |
| CardService.cs | 4/43 | 43/43 | 100.00 | 1/60 | 56/60 | 93.33 |
| CandidatesService.cs | 4/72 | 72/72 | 100.00 | 1/54 | 53/54 | 98.15 |
| PointService.cs | 4/49 | 49/49 | 100.00 | 1/48 | 48/48 | 100.00 |
| MyActionsService.cs | 4/47 | 47/47 | 100.00 | 1/48 | 48/48 | 100.00 |
| TaskCenterService.cs | 4/60 | 60/60 | 100.00 | 1/48 | 46/48 | 95.83 |
| PackageSourceService.cs | 5/58 | 58/58 | 100.00 | 1/46 | 46/46 | 100.00 |
| AiLedgerService.cs | 5/49 | 49/49 | 100.00 | 1/48 | 45/48 | 93.75 |
| ProviderService.cs | 4/56 | 56/56 | 100.00 | 1/44 | 43/44 | 97.73 |
| IadeWorkspaceService.cs | 7/98 | 98/98 | 100.00 | 1/42 | 42/42 | 100.00 |
| ProtectionLockService.cs | 4/42 | 42/42 | 100.00 | 1/42 | 41/42 | 97.62 |
| ProjectionService.cs | 4/32 | 32/32 | 100.00 | 1/44 | 41/44 | 93.18 |
| SlotTasksService.cs | 4/50 | 50/50 | 100.00 | 1/40 | 38/40 | 95.00 |
| ReadingSetService.cs | 4/46 | 46/46 | 100.00 | 1/38 | 38/38 | 100.00 |
| DiffService.cs | 4/41 | 41/41 | 100.00 | 1/38 | 38/38 | 100.00 |
| AssemblyViewService.cs | 1/18 | 18/18 | 100.00 | 1/38 | 38/38 | 100.00 |
| VariablesService.cs | 4/46 | 46/46 | 100.00 | 1/38 | 37/38 | 97.37 |
| OfflineTaskPackageService.cs | 4/44 | 44/44 | 100.00 | 1/38 | 37/38 | 97.37 |
| MappingService.cs | 5/67 | 67/67 | 100.00 | 1/36 | 36/36 | 100.00 |
| RegressionService.cs | 4/39 | 39/39 | 100.00 | 1/32 | 32/32 | 100.00 |
| ObjectTypeService.cs | 4/56 | 56/56 | 100.00 | 1/30 | 30/30 | 100.00 |
| ContextService.cs | 4/31 | 31/31 | 100.00 | 1/30 | 29/30 | 96.67 |

The 21 still-uncovered branches in these 22 files are defensive/rare optional combinations or
JsonNode parse error paths that the bridge never reaches; no exclusion or empty-assertion was used.

## Reproduce (Windows, .NET SDK 9.0.321, dotnet-coverage 18.12.0)

```powershell
dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo
$tmp = "$PWD/.nf-logs/branch80/covtmp"; $env:TEMP = $tmp; $env:TMP = $tmp
$dll = (Resolve-Path app/windows/tests/NFStudio.App.Core.Tests/bin/Release/net8.0/NFStudio.App.Core.dll).Path
& ./.nf-cache/dotnet-tools/dotnet-coverage.exe collect "dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build" `
  -f cobertura -o .nf-logs/branch80/coverage.cobertura.xml -if $dll --nologo
Copy-Item .nf-logs/branch80/coverage.cobertura.xml results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/coverage.cobertura.xml -Force
python -X utf8 scripts/windows_csharp_coverage.py --check --scope appcore --cobertura results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/coverage.cobertura.xml --summary-json results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/summary.json
```

`dotnet-coverage` 18.12.0 is installed under the gitignored `.nf-cache/dotnet-tools` and needs an
absolute `-if` path (a bare filename filters everything out). The evaluator keeps the declared
floors at 60 (line) / 70 (branch); the effective ratchet floors rise with the recorded measurement
to 91.98 / 82.03.