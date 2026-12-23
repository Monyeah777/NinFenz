# Windows C# coverage project (G-04)

Why this exists: the Windows tree has exactly one vstest/xunit project
(`app/windows/tests/NFStudio.CoreClient.Tests`). `NFStudio.App.Core.Tests` and the
smoke projects are console exes, so `dotnet test --collect "XPlat Code Coverage"` cannot
measure them. This project links the existing `CoreResponseTests.cs` (no test logic is
duplicated) and adds `coverlet.collector` 6.0.0 so the same two tests emit
`coverage.cobertura.xml`. Scope of the number = `NFStudio.CoreClient`.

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

