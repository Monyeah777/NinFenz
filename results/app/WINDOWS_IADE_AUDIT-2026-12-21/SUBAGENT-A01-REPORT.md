# SUBAGENT-A01-REPORT — A-01 ServiceGraph 构建拆分 + 真实并发读回归

- Timeline: `tree=tree-8e24d54d8f5d9ac3` · `task=a-01`
- 日期: 2026-12-26
- 范围: `App/windows/src/NFStudio.App/`（`AppServices.cs`、`ServiceGraph.cs`、新增 `ServiceGraphBuilder.cs`）与 `App/windows/tests/NFStudio.App.Core.Tests/`（csproj、Program.cs、新增 `ServiceGraphConcurrencyTests.cs`），以及本报报告。
- 约束遵守: 未改 baseline/threshold，未改 GATES / SELF_AUDIT / conftest / tests list，未 commit，未 git reset / stash / checkout。

## 做了什么

### 1) EnsureCore 56 → 15 行；BuildServiceCatalog 123 → 2 行

- `AppServices.EnsureCore` 现在为 15 行（`:140-154`）：只负责 token/初始错误快照/计时/路径解析/缺失分支和委派 `RunCoreLoad`；取消检查与 `FailMissing` 原样保留。
- `AppServices.BuildServiceCatalog` 改为 2 行表达式体（`:136-138`）委派 `ServiceGraphBuilder.Build()`；服务构造、`HomePaths.DataHome()`、`IadeSigningService.HardenKeyDirectory(home)` 全部移入新文件。
- 新 `ServiceGraphBuilder.cs`（internal sealed）按职责拆分小型 helper：`AddCoreServices` 8 行、`AddWorkspaceServices` 10、`AddOrderServices` 13、`AddObjectServices` 12、`AddFormServices` 12、`AddAiServices` 12、`AddEvidenceServices` 13、`AddMeasurementServices` 6；`Build` 15 行。所有方法体同级缩进统一 4 空格，服务构造与赋值各占一行（未压单行拼接）。
- 61 个服务属性逐一核对：`ServiceCatalog` 的 61 个服务属性在 builder 中各赋值恰好一次，无遗漏/无重复/无额外。构造顺序与原实现一致：core 4 → `DataHome` + `HardenKeyDirectory` → workspace 7 → order 10 → object 9 → form 9 → AI 9 → evidence 10 → measurement 3；保留了 `DeliveryService(new ProductionService(client))`、`ComboWorkbenchService(home)`、`DomainPackWizardService(home)` 等原参数差异。
- `EnsureCore` 拆出小型 helper：`ResolveCorePath`（路径优先级与 trim 引号一致）、`RunCoreLoad`（try/catch + 失败返回 `FailException`）、`LoadCoreClient`（load stopwatch + OCR 适配器配置 + 加载 + `core_load_end`）、`ConfigureOcrAdapter`、`VerifyAbiAndPublish`（token 边界 → ABI → Build → 再查 token → 清 Error → Publish）、`FailException`（dispose + 原错误文案/stage + 发布 fail-closed 错误快照）。
- 原子语义未改：`ServiceGraph.Publish` 仍是 `Volatile.Write(ref _catalog, next)`，所有属性读仍是 `Volatile.Read(ref _catalog).X`；成功前不发布 `_next`，成功时唯一一次 `Publish(next)`；cancelled 只 `AbandonCancelled` 不发布；异常释放 client 并发布新的错误快照（不会暴露未发布图）。为保持原异常语义，`RunCoreLoad` 的 `next` 以 `ref` 传入 `VerifyAbiAndPublish`，图已构建后若发生异常，catch 仍拿到已构建的 `next` 设置 Error 后发布，与重构前一致。
- 保留静态门锚点：`AppServices.cs` 仍含 `var next = new ServiceCatalog()` 及恰好 4 处 `ServiceGraph.Publish(next)`。

### 2) ServiceGraph 测试接缝

- `ServiceGraph.cs` 新增 `internal static ServiceCatalog Snapshot() => Volatile.Read(ref _catalog);`（一次性原子捕获整张图）；不在生产页面路径强制使用，不改变 `Current` 单例/页面注入语义。

### 3) 真实多线程并发读测试（A-01）

- `NFStudio.App.Core.Tests.csproj` 把 App 组合根中不依赖 WinUI 的发布源码原样 Link 进测试程序集：`AppServices.cs`、`ServiceCatalog.cs`、`ServiceGraph.cs`、`ServiceGraphBuilder.cs`；测试直接跑生产 `ServiceGraph.Current/Publish`，不是静态文本断言。
- `ServiceGraphConcurrencyTests.cs` 用生产 `ServiceGraphBuilder(null!).Build()`（临时 `NFSTUDIO_HOME`）组出两代完整 catalog（61 服务全非空、两代实例互不相同），分别打上 `Error/ErrorStage` 代际标记 `generation-A/stage-A`、`generation-B/stage-B`。
- 4 个独立 `Thread` 读者 + 1 个独立 `Thread` 发布者在 `ManualResetEventSlim` 同一起跑；发布者等所有读者就绪后交替 `Publish(A/B)`，直到累计至少 20,000 次快照读。每个读者循环：`ServiceGraph.Current` 后逐个读取 61 个服务属性（各为独立 `Volatile.Read`），断言值非空且是指定两代之一；再用 `ServiceGraph.Snapshot()` 一次捕获，断言 61 个服务全部来自同一代且 `Error/ErrorStage` 也匹配同一代。任何半套/撕裂、null、跨代混读都会入队报错。
- 断言发布者确实运行（publishes ≥ 100）、全部 4 个读者确实运行、快照读 ≥ 20,000、Current 属性读 ≥ 20,000×61。另验证失败快照整体 fail-closed（61 属性全 null + Error/ErrorStage 同快照）、再次 Publish 可整体恢复。`finally` 恢复初始 catalog、`NFSTUDIO_HOME` 并清理临时 home。
- 说明：`ServiceGraph.Current` 是单例，连续调用两个属性之间允许穿插一次 Publish（每个属性各自看到完整的一代）；跨 61 服务同代一致性由原子 `Snapshot()` 断言，单次 `Current.X` 读由非空 + 合法代际断言。

## 验证（本机实跑，2026-12-26）

```
dotnet run --project App/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo
# exit 0
# A-01 ServiceGraph race: readers=4 snapshots=20004 currentPropertyReads=1220244 publishes=282881
# PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 同一并发回归重复运行均 exit 0（每次 readers=4, snapshots=20004, currentPropertyReads=1220244）：
# publishes = 297679 / 266573 / 288968 / 282881（最后一次为最终收口源码）

& 'C:/Program Files/Microsoft Visual Studio/2022/Community/MSBuild/Current/Bin/MSBuild.exe' App/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal -restore
# exit 0；CoreClient / App.Core / App 三层生成；日志 7 行无 error/warning（.nf-logs/a01-msbuild-app-release-final.log）

python scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
python scripts/windows_internal_quality_ratchet.py --self-test
# WINDOWS QUALITY RATCHET: self-test ok (3 regressions detected, decrease allowed)

python -m pytest app/tests/test_windows_quality_ratchet.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_a05_cancellation.py -q
# 33 passed

git --no-pager diff --check -- app/windows/src/NFStudio.App/AppServices.cs app/windows/src/NFStudio.App/ServiceGraph.cs app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj app/windows/tests/NFStudio.App.Core.Tests/Program.cs
# exit 0
```

- 当前棘轮读数（脚本 `collect`）：`members.max_lines=89`（原 baseline 仍记 123；当前最大块在 `WorkbenchPage.Assemble.cs`）、`ge_100=0`、`ge_60=13`、`cancellation_token=26`（未变）、`null_forgiving=0`。`test_windows_quality_ratchet.py::test_servicegraph_atomic_catalog_publish` 仍过（`AppServices.cs` 中 `var next = new ServiceCatalog()` 与 4 处 `Publish(next)` 锚点保留）。

## 遗留 / 偏差

- **未改 baseline**：按要求未 `--write` / 未改 `WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json`；其 `metrics.members.max_lines` 仍是 123，棘轮 `--check` 只降不升所以通过。若 lead 验收后要收紧基线，可再跑 `--write`（非本次权限）。
- **未跑范围**：未跑整仓全量 Windows Python 静态套件、e2e、真实 UI/原生 core 集成；已覆盖本任务要求的 Core tests、MSBuild App Release x64、ratchet --check、相关 v6/A05/A-01 静态门与重复并发回归。
- **设计偏差**：无（原子发布、失败 fail-closed、取消不发布、异常 dispose + 错误快照语义保留；新增 `Snapshot()` 仅为 internal 测试/一致性读接缝）。
- **工作区既有状态**：`app/results/GATES.json`、`app/results/SELF_AUDIT.json` 等既有修改/未跟踪文件未由本任务触碰。未 commit。
