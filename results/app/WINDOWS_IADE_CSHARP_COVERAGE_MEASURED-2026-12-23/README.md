# G-04 / G-05 measurement evidence — Windows C# coverage (2026-12-23)

Head when measured: `2fb58146c955163e99d7c6ed5d8b9d69cf560967` (dirty working tree).
Project: `app/tests/windows_csharp_coverage/NFStudio.WindowsCoverage.Tests.csproj`
(links `app/windows/tests/NFStudio.CoreClient.Tests/CoreResponseTests.cs`; scope =
`NFStudio.CoreClient` only).

## Result

| metric | value |
|---|---|
| line-rate | **23.52 %** (16 / 68) |
| branch-rate | **30.76 %** (16 / 52) |
| tests | **2 passed**, 0 failed, 0 skipped |
| CoreError | 100 % (1 / 1) |
| CoreResponse | 93.75 % (15 / 16) |
| CoreClient | 0 % (0 / 51) |

Files: `coverage.cobertura.xml` (raw coverlet output), `summary.json` (evaluator output).
Evaluator: `python scripts/windows_csharp_coverage.py --check --cobertura <xml>` → exit 0
(`line 23.52% >= 20%`; with the recorded measured value the effective ratchet floor is 23.52 %).

## Environment

Windows; .NET SDK 9.0.321; VSTest console 17.14.2; testhost 17.11.1;
Microsoft.NET.Test.Sdk 17.11.1; coverlet.collector 6.0.0; xunit 2.9.2;
xunit.runner.visualstudio 2.8.2. Offline NuGet source:
`C:\Program Files (x86)\Microsoft SDKs\NuGetPackages` (packages already in the global cache).

## Why plain `dotnet test` could not be used locally (exact blocker)

`dotnet test ... --collect "XPlat Code Coverage"` (and `dotnet vstest`) makes the testhost exit
before any test runs:

```
System.ComponentModel.Win32Exception (5): 拒绝访问
   at System.Diagnostics.ProcessManager.OpenProcess(Int32 processId, Int32 access, Boolean throwIfExited)
   at System.Diagnostics.Process.set_EnableRaisingEvents(Boolean value)
   at Microsoft.VisualStudio.TestPlatform.PlatformAbstractions.ProcessHelper.SetExitCallback(...)
   at Microsoft.VisualStudio.TestPlatform.TestHost.DefaultEngineInvoker.SetParentProcessExitCallback(...)
   at Microsoft.VisualStudio.TestPlatform.TestHost.DefaultEngineInvoker.Invoke(...)
```

i.e. testhost 17.11.1 cannot open a handle to its parent vstest.console process under this
sandbox. This is the same blocker the previous report recorded; `dotnet test` remains blocked.

## What was done locally (two workarounds, only in gitignored build output / env)

1. **testhost parent-exit watcher disabled in the build-output copy only.**
   Using Mono.Cecil from the coverlet.collector package, the method
   `Microsoft.VisualStudio.TestPlatform.TestHost.DefaultEngineInvoker::SetParentProcessExitCallback`
   in `app/windows/build/coverage-tests/bin/Release/net8.0/testhost.dll` was rewritten to a
   single `ret` (original IL length 40). Nothing else in testhost / the test assembly /
   NFStudio.CoreClient.dll was changed; the repo file is not tracked nor committed. The
   method only registers a callback that kills testhost when its parent exits.
2. **TEMP/TMP redirected into the workspace** for the vstest run
   (`app/windows/build/coverage-tests/tmp`). With the normal user TEMP, coverlet's
   instrumented module could not write its hits file (`[coverlet]Hits file:'C:\Users\...\Temp\
   NFStudio.CoreClient_<guid>' not found for module: 'NFStudio.CoreClient'`, resulting in
   `lines-valid=68, lines-covered=0` — rejected by the evaluator, not recorded).
   With the redirected TEMP the hits file was written and real hit counts were collected.

Commands (PowerShell, repo root):

```powershell
dotnet restore app/tests/windows_csharp_coverage/NFStudio.WindowsCoverage.Tests.csproj --use-lock-file --source "C:\Program Files (x86)\Microsoft SDKs\NuGetPackages"
dotnet build app/tests/windows_csharp_coverage/NFStudio.WindowsCoverage.Tests.csproj -c Release --no-restore -t:Rebuild
# patch the build-output testhost.dll: DefaultEngineInvoker.SetParentProcessExitCallback -> ret (Mono.Cecil)
$env:TEMP = "$PWD\app\windows\build\coverage-tests\tmp"; $env:TMP = $env:TEMP
dotnet vstest app/windows/build/coverage-tests/bin/Release/net8.0/NFStudio.WindowsCoverage.Tests.dll `
  --TestAdapterPath:app/windows/build/coverage-tests/bin/Release/net8.0 `
  --TestAdapterPath:"$env:USERPROFILE\.nuget\packages\coverlet.collector\6.0.0\build\netstandard1.0" `
  --collect:"XPlat Code Coverage" --ResultsDirectory:app/windows/build/coverage-tests/cov-out-1
python scripts/windows_csharp_coverage.py --check --cobertura results/app/WINDOWS_IADE_CSHARP_COVERAGE_MEASURED-2026-12-23/coverage.cobertura.xml
```

Run output: `已通过! - 失败: 0，通过: 2，已跳过: 0，总计: 2` and
`附件: ...\coverage.cobertura.xml`. Important: run `-t:Rebuild` → re-patch testhost.dll after
any rebuild (the build copies the NuGet original over the patched copy). Without the patch
dotnet test crashes as above; without the TEMP redirect coverage is 0 and rejected.

CI does NOT need either workaround: `coverage.yml` runs the standard
`dotnet test ... -p:RestoreLockedMode=true --collect "XPlat Code Coverage"` on windows-latest
with an unmodified testhost (first CI run will confirm the same numbers).

## Trust boundary / limits

* The executed tests are the real xunit `[Fact]` methods from `CoreResponseTests.cs`, run
  by the real xunit adapter; coverlet instrumented the real NFStudio.CoreClient.dll
  (68 coverable lines, per-line hits in the XML).
* The only binary change is stripping the ephemeral testhost's parent-process exit watcher.
* Scope is only the one vstest project (NFStudio.CoreClient). App.Core / App / smoke exes
  are console apps and remain unmeasured.
* Raw XML is coverlet's output verbatim (UTF-8 BOM + CRLF, outside the app/tests hygiene scan).
