# G-04 补测报告：ProductionOrderService / RecipeCardService 分支与行覆盖

- tree: tree-8e24d54d8f5d9ac3; task: g-04
- 测量时间: 2026-12-26（Asia/Shanghai）
- 测量时 Head: 951006af55ca55845cb33e7383e6a9bc63687cfd（工作树含并行会话未提交改动）
- 模块: NFStudio.App.Core.dll（分母仍为 25,360 行 / 13,572 分支，未剔文件）

## 做了什么

在现有 NFStudio.App.Core.Tests 控制台 runner 里新增真实行为测试（不改产品逻辑、不 mock 核心、不新建测试框架）：

| 文件 | 内容 |
|---|---|
| app/windows/tests/NFStudio.App.Core.Tests/CoreTestSupport.cs（新增，78 行） | 装载真实 app/core/target/release/nf_app_core.dll（NF_CORE_DLL → 从 AppContext.BaseDirectory / CWD 逐级向上找），临时 home 工厂（AppContext.BaseDirectory/g04-<tag>-<guid>，finally 清理）+ canonical digest 辅助 |
| app/windows/tests/NFStudio.App.Core.Tests/ProductionOrderServiceTests.cs（新增，683 行，190 个 Check 点） | CreateDraft/CreateOrderDraft 真实 order-new+canonical+原子写；List/ListOrders/Read/ReadOrderDetail 的有效/损坏/不合法文件；DryRun/CanBuild 真实 assemble-dry-run / order-can-build；Explain provenance/run/plan/artifact 组合；GoalProposal→GoalProposalEdit→GoalProposalCreate 真实建 draft；AddressResolve 真实 store + revisions/runs/address-store/aliases 坏数据 → load_errors；ParamsView/SetParams 真实 param-validate/param-table/order-edit；repro 校验/导出/重建；run-lock 解析（run lock / head.json / 损坏 fail-closed）+ 真实 run-lock-upgrades/verify/apply-upgrades 调用 |
| app/windows/tests/NFStudio.App.Core.Tests/RecipeCardServiceTests.cs（新增，309 行，46 个 Check 点） | CardForRecipe 真实 recipe-card：无 recipe / 坏文件跳过 / 缺 refs / 有 spec+graph 的 blocked→(verified example) ready→坏证据 blocked / 不可解析 refs；StartDraft 真实 order-new+canonical：表单映射、缺省 form→longform、title 回退、slot kind 映射(file/text/dataset/url/unknown→text)、跳过非对象与空 id slot、无 slots / 空 slots、未注册 form 被核心拒绝 |
| app/windows/tests/NFStudio.App.Core.Tests/Program.cs | 仅追加 2 个 Run(Check) 注册（同一文件里并行会话 g04-branch-ordersvm 也追加了他们的 2 个 VM 测试注册；未触碰他们内容） |

测试断言不只是“返回非空”：校验真实 JSON 字段（schema/state/title/recipe digest/targets/inputs/parameters/load_errors/错误码/exit code）、落盘文件存在、临时文件清理、fail-closed 错误码等。

## 覆盖数字（真实 Cobertura 计数器）

测量文件：.nf-logs/g04-order-branch-coverage-2.xml（专属路径，未覆盖既有 final evidence；raw，6.5 MB）
sha256: 95c936b66978fb29f39447b51cd60ffe082febb7cbb9ec36b8401a196995ca51

| 范围 | 指标 | 补测前（AppCore 报告） | 本次实测 | 变化 |
|---|---|---:|---:|---:|
| 整个 App.Core | line | 19,448 / 25,360 = 76.69 % | **20,494 / 25,360 = 80.81 %** | +1,046 行 / +4.12 pp |
| 整个 App.Core | branch | 8,102 / 13,572 = 59.70 % | **8,922 / 13,572 = 65.74 %** | **+820 条 / +6.04 pp** |
| ProductionOrderService.cs | line | 0 / 580 | **542 / 580 = 93.45 %** | +542 |
| ProductionOrderService.cs | branch | 0 / 514 | **389 / 514 = 75.68 %** | **+389** |
| RecipeCardService.cs | line | 0 / 103 | **99 / 103 = 96.12 %** | +99 |
| RecipeCardService.cs | branch | 0 / 108 | **90 / 108 = 83.33 %** | **+90** |

说明：本次覆盖率测量由同一个 runner 一次性产出，里面**同时包含并行会话 g04-branch-ordersvm 新增的 OrdersGoalPanelsTests / OrderDetailPanelsTests**（他们负责 OrdersGoalViewModel / OrderDetailPanelsViewModel）。整库 +820 条分支中，本次两个服务文件贡献 **+479 条**（389+90，两个文件合计 479/622 = 77.01 %），其余增量来自并行 VM 测试；对两个目标文件的归因来自 Cobertura 逐文件计数，不受并行测试影响。与 70 % branch 验收目标相比整库仍差约 **579 条**（当前 65.74 %，70 % 需要 9,501 / 13,572），未达标；80 % 目标仍远。未改阈值/baseline/GATES/SELF_AUDIT/conftest/tests list。

逐文件汇总 JSON（本次测量，.nf-logs 专属）：.nf-logs/g04-order-branch-summary.json；ratchet 检查输出：.nf-logs/g04-order-branch-ratchet-summary.json。

## 复现命令（本次实际执行）

    dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo
    # → 0 个警告 / 0 个错误（exit 0）

    $env:TEMP = "$PWD\.nf-logs\g04-order-cov-tmp"; $env:TMP = $env:TEMP
    dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build
    # → PASS: ... ；exit 0

    $dll = (Resolve-Path app/windows/tests/NFStudio.App.Core.Tests/bin/Release/net8.0/NFStudio.App.Core.dll).Path
    ./.nf-cache/dotnet-tools/dotnet-coverage.exe collect "dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build" -f cobertura -o .nf-logs/g04-order-branch-coverage-2.xml -if $dll --nologo
    # → 代码覆盖率结果 .nf-logs/g04-order-branch-coverage-2.xml（exit 0）

    python scripts/windows_csharp_coverage.py --check --scope appcore --cobertura .nf-logs/g04-order-branch-coverage-2.xml --summary-json .nf-logs/g04-order-branch-ratchet-summary.json
    # → CSHARP COVERAGE: ok (scope appcore; line 80.81% >= 76.69%; branch 65.74% >= 59.70%)，exit 0

## 验证记录

- dotnet build ...App.Core.Tests.csproj -c Release --nologo → **0 warnings / 0 errors**，exit 0（在并行同事加入 VM 测试后再次构建亦为 0 warn / 0 error）。
- dotnet run ... -c Release --no-build → **PASS**（stdout 打印既有 PASS 行）、exit 0。
- dotnet-coverage 18.12.0 collect → 真实计数器：line 20,494 / 25,360 = 80.81 %；branch 8,922 / 13,572 = 65.74 %。
- scripts/windows_csharp_coverage.py --check --scope appcore → **ok: true**，issues []，exit 0（棘轮 min line 76.69 / min branch 59.7 均通过；基线/阈值文件未改）。
- 新增测试被并行会话的编译/运行验证所包含（其 probe3 测得同一组整库计数器）。

## 遗留 / 设计偏差（如实）

- 整库 branch 仍未过 70 % 验收线：需再 +579 条分支；本次任务只补两个最大缺口，不等同于整库达标。
- 两个服务仍有未覆盖的少量分支（ProductionOrderService 125 条 / RecipeCardService 18 条 valid 未命中）：主要是需要核心返回异常才能进入的路径（canonical 失败、重复 id 碰撞、创建目录后写入失败、AtomicFile 并发冲突、成功 run-lock apply-upgrade/change 的完整闭包、OrderParser 对通过 order-check 的订单仍抛错等）。这些不影响本次真实行为覆盖，后续可再补。
- 原生依赖：测试调用真实 nf-app-core，需要 app/core/target/release/nf_app_core.dll（本机已存在；app-native CI 会 cargo build core 后运行 App.Core tests，因此全量执行）。未找到 DLL 时：记录 LoadError（若装载失败会 fail），但原生核心用例会跳过，仅执行不依赖核心的输入边界用例——因为 coverage.yml 的 windows-appcore-coverage job 目前不 build Rust core。本次本地测量 DLL 存在，全部用例执行。若要 CI coverage 也计入新增分支，需让该 job 先 build core（本次未改 workflow，避免越权）。
- 第一次 collect（.nf-logs/g04-order-branch-coverage.xml）与并行会话的 dotnet-coverage 同时运行时出现 “探查器未初始化”，产出全 0 的无效 XML，已弃用并删除；第二次在专属 .nf-logs/g04-order-cov-tmp 重跑得到上述有效结果（sha256 见上）。
- 未修改任何产品逻辑（app/windows/src/** 0 改动）；未改 baseline / 阈值 / GATES / SELF_AUDIT / conftest / tests list；未 commit / 未 reset。工作树里的 app/results/GATES.json、app/results/SELF_AUDIT.json 改动来自并行会话，非本会话所为。
