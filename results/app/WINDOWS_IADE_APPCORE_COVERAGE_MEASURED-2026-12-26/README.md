# G-04 measurement evidence — NFStudio.App.Core coverage (2026-12-26)

Head when measured: `2356d95de62a9f7669f43984dc8a17e10289fa89` (dirty working tree: A-02
App-layer JSON cleanup edits from other sessions). Measured module: `NFStudio.App.Core.dll`.

## Result

| metric | covered / valid | rate |
|---|---|---|
| line | 19,448 / 25,360 | **76.69 %** |
| branch | 8,102 / 13,572 | **59.70 %** |
| files | 415 source files, 1,333 classes | — |

Existing suite: `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build`
→ `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots +
setmarkdown + session store + print paginator + asset library`, exit 0 (3.06 s plain run).
The runner does not print a test count; `App.Core.Tests` has 72 `.cs` files with ~5,891
static `check(...)` call sites (source count, not a runtime count).

Acceptance: line≥60 % **met** (76.69 %); branch≥70 % **NOT met** (59.70 %, gap 10.30 pp /
1,399 branches). The 80 % goal is not met: 840 more lines and 2,756 more branches would be
needed. No product logic or existing threshold was changed to chase the number; no new
tests were added for this measurement — it is the coverage of the existing console suite.

Line 76.69 % ≥ 60 % is recorded in
`results/app/WINDOWS_IADE_APPCORE_COVERAGE_BASELINE-2026-12-26.json` (declared
`min_line_rate_percent: 60`, measured-value ratchet floor 76.69 %). Branch 59.70 % is
recorded as `min_branch_rate_percent: 59.7` so it cannot silently regress; the 70 % target
remains unmet and is written in `targets.branch_target_met: false`.

Files:

* `coverage.cobertura.xml` — raw dotnet-coverage Cobertura output (UTF-8 BOM + CRLF, 6.5 MB,
  sha256 `CF9CCFC8643C396BC1F507726BE8BE822E6419088408AFCDC39094430471B803`), only package
  `NFStudio.App.Core`;
* `summary.json` — evaluator output for `--scope appcore` (`ok: true`, issues `[]`);
* `README.md` — this file.

Evaluator:
`python scripts/windows_csharp_coverage.py --check --scope appcore --cobertura results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-26/coverage.cobertura.xml`
→ exit 0, `CSHARP COVERAGE: ok (scope appcore; line 76.69% >= 76.69%; branch 59.70% >= 59.70%)`.

## How it was measured

`NFStudio.App.Core.Tests` is a console exe (not xunit/vstest), so `dotnet test --collect`
cannot see it. `dotnet-coverage` 18.12.0 starts the real `dotnet run` process with its
profiler (Microsoft Instrumentation Engine) and instruments `NFStudio.App.Core.dll` in the
test output; only that one assembly is in `--include-files` (absolute path).

```powershell
dotnet tool install dotnet-coverage --version 18.12.0 --tool-path .nf-cache/dotnet-tools
dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo
$dll = (Resolve-Path app/windows/tests/NFStudio.App.Core.Tests/bin/Release/net8.0/NFStudio.App.Core.dll).Path
& ./.nf-cache/dotnet-tools/dotnet-coverage.exe collect `
  "dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build" `
  -f cobertura -o .nf-logs/appcore-probe2.xml -if $dll --nologo
# in this sandbox the tool could not write directly under results/ (Access denied); the
# XML was copied byte-for-byte:
Copy-Item .nf-logs/appcore-probe2.xml results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-26/coverage.cobertura.xml
python scripts/windows_csharp_coverage.py --check --scope appcore `
  --cobertura results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-26/coverage.cobertura.xml `
  --summary-json results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-26/summary.json
```

Environment: Windows; .NET SDK 9.0.321; dotnet-coverage 18.12.0; `App.Core.Tests` targets
net8.0 and ran on the installed .NET 8 runtime. The real test command printed PASS and
exit code 0. The verbose dotnet-coverage log shows `NFStudio.App.Core.dll` was loaded from
the Release output and instrumented; the XML carries per-line hits and per-branch
`condition-coverage` for 415 files.

Important filter detail: `-if NFStudio.App.Core.dll` (bare file name) matched nothing and
produced a zero-line XML; the absolute path is required. The evaluator rejects that
zero-line XML (and the branch floor rejects zero branch data), so it was never recorded.

## Sandbox-only workarounds (not needed on a GitHub runner)

* `TEMP` / `TMP` were redirected to `.nf-logs/appcore-cov-tmp`: with the normal user TEMP
  dotnet-coverage failed with `Access to the path 'C:\Users\...\Temp\<guid>' is denied`
  when creating its session directory.
* `-o results/...` failed with `Access to the path ... is denied`; the tool wrote under
  `.nf-logs/` and PowerShell copied the unchanged XML to this evidence folder.
* A repo-local `.config/dotnet-tools.json` manifest was attempted; in this sandbox dotnet
  refused it (`文件 ... 来自另一台计算机，而且可能会被阻止`). The pinned `dotnet tool install
  --version 18.12.0 --tool-path ...` step is used instead (no manifest committed).

The new CI job `windows-appcore-coverage` in `.github/workflows/coverage.yml` performs
the standard build → install pinned dotnet-coverage → collect → `--check --scope appcore`
→ upload artifact sequence on `windows-latest` (writing to `RUNNER_TEMP`). It needs no
such workarounds. First CI run still has to confirm the same numbers.

## Trust boundary / limits

* Tests executed are the real existing `NFStudio.App.Core.Tests` console checks; no test
  was copied or mocked for the coverage run. Only the real `NFStudio.App.Core.dll` is
  instrumented and reported. `NFStudio.App.Core.Tests`, `NFStudio.CoreClient`,
  `BouncyCastle` and the BCL are outside the include filter.
* `NFStudio.App` (WinUI exe), smoke exes and the test runner itself remain unmeasured.
* For the same reason, the 59.70 % branch rate is the existing suite's coverage; raising
  it to 70 % / 80 % needs real tests for the uncovered services (below), not a threshold
  change or exclusions.

## Largest remaining branch gaps (from the XML)

| file | branches covered | lines covered |
|---|---|---|
| `ProductionOrderService.cs` | 0 / 514 | 0 / 580 |
| `Domain/Orders/OrderDetailPanelsViewModel.cs` | 15 / 236 | 102 / 323 |
| `Domain/Orders/OrdersGoalViewModel.cs` | 0 / 206 | 0 / 195 |
| `ReflowService.cs` | 0 / 206 | 0 / 186 |
| `ComboWorkbenchService.cs` | 3 / 118 | 8 / 111 |
| `RecipeCardService.cs` | 0 / 108 | 0 / 103 |
| `Domain/Orders/OrderPanelParser.cs` | 272 / 378 | 287 / 291 |
| `InductionService.cs` | 1 / 104 | 5 / 121 |
| `RecipeUpgradeService.cs` | 0 / 96 | 0 / 105 |
| `HomePaths.cs` | 40 / 122 | 92 / 171 |
| `ProductionService.cs` | 0 / 78 | 1 / 93 |
| `QaService.cs` | 0 / 76 | 0 / 52 |

91 of 415 files have zero line hits (3,882 lines, 3,098 branches); 124 files are below
50 % line coverage. Closing the 70 % branch target needs +1,399 covered branches; the 80 %
goal needs +2,756 branches and +840 lines.
