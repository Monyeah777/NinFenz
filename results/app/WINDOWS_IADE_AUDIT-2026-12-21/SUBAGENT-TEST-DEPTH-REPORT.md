# SUBAGENT-TEST-DEPTH-REPORT — 测试厚度与稳定契约加固（test-depth）

- Timeline: `tree=tree-1f64f5597aee964a` · `task=test-depth`
- 基线 HEAD: `52382eb2f`（工作树含其它并行代理的 i18n/perf/并发/事务改动）
- 日期: 2026-12-27
- 结论：六项最高红利 0% 服务补了真实 Core 行为断言（成功+失败+边界，246 个 check 断言点）；
  display-copy 断言收敛到一个共享资源键 helper + 可执行 gate；T-01 ledger 明确声明证据强度并由 gate 强制。
- 未 commit；未改 `GATES.json` / `SELF_AUDIT.json` / `conftest`；未改本任务范围之外的产品逻辑。

## 1. 新增真实行为测试（6 个 0% 服务）

新文件（`app/windows/tests/NFStudio.App.Core.Tests/`，由 `Program.cs` 末尾在 `if (failures.Count > 0)` 前注册）：

| 新测试文件 | check 断言点 | 覆盖对象（旧 line） | 行为范围（成功 / 失败 / 边界） |
|---|---:|---|---|
| `RecordingServiceTests.cs` | 53 | RecordingService（0/92） | 真核心：Start→Active→4 步(带/不带 label)→Stop→Decide(edit label/value/format、remove、restore)→Recompile→Check→Replay(未确认 exit 3 NF-E-003、确认后写回 replay_ok)→Save(confirm=false、错 expect_digest、成功、幂等)；Cancel→rejected 不可 replay；缺 order/recipe、坏 recipe、schema 不全 order/recipe、重复 Start、Stop 后 Step、保存后 Decide 全拒 |
| `DatasetServiceTests.cs` | 54 | DatasetService（0/85） | 真核心：ContractValidate(有效/重复列)、Register(confirm 门/幂等)、ValidateData(有效/坏数据/默认参数/空白格式)、Import(未确认/确认/坏数据/空槽位 NF-DS-004)、Show/List/Verify(pass/stale)、SlotShow/SlotSave、BindingValidate/BindingSave(门/坏绑定)、BindingList/Show、SwapPreview/SwapApply(门/未知)、Reassemble(无绑定 NF-DS-018)、OutputSave/Show、Manifest、OrderView |
| `HumanConfirmationServiceTests.cs` | 42 | HumanConfirmationService（0/74） | 真核心：Gate 未确认 blocked；Confirm 机器身份 NF-HC-002 / 空 reason / 未 confirm NF-HC-003 / 缺 digest；合法单条、幂等、同 subject 另一人；Show/Verify/List 过滤；Batch 逐项 digest（乱序）成功、缺项 NF-HC-020、空 reason/未确认、null 数组；Gate allow；GateApply 未确认 NF-HC-030 零写、allow 写回执、幂等、by 默认 studio；篡改已落盘记录 → Verify ok=false / Show NF-HC-040 / List invalid / Gate blocked / GateApply NF-HC-030，恢复字节后 allow |
| `ConstraintServiceTests.cs` | 27 | ConstraintService（0/70） | 真核心：用真实 `app/fixtures/constraint-packs/pack_v1.json` 经 `constraint-pack-save` 装配夹具；List/Show(version/最新/缺失)/Validate(inline ok、坏 JSON 丢 pack→NF-CPT-001、带 pack_id 回退、坏包报告)/Eval(text、disabled_rules CSV trim/split、缺包)/EvalOutput(JSON 对象、非 JSON 字符串回退)/Attach 拒绝矩阵(无 confirm NF-CPT-032、空 reason NF-CPT-033、非法 task_id NF-CPT-020、不存在任务 NF-CPT-020) |
| `NumberServiceTests.cs` | 37 | NumberService（0/66） | 真核心：Validate(formula 有效/空白可选、完整 node 分支 NF-E-003、非法 op invalid 报告)、Eval(缺数据集 NF-CALC-009)、Show/Trace 缺失 NF-CALC-012、List 空、Save/Render 门(NF-CALC-011、无占位符 NF-CALC-014)、QuantityValidate(de-DE 显示/量化、默认 half_up/decimal、decimals=0、未知单位 NF-QTY-005、未知 locale、null 输入)、QuantityParse(往返、默认参数、非 canonical NF-QTY-010)、QuantityLocales、QuantityUnits(全量/mass 过滤/空白) |
| `FindReplaceServiceTests.cs` | 33 | FindReplaceService（0/59） | 纯 C#：空/null pattern 走 `CoreUxText` 资源键错误、坏 regex、超时 regex、CRLF/CR/LF 混排、无命中/空文本/末尾换行、ReplaceAt 指定行/越界、正则捕获组、Preview/Matches/Edit.ToString、ParseQuery h1/h2/h7(clamp 6)/h10/regex 前缀、h6 只匹配 6 个 # 的边界 |

合计 **246** 个 `check(...)` 断言点；5 个服务通过 `CoreTestSupport.TryLoad()` 用真实 `nf_app_core.dll`（非 mock）与 `CoreTestSupport.NewHome(...)` 临时目录隔离，finally 清理。
`RecordingService`/`NumberService` 还覆盖了 `NFSTUDIO_HOME` 默认 home 与 `Root` 暴露。

### 1.1 实测覆盖（Cobertura 真实计数器，Round74）

| 指标 | Round73（旧） | Round74（新） | 验收 |
|---|---:|---:|---|
| line | 21,133 / 25,360 = 83.33% | **23,279 / 26,525 = 87.76%** | ≥60 达标，≥80 目标达标 |
| branch | 9,528 / 13,572 = 70.20% | **11,018 / 14,628 = 75.32%** | ≥70 达标；80 目标未达（差 685 条 = 11,703−11,018） |

按文件（Round73 → Round74，来自新旧 Cobertura XML）：

| 文件 | line 前 → 后 | line% | branch 前 → 后 | branch% |
|---|---:|---:|---:|---:|
| RecordingService.cs | 0/92 → 89/92 | 96.74 | 0/66 → 54/66 | 81.82 |
| DatasetService.cs | 0/85 → 85/85 | 100.00 | 0/70 → 49/70 | 70.00 |
| HumanConfirmationService.cs | 0/74 → 74/74 | 100.00 | 0/44 → 30/44 | 68.18 |
| ConstraintService.cs | 0/70 → 70/70 | 100.00 | 0/68 → 58/68 | 85.29 |
| NumberService.cs | 0/66 → 66/66 | 100.00 | 0/46 → 39/46 | 84.78 |
| FindReplaceService.cs | 0/59 → 47/47 | 100.00 | 0/52 → 57/58 | 98.28 |

六个文件合计贡献 **+431 covered lines / +287 covered branches**（从之前的 0）。
**归因说明（不虚报）**：Round74 分母从 25,360/13,572 变成 26,525/14,628（415 文件/1,333 类 → 434 文件/1,396 类），
因为同一工作树同时含其它并行代理的 i18n/perf/并发/事务改动与新测试。总体 +4.43pp line / +5.12pp branch 不能全部归给本任务；
若把这六个文件按旧 0 覆盖回退，当前工作树约为 86.14% line / 73.36% branch，与 Round74 的差才是这六个文件测试的贡献。
FindReplaceService 的 valid 行数 59→47 是 Round74 Cobertura 在首次命中后把嵌套 record 类型（FindOptions/Edit/PreviewPlan）单独计入，不是删代码。

证据目录 `results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/`：`coverage.cobertura.xml`（6.9MB 原始采集，sha256 `567389e93827c246653855f2ea534d1bc5e3c09e7155b6ef247105c01c91af11`）、`summary.json`、`README.md`。

基线 `results/app/WINDOWS_IADE_APPCORE_COVERAGE_BASELINE-2026-12-26.json` 已安全更新：`measured` 六计数器、证据路径、sha256、`largest_branch_gaps`、`per_file_summary`、`round74_tests` 明细、`threshold_basis`、`head=52382eb2f`、`measured_worktree` 归因。
`min_line_rate_percent` 仍 60、`min_branch_rate_percent` 仍 70.0（没有调松）；实测值棘轮由 83.33/70.20 自动抬高到 **87.76/75.32**，无目标被改成达标。

### 1.2 测量运行的真实状态（重要）

采集时完整 Core runner **exit 1**，不是本任务断言失败：仅有 3 条并行代理 `TransactionBoundaryTests` 的失败标签
（`txn: old reader is stale after another writer's save`、`txn: conflict keeps the committed session`、`txn: busy guard wrote nothing`）。
六套新测试全部通过（runner 输出/FAIL 行无任何 `depth.*` 标签）。采集后对方修复了事务测试并再次修改 `WorkbenchSessionStore.cs`；
随后我重建（0 warnings/0 errors）并跑了最终全量 Core runner：**exit 0，PASS，无失败标签**（run3，16:06）。
覆盖数字的 XML 是 16:00 左右稍早的工作树快照（不含对方最后对 `WorkbenchSessionStore.cs` 的修改），六个服务源码未变、其分文件数字不受影响；
整体合成数与最终树的微小差异请以 lead 合并后的全量复测为准。

复现命令（Windows；dotnet-coverage 18.12.0 在 gitignored `.nf-cache/dotnet-tools`）：

```powershell
dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo
$tmp = "$PWD/.nf-logs/appcore-cov-tmp"; $env:TEMP = $tmp; $env:TMP = $tmp
$dll = (Resolve-Path app/windows/tests/NFStudio.App.Core.Tests/bin/Release/net8.0/NFStudio.App.Core.dll).Path
dotnet-coverage collect "dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build" -f cobertura -o .nf-logs/appcore-coverage.xml -if $dll --nologo
python -X utf8 scripts/windows_csharp_coverage.py --check --scope appcore --cobertura results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/coverage.cobertura.xml --summary-json results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/summary.json
```

实际输出：`CSHARP COVERAGE: ok (scope appcore; line 87.76% >= 87.76%; branch 75.32% >= 75.32%)`，exit 0。
`python -X utf8 scripts/windows_csharp_coverage.py --self-test` → self-test ok。

## 2. 稳定 UX copy 契约（helper + gate）

- 新 helper `app/tests/windows_ux_contract.py`：统一解析 zh-CN/en-US `Resources.resw`；`UX_REF` 只认 `UxText|CoreUxText.Get/Format("Key")`；`ux_keys/ux_copy/copy_value/placeholders/key_problems/referenced_key_problems/inline_resw_parse_problems`；记录 15 个 G-01 anchor 文件（其中 12 个曾 inline 解析 resw）。
- 12 个 anchor 测试文件改成 `copy = ux_copy(cs[, domain_text])`，删掉重复的 `ET.parse(...Resources.resw...)` + 正则 + 拼接（`test_v6_17/18/19/21/23/41/42/44/45/48/60/61`）；不再各自复制 resw 解析逻辑。
- 其中 3 个纯显示文案断言改为**只锁资源键存在且页面仍引用该 key**（copy 可改，key 不能断）：`UxCode_ObjectModeler_ExportIsCompleteSchema`（v6_21）、`UxCode_SlotTasks_TaskCardNotGenerated` / `SubmissionAcceptedTag` / `SubmissionRejectedTag`（v6_45）、`UxCode_Context_ShowOkFormat`（v6_48）。
- 新 gate `scripts/windows_ux_contract_gate.py`：`--check` 校验 zh/en key 集合一致、Windows App/Core 全部 C# 字面 `UxText/CoreUxText` key 在两个 locale 都存在非空且 `{n}` 占位符一致、15 个 anchor 文件存在、12 个 helper 文件不再 inline parse 且必须用 `ux_copy(`。`--self-test` 注入 6 类契约破坏（缺 key/空值/占位符不一致/缺失引用/inline parse/假阳性）。
- 新 pytest `app/tests/test_windows_ux_contract.py`：6 passed。

gate 实测：`{"ok": true, "issues": [], "catalogs": {"zh-CN": 5268, "en-US": 5268}, "referenced_keys": 3055, "anchor_files": 15, "helper_anchor_files": 12, ...}`；`--self-test` → `selftest: true, problems: []`。

18 个原 G-01 失败 target 中，我修改的 12 个 resw anchor node id 定向复跑：**10 passed, 2 failed**；
2 个失败（`test_v6_60_e2e.py::test_01_schema_fixtures_registry_docs_errors_and_studio_static`、`test_v6_61_e2e.py` 同名）都只在最后的生成器校验失败：
`scripts/nf_surface_matrix.py --check` 报 `digest 与生成器重算不一致：disk=2b1bc9d002b64b6f fresh=f0d726e08e4a24b9; op 行与真实面清单不一致：pack-verify`。
**外部 blocker**：另一个代理改了 op 产物（pack-verify）导致 surface matrix 过期，不是本任务的 helper/断言导致；lead 已确认合并时 `--write`。
未改动的 3 个仅计数文件（v6_57/58/59）不在本次复跑范围；需要 lead 合并 matrix 后统一复跑。

## 3. T-01 ledger 证据强度（选做项 A，未声称 UIA）

- `WINDOWS_IADE_FEATURE_LEDGER-2026-12-24.json` 顶层新增 `evidence_strength` 对象，`summary.evidence_strength` 一行摘要；`WINDOWS_IADE_FEATURE_LEDGER_EVIDENCE-2026-12-27.json` 顶层同步同一对象。
- 明确字段：`uia=false`、`winui_click_e2e=false`、`real_window_smoke=false`、`page_wiring="static-only"`、`behavior_levels=[viewmodel-domain, service-pure, service-core]`、`counts_by_layer={viewmodel-domain:53, service-pure:17, service-core:12}`、`summary` 写明 `NOT WinUI click/E2E, NOT UIA, NOT screen-reader or real-window smoke`；`residual` 同义。
- `scripts/windows_feature_ledger_gate.py` 强制：缺 `evidence_strength`、`uia/winui_click_e2e/real_window_smoke` 非 false、ledger/evidence 不同步 → gate 红；self-test 加 2 个反例（缺字段、uia=true）。
- `app/tests/test_windows_feature_ledger.py` 新增断言（字段一致、三项 false、层计数与 evidence 一致、82 条 notes 都含“非 WinUI 点击/UIA”）。
- 实测：`scripts/windows_feature_ledger_gate.py --check --json` → `ok: true, issues: [], 82/82`；`--self-test --json` → `selftest: true`；`pytest app/tests/test_windows_feature_ledger.py -q` → **4 passed**。
- 仍无真实 WinUI UIA/真实窗口冒烟证据（本任务没有添加）；ledger now 只是把这件事写清并锁住。

## 4. 验证记录（本次实跑）

| 命令 | 结果 |
|---|---|
| `dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo`（多次，最终含并行方修复后） | 0 warnings / 0 errors |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build` | run1（我的测试首版）有 8 个失败标签（我的 5 个期望/复用问题 + 3 个 txn）；run2 六套 depth 全绿，仅剩 3 个 txn external；**run3（对方修复 txn 后重建）exit 0 PASS，无 FAIL 标签** |
| 同上 + dotnet-coverage collect（Round74 采集） | 六套 `depth.*` 全绿；exit 1 仅由 3 条 txn 失败导致；输出新 Cobertura |
| `python -X utf8 scripts/windows_csharp_coverage.py --check --scope appcore --cobertura ...2026-12-27/coverage.cobertura.xml --summary-json .../summary.json` | exit 0；line 87.76 / branch 75.32；effective floors = 87.76 / 75.32 |
| `python -X utf8 scripts/windows_csharp_coverage.py --self-test` | ok |
| `python -X utf8 -m pytest app/tests/test_windows_csharp_coverage.py app/tests/test_windows_ux_contract.py app/tests/test_windows_feature_ledger.py -q` | **22 passed** |
| `python -X utf8 scripts/windows_ux_contract_gate.py --check --json` / `--self-test --json` | ok / selftest true |
| `python -X utf8 scripts/windows_feature_ledger_gate.py --check --json` / `--self-test --json` | ok 82/82 / selftest true |
| 12 个迁移 anchor node id 定向 pytest | 10 passed, 2 failed（仅外部 surface-matrix 过期，见 §2） |
| `python -X utf8 scripts/windows_docs_stats.py --check` | ok（README numbers == code；advisory 列出未列入 README 静态测试门的新/旧文件，非阻断） |
| `git diff --check` | 无输出（通过） |

## 5. 改动文件

新增：
- `app/windows/tests/NFStudio.App.Core.Tests/{RecordingServiceTests,DatasetServiceTests,HumanConfirmationServiceTests,ConstraintServiceTests,NumberServiceTests,FindReplaceServiceTests}.cs`
- `app/tests/windows_ux_contract.py`、`app/tests/test_windows_ux_contract.py`、`scripts/windows_ux_contract_gate.py`
- `results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/{coverage.cobertura.xml,summary.json,README.md}`
- 本报告

修改：
- `app/windows/tests/NFStudio.App.Core.Tests/Program.cs`（仅加我的 6 行 Run 注册；并行方 `TransactionBoundaryTests` 行保留）
- 12 个 anchor 测试（`test_v6_17/18/19/21/23/41/42/44/45/48/60/61`）：import helper、改 `ux_copy(...)`、3 处 key-based 断言
- `results/app/WINDOWS_IADE_AUDIT-2026-12-21/WINDOWS_IADE_FEATURE_LEDGER-2026-12-24.json`、`WINDOWS_IADE_FEATURE_LEDGER_EVIDENCE-2026-12-27.json`、`scripts/windows_feature_ledger_gate.py`、`app/tests/test_windows_feature_ledger.py`（证据强度）
- `results/app/WINDOWS_IADE_APPCORE_COVERAGE_BASELINE-2026-12-26.json`、`app/tests/test_windows_csharp_coverage.py`（证据路径常量改指新目录）、`app/tests/windows_csharp_coverage/README.md`（Round74 数字）

## 6. 遗留 / 残余（如实）

- **外部 blocker（非本任务）**：surface matrix 因并行代理的 `pack-verify` 改动过期，v6_60/v6_61 anchor 的生成器校验红；lead 合并时 `--write`。
- **已消解（非本任务）**：`TransactionBoundaryTests` 的 3 条 txn 失败由并行方在 16:02 后修复；我重建后的最终全量 run3 exit 0 PASS（16:06）。覆盖 XML 采集早于该修复，见 §1.2。
- branch 80% 目标未达：还差 685 条分支。下一批 0-低覆盖大缺口：`ProductionOrderService`（411/554）、`StartupDiag`（16/118）、`HomePaths`（39/122）、`DatasetText`（184/256）、`AiActionsService`（1/68）、`CardService`（1/60）、`OrderDetailPanelsViewModel`（172/228）、`DomainPackWizardService`（2/56）、`CandidatesService`（1/54）、`TaskCenterService`（1/48）、`PointService`（1/48）等。
- 未覆盖到的分支（如实）：`ConstraintService.Attach` 的成功路径（需要合法 task/recipe 上下文）；`DatasetService` bindings 真正 save/swap/reassemble/output 成功路径（只测到拒绝/空绑定）；`RecordingService` 成功带合法 order/recipe 快照的路径（只测了坏/缺）；`NumberService.Eval/Save/Render` 成功路径（需完整 dataset）；`FindReplaceService` 的慢轮询分支（`ElapsedMilliseconds > 500`，用 regex timeout 覆盖了 SearchTime 错误）。
- `NFStudio.App`（WinUI exe）仍不在 Cobertura 范围，未测；无真实 UIA/窗口冒烟。
- 新测试依赖真实 `nf_app_core.dll`（`CoreTestSupport.TryLoad()` 的仓库查找 / `NF_CORE_DLL`）；无原生核心时会按既有约定跳过（不会假装通过，只有 LoadError 时记失败）。
- 测试共同树：`Program.cs`、WPF/CLI 相关并行代理改动与我的同文件改动已手工合并保留；没有覆盖别人的删除。
- 未 commit；未跑全量 pytest（只跑本任务相关 + 受影响 anchor）。