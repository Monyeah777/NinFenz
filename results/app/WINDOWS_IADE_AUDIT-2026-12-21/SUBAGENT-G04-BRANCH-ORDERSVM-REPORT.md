# G-04 分支补测报告：OrdersGoalViewModel / OrderDetailPanelsViewModel

- tree: `tree-8e24d54d8f5d9ac3`; task: `g-04`
- 测量时 Head: `951006af55ca55845cb33e7383e6a9bc63687cfd`（工作树含其它并行会话的 dirty 改动）
- 测量时间: 2026-12-26 01:36 (+08:00)
- 范围：`app/windows/src/NFStudio.App.Core/Domain/Orders/OrdersGoalViewModel.cs` 与 `OrderDetailPanelsViewModel.cs`（只补测，不改产品逻辑）

## 结果（Cobertura 真实计数器，计数同 lead 上一份报告口径：covered conditions / 2）

基线取自 `results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-26/coverage.cobertura.xml`；新测量是 `.nf-logs/g04-ordersvm-probe2.xml`。

| 文件 | 类 | 分支 before | 分支 after | 条件计数 after |
|---|---|---:|---:|---:|
| OrdersGoalViewModel.cs | OrdersGoalPanelViewModel | 0 / 144 | **119 / 144** | 238 / 288 |
| OrdersGoalViewModel.cs | OrdersAddressViewModel | 0 / 48 | **30 / 48** | 60 / 96 |
| OrdersGoalViewModel.cs | OrdersPageQueries | 0 / 14 | **12 / 14** | 24 / 28 |
| **OrdersGoalViewModel.cs 合计** | | **0 / 206 (0 %)** | **161 / 206 (78.16 %)** | 322 / 412 |
| OrderDetailPanelsViewModel.cs | OrderDetailPanelsViewModel | 3 / 40 | **30 / 40** | 60 / 80 |
| OrderDetailPanelsViewModel.cs | OrderDryRunViewModel | 1 / 26 | **19 / 26** | 38 / 52 |
| OrderDetailPanelsViewModel.cs | OrderCanBuildViewModel | 3 / 32 | **24 / 32** | 48 / 64 |
| OrderDetailPanelsViewModel.cs | OrderExplainViewModel | 1 / 34 | **25 / 34** | 50 / 68 |
| OrderDetailPanelsViewModel.cs | OrderParamPanelViewModel | 0 / 26 | **21 / 26** | 42 / 52 |
| OrderDetailPanelsViewModel.cs | OrderReproViewModel | 3 / 30 | **18 / 30** | 36 / 60 |
| OrderDetailPanelsViewModel.cs | OrderLockViewModel | 4 / 48 | **34 / 48** | 68 / 96 |
| **OrderDetailPanelsViewModel.cs 合计** | | **15 / 236 (6.36 %)** | **171 / 236 (72.46 %)** | 342 / 472 |
| **两文件合计** | | **15 / 442 (3.39 %)** | **332 / 442 (75.11 %)** | 664 / 884 |

两文件从 15 / 442 → 332 / 442，**+317 条 covered branch，+71.72 pp**；两个文件单独都已到 70 % 以上（78.16 % / 72.46 %）。

### 整个 App.Core（同一 XML 根计数器）

同项目并行任务 `g04-branch-order` 在中途把它的 `ProductionOrderServiceTests` / `RecipeCardServiceTests` 也注册进了 `Program.cs`。因此有两个都真实的 App.Core 总分：

| 测量 | line | branch |
|---|---:|---:|
| 基线 evidence（上一份报告） | 19,448 / 25,360 = 76.69 % | 8,102 / 13,572 = 59.70 % |
| 仅本任务两文件接入后（probe2，并行测试尚未注册） | 20,226 / 25,360 = 79.76 %（+778 行 / +3.07 pp） | 8,689 / 13,572 = 64.02 %（+587 条 / +4.33 pp） |
| 最终同项目合并状态（probe3，含并行任务已注册的两组测试，runner PASS） | **20,494 / 25,360 = 80.81 %** | **8,922 / 13,572 = 65.74 %** |

**整体 branch 目标 ≥70 % 仍未达**：70 % 需要 9,501 条 covered branch，最终合并态 8,922，仍差 **579 条**（基线差 1,399；本任务两文件贡献 317，其余为并行任务贡献）。最终合并态 line 80.81 % 已过 80 % 线目标（20,288 行是 80 % 门槛，实际 20,494）；仅本任务接入时是 79.76 %。没有改阈值 / baseline / GATES / SELF_AUDIT / conftest / tests list，没有覆盖最终 evidence 文件。

本次两文件自身的 per-class 计数在 probe2 / probe3 完全一致（并行测试没有改变它们的分母或计数）。

## 做了什么（仅测试）

新增 `app/windows/tests/NFStudio.App.Core.Tests/OrdersGoalPanelsTests.cs` 与 `OrderDetailPanelsTests.cs`，并在 `Program.cs` 的 `ActionUndoInputTests.Run(Check)` 后追加两行 `Run(Check)`（+4 行，无其他改动）。测试走现有 console runner 的 `Check(bool, label)`，失败仍走原 `FAIL:` + exit 1 路径。

真实行为用例（不是只调 null 分支）：

- `OrdersGoalPanelViewModel`：用真实 core `order-from-goal` 读 `app/fixtures/goal/{sample.md,spec.json,candidates.json}` → 9 条 proposed requirement、2 个 inputs_needed、2 条 candidate_paths；select requirement / accept / reject / undo / save_statement（含 null 与空串守卫）/ select_path（含 core 越界拒 NF-GOAL-006）/ confirm_all / build（未确认 NF-GOAL-005 被拒、确认后真实落盘 draft 且 selected recipe 进入 order、全 reject 时「没有 confirmed」提示、冲突时 core NF-GOAL-007 被拒）；conflict / ambiguous / malformed gap 分别用变体样张触发；无 version 候选、坏 candidates/spec JSON、缺 spec、spec-only 等边界。
- `OrdersAddressViewModel`：真实订单 `nf://order/<id>` resolved 返回物理路径；invalid / missing / pin 不符；address-store 的 module、asset resolved 走非 order 文案；address-aliases 触发 moved + successor 文案。
- `OrdersPageQueries.DeliveryFormIds`：接真实 `DeliveryFormService` 的 form-list（内置 longform/cards/qa）。
- `OrderDryRunViewModel` / `OrderCanBuildViewModel`：真实 `assemble-dry-run`（draft + `debug-session/valid/plan-debug-demo.json` → blocked；form-sample order+plan → ready）与真实 `order-can-build`（缺 recipe/targets/delivery；带真实 inventory 变体分别得到 `$.plan.slots[0]` / `$.plan.modules[0]` / `$.plan.assets[0]` / `$.order.gates[0]` / `$.order.inputs[0]` / `$.order.recipe` / `$.delivery` 的 blocker）；包含缺 orderPath / 空 plan / 缺文件 / 坏 JSON / 缺 inventory 等失败分支与 `Clear()`。
- `OrderExplainViewModel`：无 run 的 NF-EXPL-008、缺单 NF-ORD-006；按本单真实 `canonical_digest` / `frozen_digest` 构造一致的 `nf-provenance/1` + run.json + result.md（写在本会话临时 home 的 runs/ 下）→ Load 成功、ShowCard 全量（4 links）、LinkJumpTextAt、ResetJump；删除 provenance 后 ShowCard 走 TextOnly、Load 走 NF-EXPL-007 + 清空。
- `OrderParamPanelViewModel`：真实 `ParamsViewAt`（无 schema → 空表单；`recipe-change-impact` 的 po_demo-a + rcp-demo → 2 个字段 enum/text）；Save 成功（Enum + Json 数值）并重读验证写回；Boolean / 坏 JSON 文本 / 非标量 / null / 非法 id / 越界枚举均被拒。
- `OrderReproViewModel`：空参数 NF-E-003、缺单/缺 bundle 的导出 / 校验 / 重建失败分支与 `Clear()`。
- `OrderLockViewModel`：真实缺单 / 无锁 NF-LOCK-025 / 缺确认 NF-LOCK-020 / 缺原因 NF-LOCK-021；写入本会话 run 目录 lock.json + 改 order.runs 后 LockShow 成功（packages/capabilities/无 catalog 提示）；Verify 得到 fail-closed verdict + NF-LOCK-001 issues；Upgrades / ChangeLatest 因无 catalog 走 NF-LOCK-014。
- `OrderDetailPanelsViewModel.JumpToBlocker`：覆盖 `$.plan.slots[...]`（干跑列表未加载 → path 提示；加载后 SelectSlot=true + index）以及 `$.plan.modules[...]`、`$.plan.assets[...]`、`$.order.gates[...]`、`$.order.inputs[...]`、`$.order.recipe`、`$.order.targets`、`$.delivery` 的 JumpLabel 文案；`RunDryRun/RunCanBuild/LoadExplain` 的 ContentChanged true/false 与 `ShowExplainCard` 都走真实结果。

原生 core 装载：`OrderCoreSession.TryOpen` 先看 `NF_CORE_DLL`，否则从 `AppContext.BaseDirectory` / cwd 向上找仓库根的 `app/core/target/release/nf_app_core.dll`。找不到 DLL 或装载失败时这些真实 core 用例整组跳过（只跑 null-service 守卫），不会把 CI 拖红；本机测量时真实 core 已加载、真实用例全部执行并 PASS。

## 验证（本次实际跑）

```powershell
dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo
#  → 已成功生成，0 个警告 / 0 个错误
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build
#  → exit 0；最后一行 PASS: layout clamp/roundtrip + agent policy + ... + asset library
```

覆盖率采集（dotnet-coverage 18.12.0，输出只写 .nf-logs 专属路径，未覆盖 results/ evidence）：

```powershell
$env:TEMP = "$PWD\.nf-logs\g04-cov-tmp"; $env:TMP = $env:TEMP
$dll = (Resolve-Path app/windows/tests/NFStudio.App.Core.Tests/bin/Release/net8.0/NFStudio.App.Core.dll).Path
& ./.nf-cache/dotnet-tools/dotnet-coverage.exe collect `
  "dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build" `
  -f cobertura -o .nf-logs/g04-ordersvm-probe2.xml -if $dll --nologo
```

- 采集输出：
  - `.nf-logs/g04-ordersvm-probe2.xml` + `.summary.json`（仅本任务两文件注册时：line 79.76 / branch 64.02）；
  - `.nf-logs/g04-ordersvm-probe3.xml` + `.summary.json`（最终合并，含并行任务注册的测试：line 80.81 / branch 65.74）；
  - 中间探针 `.nf-logs/g04-ordersvm-probe1.xml`（只加了 goal 文件时 branch 61.38 %）。
- **ratchet ok（两次都跑）**：`python scripts/windows_csharp_coverage.py --check --scope appcore --cobertura .nf-logs/g04-ordersvm-probe2.xml --summary-json .nf-logs/g04-ordersvm-probe2.summary.json` → exit 0，`ok: true`，`issues: []`，`line 79.76% >= 76.69%; branch 64.02% >= 59.70%`；对最终合并的 probe3 同样跑 `--check --scope appcore --cobertura .nf-logs/g04-ordersvm-probe3.xml --summary-json .nf-logs/g04-ordersvm-probe3.summary.json` → exit 0，`ok: true`，`issues: []`，`line 80.81% >= 76.69%; branch 65.74% >= 59.70%`（baseline 未改动：min_line 60 / effective line floor 76.69 / effective branch floor 59.70）。
- 未 commit / reset / stash；未改 `app/windows/src/**`、baseline、GATES、SELF_AUDIT、conftest、tests list。

## 遗留 / 设计偏差（如实）

- 整体 branch 最终合并态 65.74 %（仅本任务 64.02 %）仍低于 70 % 目标：最终还差 579 条 covered branch（仅本任务时差 812 条）；本次只完成 lead 指定的两个 VM 文件补测，不能把全仓 branch 目标写成达标。
- 有原生 core 才跑真实用例：`windows-appcore-coverage` workflow 目前不构建 `nf_app_core.dll`，CI 上重跑只会得到与基线相同的 null-service 子集（不会低于 baseline 下限），要复现本次 64.02 % 的数字需要本机有 `app/core/target/release/nf_app_core.dll`（或用 `NF_CORE_DLL` 指向它）并运行完整命令。
- 有意的剩余未覆盖面（都是当前产品 API/真实 core 产不出来的分支，没有为凑数改产品逻辑）：`OrdersGoalPanelViewModel` 中 `res.Error` 为 null 时的回退文案、`_proposal`/`res.Result` 为 null、`SelectRequirement` 的 `_proposal==null`、`Text/Bool` 的 catch 与缺值回退（约 50 条 condition）；`OrdersAddressViewModel` 的 `res.Ok==false`（address-resolve 对非法地址也返回 Ok 结构）、`Text` catch；`OrdersPageQueries` 的 `form` 非对象；`OrderDetailPanelsViewModel.JumpToBlocker` 的 `$.plan.steps[...]` 前缀（can_build 不产出该 path）、`PtrIndex` 的非法 index；`OrderExplainViewModel.ShowCard` 的 `_orders==null` 守卫（FragmentIds 为空时先命中越界）及 ReadExplainList/Card 返回 null；`OrderReproViewModel` 的 Export/Verify/Rebuild 成功分支（需要 released 单 + 已完成 run + 真 repro bundle，未造）；`OrderLockViewModel` 的 LockUpgrades/ChangeLatest 成功分支（需要 catalog + 可校验 lock）与 LockShow 带 catalog 的 upgrades 分支。
- 并行会话 `g04-branch-order` 同时在同一测试项目新增了 `CoreTestSupport.cs`、`ProductionOrderServiceTests.cs`、`RecipeCardServiceTests.cs` 并注册进 `Program.cs`（此前 `CoreTestSupport.cs` 短暂导致过编译失败，已由其修复）。probe2 在它们注册前采（仅我的两行 Run 生效）；probe3 在它们注册后、build 0 warn/0 error、console runner PASS 的情况下采；两者我的两文件计数一致，整体差异来自并行任务。
- 没有产生新的 results evidence 文件；本报告是唯一新增到 results/ 的文件。