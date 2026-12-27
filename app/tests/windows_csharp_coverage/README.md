# Windows C# coverage project (G-04)

Why this exists: the Windows tree has exactly one vstest/xunit project
(`app/windows/tests/NFStudio.CoreClient.Tests`). `NFStudio.App.Core.Tests` and the
smoke projects are console exes, so `dotnet test --collect "XPlat Code Coverage"` cannot
measure them. This project links the existing `CoreResponseTests.cs` (no test logic is
duplicated) and adds `coverlet.collector` 6.0.0 so the same two tests emit
`coverage.cobertura.xml`. Scope of the number = `NFStudio.CoreClient`.

`NFStudio.App.Core` (the console runner, 2026-12-26) is measured separately with
`dotnet-coverage` attached to the real `NFStudio.App.Core.Tests` exe — see the
"NFStudio.App.Core coverage" section at the end of this file.

Usage (Windows, nuget.org reachable or packages cached):

```powershell
dotnet test app/tests/windows_csharp_coverage/NFStudio.WindowsCoverage.Tests.csproj -c Release `
  --collect "XPlat Code Coverage" --results-directory .nf-logs/csharp-coverage
python scripts/windows_csharp_coverage.py --check --results-dir .nf-logs/csharp-coverage
```

The threshold ratchet lives in
`results/app/WINDOWS_IADE_CSHARP_COVERAGE_BASELINE-2026-12-23.json`. CI job:
`coverage.yml` → `windows-dotnet-coverage` (uploads the Cobertura XML + TRX + summary).

Build output is redirected to `app/windows/build/coverage-tests/` (gitignored) by
`Directory.Build.props` so generated CRLF `.json/.txt` files never land under `app/tests`
where `test_text_hygiene.py` scans them.

## Dependency lock (G-05)

`packages.lock.json` is committed next to this project and
`RestorePackagesWithLockFile=true` is set. CI restores/tests with locked mode:

```powershell
dotnet restore app/tests/windows_csharp_coverage/NFStudio.WindowsCoverage.Tests.csproj --locked-mode
dotnet test  app/tests/windows_csharp_coverage/NFStudio.WindowsCoverage.Tests.csproj -c Release -p:RestoreLockedMode=true
```

Offline generation/verification used the local SDK package folder:
`dotnet restore ... --use-lock-file --source "C:\Program Files (x86)\Microsoft SDKs\NuGetPackages"`.
Note: `dotnet restore` on Windows writes the lock file with CRLF; this repo's
`test_text_hygiene.py` scans `app/tests/**/*.json` and requires LF, so after regenerating the
lock file convert it to LF (the committed copy is LF).

## Measured baseline (2026-12-23)

`results/app/WINDOWS_IADE_CSHARP_COVERAGE_BASELINE-2026-12-23.json` now carries a real
measurement: **line 23.52% (16/68), branch 30.76% (16/52)** with 2/2 tests passing
(CoreError 1/1, CoreResponse 15/16, CoreClient 0/51). Evidence:
`results/app/WINDOWS_IADE_CSHARP_COVERAGE_MEASURED-2026-12-23/`.

Local reproduction under the DSH sandbox (plain `dotnet test` is still blocked there by
`Win32Exception (5)` in testhost's parent-process watcher) is documented in that evidence
folder's README: patch the build-output copy of testhost.dll to skip
`SetParentProcessExitCallback`, redirect TEMP/TMP into the workspace so coverlet can write
its hits file, and run `dotnet vstest ... --collect "XPlat Code Coverage"`. CI does not use
that workaround: it runs the standard `dotnet test --collect` on a normal Windows runner.

## NFStudio.App.Core coverage (2026-12-26, dotnet-coverage 18.12.0)

`NFStudio.App.Core.Tests` is still a console exe; it runs with `dotnet run ... -c Release`
and exits 0 with `PASS`. To measure the real `NFStudio.App.Core.dll` without adding an
xunit copy, `dotnet-coverage` attaches its profiler to that process and instruments only
the assembly (absolute `--include-files` path; a bare file name matches nothing):

```powershell
dotnet tool install dotnet-coverage --version 18.12.0 --tool-path .nf-cache/dotnet-tools
dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo
$dll = (Resolve-Path app/windows/tests/NFStudio.App.Core.Tests/bin/Release/net8.0/NFStudio.App.Core.dll).Path
& ./.nf-cache/dotnet-tools/dotnet-coverage.exe collect `
  "dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build" `
  -f cobertura -o .nf-logs/appcore-coverage/coverage.cobertura.xml -if $dll
python scripts/windows_csharp_coverage.py --check --scope appcore `
  --results-dir .nf-logs/appcore-coverage --summary-json .nf-logs/appcore-coverage/summary.json
```

Latest result (Round76 coverage-gaps, 2026-12-27, dirty worktree at HEAD f18eda133 with parallel agents' edits):
**line 92.32% (24,618 / 26,666), branch 83.46% (12,336 / 14,780)** across 434 files and
1,400 classes of `NFStudio.App.Core`. Line≥60% met and ≥80% goal met; branch≥70% met and
branch≥80% goal met. Recorded in
`results/app/WINDOWS_IADE_APPCORE_COVERAGE_BASELINE-2026-12-26.json` (declared line floor
60, branch floor 70.0; effective ratchet floors now follow the measured 92.32 / 83.46)
and evidence in `results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/`.
Round76 added behavior/error/boundary suites for ProductionOrderService, OrderFileLock,
HomePaths, DatasetText and DeliveryService.Verification (+99 covered lines / +203 covered
branches in the four targeted files; whole-suite +101/+231 also includes parallel edits;
denominators +10 valid lines / +24 valid branches from peer source edits). No production
source was changed by coverage-gaps and thresholds were not lowered. See the evidence README
for the per-file table and honest attribution.
Earlier rounds: Round75 91.98% / 82.03%; Round74 87.76% / 75.32%; Round72 76.69% / 59.70%; Round73 83.33% / 70.20%
(evidence in `...-2026-12-27/`, `...-2026-12-26/` and `...-2026-12-26-R3/`). CI job:
`coverage.yml` → `windows-appcore-coverage`.

DSH-sandbox-only details: set `TEMP`/`TMP` to a workspace directory before the collect
(the tool cannot create its session directory in the normal user TEMP here) and write the
XML under `.nf-logs/` then copy it to `results/` (`dotnet-coverage` got Access denied
writing directly into `results/`). CI writes to `RUNNER_TEMP` without these workarounds.
