# NFStudio.App.Core coverage — Round76 coverage-gaps (2026-12-27)

Real `dotnet-coverage` 18.12.0 measurement of the existing console runner at HEAD `f18eda1336b6ccf02ea9ac491db324bf6ba4662b`
(dirty worktree also carrying parallel agents' source/test edits).

- line: **24,618 / 26,666 = 92.32 %** (Round75 91.98 %; line target >=60 and goal >=80 met)
- branch: **12,336 / 14,780 = 83.46 %** (Round75 82.03 %; branch target >=70 met, goal >=80 met)
- files / classes: 434 / 1,400 (same as Round75)
- runner: plain `dotnet run` PASS exit 0 (~82.5 s); instrumented coverage run PASS exit 0 (~84.8 s)
- coverage XML SHA256: `C5A446D996F6F29591DB6766722E4445371B9E2BDF3AFB78374326D712A0E42B`
- declared floors unchanged: line 60, branch 70.0; effective ratchet floors are now **92.32 / 83.46**.

## What changed (Round76 coverage-gaps)

Added five real behavior/error/boundary test files (220 `check(...)` sites), wired from the existing
`ProductionOrderServiceTests.Run` entry point (already registered in `Program.cs`; no `Program.cs` edit):

- `ProductionOrderServiceContractTests.cs` — through the product's managed `CoreClient.CreateForTest` seam
  (same `Call` / `CoreResponse.Parse` path): ten `order-list` envelope drift cases must fall back to
  per-file `order-check` without losing rows, all per-file error / invalid-without-issues / missing-summary
  branches, wrong scalar JSON kinds; `ReadOrderDetail` non-string/null canonical/latest_run and parser
  failure; `CreateDraft` / `GoalProposalCreate` core failure and empty-canonical paths; `SetParams`
  validation/edit/canonical failures, expected-digest `order-check` failure, and the second-line
  `AtomicFile.WriteAllTextIfUnchanged` CAS race (`NF-ORD-008`, external bytes preserved); `ParamsView`
  core failures; `LockChangeLatest` success request shape/short-circuits and `LockShow` upgrade failure.
- `OrderFileLockBoundaryTests.cs` — stale guard (>10 s) reclaim, fresh guard busy wait to deadline,
  15 stale-format/old-vs-fresh/foreign-host/expired/dead-pid lock cases, and `Dispose` must keep a lock
  whose on-disk content is non-object/corrupt/wrong-format/foreign lock_id.
- `HomePathsLifecycleTests.cs` — `EnsureLayout` migrated_from + idempotence; instance lock held by a real
  live other pid (fail-closed, owner bytes preserved), dead-pid reclaim, heartbeat/release/foreign pid,
  corrupt-lock 2-minute grace; `RunMaintenance` exact retention set (tmp >7d, portable backups >30d,
  startup logs >30d, crashes newest 20, restore-* dirs >30d, user backups kept), idempotence and missing root.
- `DatasetTextBoundaryTests.cs` — `NodeText` for every JSON kind/nullable/undefined, RawOrNull/JoinArray/
  ArrayCount non-array boundaries, IssueLine severity/null-position formatting, long digest ellipsis,
  null/non-array enum, show/verify/import/data-check digest variants, ResolvedText primitive/table/identity
  null boundaries, rows-mode variants, binding-check/swap formatting, ReadRendered table/raw branches,
  empty manifest defaults.
- `DeliveryVerificationBoundaryTests.cs` — real zips: missing/non-zip/corrupt-json/non-object manifest,
  schema/missing-set/formats-set/delivered-order/unsupported-format rejection, html-only and md-without-
  markdown-hash packages, markdown hash mismatch, declared/actual entry name/case/count/length/hash cases,
  duplicated declared paths/missing expected format, schema2 valid source snapshot with ABI mismatch and
  same-ABI rebuild failure rejected without output, schema2 missing entry/hash/blank ABI/bad assembly hash.

No production source was changed by coverage-gaps. The tested behavior was already correct; no real
defect was found in this scope, so there is no source fix from this task. No exclusion or empty assertion
was added and no threshold was lowered.

## Per-target counters (Round75 XML -> Round76 XML)

| file | line before | line after | line % | branch before | branch after | branch % | branch gap before -> after |
|---|---:|---:|---:|---:|---:|---:|---:|
| ProductionOrderService.cs | 694/767 | 745/777 | 95.88 | 480/672 | 559/680 | 82.21 | 192 -> 121 (-79) |
| HomePaths.cs | 84/171 | 114/171 | 66.67 | 39/122 | 73/122 | 59.84 | 83 -> 49 (-34) |
| DatasetText.cs | 169/183 | 183/183 | 100.00 | 184/256 | 242/256 | 94.53 | 72 -> 14 (-58) |
| DeliveryService.Verification.cs | 78/83 | 82/83 | 98.80 | 84/138 | 116/138 | 84.06 | 54 -> 22 (-32) |

The four targeted files alone contribute **+99 covered lines / +203 covered branches**. Whole-suite
movement is **+101 lines / +231 branches**; the remaining +2/+28 comes from parallel agents' edits/tests
on the same dirty worktree. Denominators moved by **+10 valid lines / +24 valid branches** from peer
source edits (ProductionOrderService alone +10 valid lines / +8 valid branches); totals are therefore
NOT attributable to coverage-gaps alone.

## Reproduce (Windows, .NET SDK 9.0.321, dotnet-coverage 18.12.0)

```powershell
dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo
New-Item -ItemType Directory -Force .nf-logs/coverage-gaps/covtmp | Out-Null
$env:TEMP = "$PWD/.nf-logs/coverage-gaps/covtmp"; $env:TMP = $env:TEMP
$dll = (Resolve-Path app/windows/tests/NFStudio.App.Core.Tests/bin/Release/net8.0/NFStudio.App.Core.dll).Path
& ./.nf-cache/dotnet-tools/dotnet-coverage.exe collect "dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build" `
  -f cobertura -o .nf-logs/coverage-gaps/coverage.cobertura.xml -if $dll --nologo
Copy-Item .nf-logs/coverage-gaps/coverage.cobertura.xml results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/coverage.cobertura.xml -Force
python -X utf8 scripts/windows_csharp_coverage.py --check --scope appcore --cobertura results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/coverage.cobertura.xml --summary-json results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/summary.json
```

Evaluator result: `CSHARP COVERAGE: ok (scope appcore; line 92.32% >= 92.32%; branch 83.46% >= 83.46%)`.
`python scripts/windows_csharp_coverage.py --self-test` passed and `python -m pytest app/tests/test_windows_csharp_coverage.py -q`
gave 12 passed. `dotnet-coverage` 18.12.0 is installed under the gitignored `.nf-cache/dotnet-tools`; an
absolute `-if` path and workspace TEMP/TMP are required in this sandbox. CI writes to `RUNNER_TEMP`.