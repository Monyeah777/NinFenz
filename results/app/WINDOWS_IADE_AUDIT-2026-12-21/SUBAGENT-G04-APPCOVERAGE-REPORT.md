# G-04 App.Core 覆盖率补测报告（2026-12-26）

- tree: `tree-8e24d54d8f5d9ac3`; task: `g-04`
- 测量时 Head: `2356d95de62a9f7669f43984dc8a17e10289fa89`（工作树含其它并行会话的 dirty 改动）
- 测量模块：仅 `NFStudio.App.Core.dll`（程序集内 415 个源码文件 / 1,333 个 class）

## 结果（真实 Cobertura 计数器）

| 指标 | covered / valid | rate | 验收对照 |
|---|---:|---:|---|
| line | 19,448 / 25,360 | **76.69 %** | ≥60 **达标**；80 目标未达（还差 840 行） |
| branch | 8,102 / 13,572 | **59.70 %** | **≥70 未达标**（差 10.30 pp / 1,399 条分支）；80 目标差 2,756 条 |

现有 `NFStudio.App.Core.Tests` console runner 原样真实运行：
`dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build`
→ `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`，exit 0（无采集 3.06 s）；挂上采集器后同样 PASS。
该 runner 不打印测试数：72 个 `.cs`、约 5,891 个 `check(...)` 静态调用点（源码计数，不是运行计数）。

**结论：line 达标，branch 未达标，80 % 目标未达。** 没有新增/复制测试来凑数，没有改产品逻辑，也没有把应计文件踢出分母。

## 怎么量出来的 / 复现

`NFStudio.App.Core.Tests` 仍是 console exe（非 xunit/vstest）。用 `dotnet-coverage` 18.12.0 的 profiler 附加到真实的 `dotnet run` 进程，动态插桩 `NFStudio.App.Core.dll`；`--include-files` 用**绝对路径**只保留该程序集（裸文件名会匹配不到，产出的 0 行 XML 被 evaluator 拒绝，没有记录）。

```powershell
dotnet tool install dotnet-coverage --version 18.12.0 --tool-path .nf-cache/dotnet-tools
dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo
$dll = (Resolve-Path app/windows/tests/NFStudio.App.Core.Tests/bin/Release/net8.0/NFStudio.App.Core.dll).Path
$env:TEMP = "$PWD\.nf-logs\appcore-cov-tmp"; $env:TMP = $env:TEMP   # 仅本机沙箱需要
& ./.nf-cache/dotnet-tools/dotnet-coverage.exe collect `
  "dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build" `
  -f cobertura -o .nf-logs/appcore-probe2.xml -if $dll --nologo
Copy-Item .nf-logs/appcore-probe2.xml results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-26/coverage.cobertura.xml
python scripts/windows_csharp_coverage.py --check --scope appcore `
  --cobertura results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-26/coverage.cobertura.xml `
  --summary-json results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-26/summary.json
```

实际输出：`CSHARP COVERAGE: ok (scope appcore; line 76.69% >= 76.69%; branch 59.70% >= 59.70%)`，exit 0。
环境：Windows；.NET SDK 9.0.321；dotnet-coverage 18.12.0；App.Core.Tests 目标 net8.0。

## 本仓库改动

- `results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-26/`：`coverage.cobertura.xml`（raw，6.5 MB，sha256 `CF9CCFC8643C396BC1F507726BE8BE822E6419088408AFCDC39094430471B803`）、`summary.json`、`README.md`（环境/命令/信任边界/剩余缺口）。
- `results/app/WINDOWS_IADE_APPCORE_COVERAGE_BASELINE-2026-12-26.json`（新增）：`min_line_rate_percent: 60`（从原 20 口径上调，未调松）；`measured` 回填 76.69 % / 59.70 %；`min_branch_rate_percent: 59.7`（按实测设的防回退闸，不是把验收 70 改成 59.7）；`targets` 明确 `line_target_met: true` / `branch_target_met: false` / `goal_met: false`。
- `scripts/windows_csharp_coverage.py`：加 `--scope {coreclient,appcore}`（默认仍是 `coreclient`，旧的 CoreClient 23.52 % 证据原样通过）；支持可选的 `min_branch_rate_percent` 实测棘轮；summary 增加 `scope` / `effective_line_floor_percent` / `branch_*`；`--self-test` 增加 branch floor / 零分支 / branch ratchet 断言。
- `.github/workflows/coverage.yml`：新增独立 job `windows-appcore-coverage`（windows-latest，20 min；`setup-dotnet` 9.0.x 对齐实测 SDK 9.0.321，net8.0 测试照常运行）：build `NFStudio.App.Core.Tests`（Release）→ `dotnet tool install dotnet-coverage --version 18.12.0 --tool-path "$env:RUNNER_TEMP/dotnet-tools"` → collect（绝对路径 `-if ...NFStudio.App.Core.dll`）→ `python scripts/windows_csharp_coverage.py --check --scope appcore --results-dir "$env:RUNNER_TEMP/appcore-coverage" --summary-json ...` → always 上传 artifact。原 `windows-dotnet-coverage` job 未改。
- `app/tests/test_windows_csharp_coverage.py`：新增 5 个断言（App.Core baseline 形状/不调松、实测与 XML 真实计数器一致、line 通过但 branch 回退必须红、零分支数据必须红、workflow 固定 dotnet-coverage 18.12.0 且用 `--scope appcore`）。
- `app/tests/windows_csharp_coverage/README.md`：补 App.Core 的测量命令、结果、本机沙箱注意事项。

没有改 `app/windows/src/**` 的任何产品逻辑，没有改 `app/windows/tests/NFStudio.App.Core.Tests/**` 的测试内容，没有动 GATES/SELF_AUDIT/conftest/tests list，没有 commit、没有 git reset。

## 未达目标 / 剩余

- branch 要过 70 % 还需 **1,399** 条 covered branches；到 80 % 目标需 +2,756 条分支和 +840 行。
- 91 / 415 个文件 line hit 为 0（共 3,882 行 / 3,098 条分支）；124 个文件 line < 50 %。
- 最大分支缺口（covered/valid）：`ProductionOrderService.cs` 0/514（0/580 行）、`OrderDetailPanelsViewModel.cs` 15/236（102/323 行）、`OrdersGoalViewModel.cs` 0/206、`ReflowService.cs` 0/206、`ComboWorkbenchService.cs` 3/118、`RecipeCardService.cs` 0/108、`OrderPanelParser.cs` 272/378、`InductionService.cs` 1/104、`RecipeUpgradeService.cs` 0/96、`HomePaths.cs` 40/122、`ProductionService.cs` 0/78、`QaService.cs` 0/76。
- 要达标只能给这些真实服务补真实测试（本次验收范围是“量现有 App.Core.Tests 的 Check”，没有为了数字新增测试）。
- `NFStudio.App`（WinUI exe）、smoke exes、测试 runner 自身仍未测；不在本次 App.Core 范围。

## 设计偏差 / 限制（如实）

- 本机沙箱：`TEMP/TMP` 必须指到工作区（正常用户 TEMP 下 dotnet-coverage 创建 session 目录 Access denied）；`dotnet-coverage -o` 直接写 `results/` 也 Access denied，所以先写 `.nf-logs/` 再 PowerShell 原样复制；CI 写 `RUNNER_TEMP`，不需要这些绕路。
- 尝试写仓库内 `.config/dotnet-tools.json` 本地工具清单：本机 dotnet 报“文件来自另一台计算机，可能会被阻止”并拒绝 restore（unblock 无效），已删除该临时文件；改用 lead 允许的“安装步骤”：workflow 固定 `dotnet-coverage 18.12.0` + `--tool-path`。未提交流程清单。
- 旧 CoreClient baseline（`WINDOWS_IADE_CSHARP_COVERAGE_BASELINE-2026-12-23.json`，min 20 / measured 23.52）未改，因为两个 scope 的分母不同（68 行 vs 25,360 行），混在一个 rate 里会失真。App.Core 的 min_line_rate_percent=60 记在新 baseline。若要求“单一 baseline 代表总覆盖”，需要另行决定合并口径。
- 没有在真实 GitHub Runner 上跑 workflow；本机用与 workflow 相同的命令（`RUNNER_TEMP` 指向 `.nf-logs/ci-sim`，另设工作区 TEMP）完整走通 build → install → collect → `--check --scope appcore` → summary，两次采集的六个计数器完全一致（19448/25360、8102/13572）；XML sha256 因 timestamp 异，不同次为 `78A613...`。

## 验证记录（本次实际跑过）

- `python scripts/windows_csharp_coverage.py --self-test` → exit 0（含 branch floor）。
- `python scripts/windows_csharp_coverage.py --check --scope appcore --cobertura results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-26/coverage.cobertura.xml --summary-json ...` → exit 0，`ok: true`，issues `[]`。
- `python scripts/windows_csharp_coverage.py --check --cobertura results/app/WINDOWS_IADE_CSHARP_COVERAGE_MEASURED-2026-12-23/coverage.cobertura.xml` → exit 0（CoreClient 23.52 % 原样通过）。
- `python -m pytest app/tests/test_windows_csharp_coverage.py -q` → **12 passed**。
- `python -m pytest app/tests/test_windows_csharp_coverage.py app/tests/test_windows_nuget_governance.py app/tests/test_text_hygiene.py -q` → **3433 passed in 5.26s**。
- `dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo` → 0 warnings / 0 errors；`dotnet run ... -c Release --no-build` → PASS / exit 0。
- workflow YAML `yaml.safe_load` 通过，jobs = core-coverage / windows-dotnet-coverage / windows-appcore-coverage。
