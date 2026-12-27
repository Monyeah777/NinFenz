# SUBAGENT-T01-CLOSURE-REPORT — 蓝图 T-01：每页行为断言 + feature ledger

- Timeline: `tree=tree-8e24d54d8f5d9ac3` · `task=t-01`
- 基线 HEAD: `dea57756b` · 收口日期: 2026-12-27
- 结论：**82 / 82 页 done**（0 partial）。每页都有可执行 Core 层 happy + error/boundary 断言锚点与页面接线锚点；没有只改 status。
- 未 commit；未改 `GATES.json` / `SELF_AUDIT.json` / `conftest`。

## 做了什么

1. **逐页覆盖审计 + 证据**：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/WINDOWS_IADE_FEATURE_LEDGER_EVIDENCE-2026-12-27.json`
   逐页记录：status、行为层（viewmodel-domain / service-pure / service-core）、页面接线锚点、
   happy/error 的可执行测试文件 + 源码锚点、gaps、residual。
2. **ledger 逐页改写**：仍保留原 8 列（id/title/requirement/status/owner/evidence/test/notes），
   requirement 不再是 82 行同一句通用文案；done 行的 test 指向真实行为测试文件；top-level summary 同步。
3. **一致性 gate**：`scripts/windows_feature_ledger_gate.py`
   - `--check --json`：82 个 id 与磁盘 82 个 page xaml 完全一致；8 列；requirement 页内唯一且含成功+失败；
     done 必须有 happy+error 锚点且锚点真实存在于所指测试文件、必须有页面接线锚点且存在于 Page 源码、不得带 gap；
     partial 必须有 gap；static-only 不能标 done；evidence counts/ledger summary 必须同步。
   - `--self-test --json`：8 个反例变异全部必须被拒（少 error 锚点、假锚点、通用 requirement、status 不同步、
     缺证据行、static-only done、缺接线、partial 无 gap）；当前基线也检查为一致。
   - `app/tests/test_windows_feature_ledger.py` 已改接此 gate（移除旧 `done==0` 断言）。
4. **补可执行行为测试**：`app/windows/tests/NFStudio.App.Core.Tests/BaselinePageBehaviorTests.cs`（新，Program.cs 已调用）
   本轮先补 12 页（Search/Library/ProjectDetail/Outline/Merge/Style/Share/Security/Validation/Backup/Batch/Board）；
   第二轮再补 9 页：**Ai / Blocks / Ccos / Incremental / Migration / Pack / Performance / Reader / Translate**。
   使用真实纯 C# service、临时目录、真实 `nf-app-core`（Ccos/Migration/Incremental/Pack/Batch/Board/Performance/Agent/Delivery/RoundTrip）；
   含成功、失败响应、拒绝、冲突、缺失输入等路径。
5. **发现并修了一个实际缺口**：`PerformancePage.OnMeasure` 原先没有创建 `out` 目录，真实 Export 会报
   `out_dir 不存在`；已改为先 `Directory.CreateDirectory(outDir)` 再导出，并在行为测试中断言 Import→Build→Export(md) 成功。
6. **复核既有测试**：所有 `*ViewTests` 都被 Program.cs 调用；既有 C# ViewModel/domain、真实 core 的
   ProductionService/ProductionOrder/RoundTrip 断言已接到 ledger。

## done 口径（诚实声明）

- done = 存在**可执行**的 Core 层行为断言（typed parser/ViewModel、纯 C# service 或真实 core service，含 happy + error/boundary），
  并有静态 Page 接线锚点（`app/tests/test_windows_v6_page_behaviors.py` 及 evidence 内的源码锚点）。
- **不是 WinUI 点击 E2E / UIA 实测**；未重跑 UiSmoke。ledger notes 与 evidence residual 均显式写明。
- error/boundary 类型：失败响应/拒绝/HTTP/缺输入/坏 JSON/冲突/空 Markdown 边界等；没有把纯文本匹配当行为断言。

## 覆盖结果（82 / 82 done）

| 类别 | 数量 | 页面 |
|---|---|---|
| ViewModel / typed-domain 可执行行为（既有 `*ViewTests` / domain tests） | 53 | AiActions, AiLedger, AssemblyView, Candidates, Card, ComboWorkbench, CommandPalette, Consistency, Constraint, Context, Dataset, DeliveryForm, Diff, DomainPackWizard, Environment, EvidenceGap, FormPreview, FormTemplate, HumanConfirm, Iade, Impact, Induction, InputLock, Length, LocalModel, Mapping, MyActions, Number, ObjectModeler, OfflineTaskPackage, OrderDetail, Orders, PackageSource, Point, Projection, ProjectionSpec, ProtectionLock, Provider, Qa, ReadingSet, Rebuild, Recipe, Recording, ReferenceImpact, Reflow, Regression, SlotTasks, Stale, Start, TaskCenter, Variables, Workbench, WorkspaceBundle |
| 既有 Core service 行为（真实 core / 纯 C#） | 8 | Agent（RoundTripTests）、Delivery（RoundTripTests）、Portable（Program）、Import/Editor/Export（ProductionServiceTests）、Review（ProjectReviewDocumentTests）、Settings（AppearanceSettingsTests） |
| 本轮新增的执行行为测试（BaselinePageBehaviorTests 等） | 21 | Search, Library, ProjectDetail, Outline, Merge, Style, Share, Security, Validation, Backup, Batch, Board, Ai, Blocks, Ccos, Incremental, Migration, Pack, Performance, Reader, Translate |

**剩余 partial：0。** 所有页的 happy/error 锚点、test 文件路径、页面接线锚点与 residual 可在 evidence JSON 逐页复核。

## 验证（本轮实跑）

| 命令 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_feature_ledger_gate.py --check --json` | `ok: true, issues: [], total 82, done 82, partial 0` |
| `python -X utf8 scripts/windows_feature_ledger_gate.py --self-test --json` | `selftest: true, problems: []`（8 个反例变异） |
| `python -X utf8 -m pytest app/tests/test_windows_feature_ledger.py -q` | **3 passed** |
| 聚焦集（ledger + v6 page behaviors + v6 pages + quality ratchet） | **27 passed**（首轮 15.52s）；收口后再跑 |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo` | **exit 0 PASS**（含全部新增行为断言；真实 core 路径已执行） |
| `git diff --check` | 无输出（通过）；新/改 JSON 与代码归一化为 LF、无 BOM |
| 全量 `app/tests/test_windows_*.py`（首轮 73-done 状态） | 657 passed, 1 failed（唯一是既有 GATES/SELF_AUDIT head 陈旧 G-06：7623f7d… != HEAD dea57756b…；未改 GATES/SELF_AUDIT） |
| 全量 `app/tests/test_windows_*.py`（82-done 收口后） | 655 passed, 3 failed：既有 GATES/SELF_AUDIT head 陈旧；另 2 条 `test_windows_p01_perf.py` 因并发其它 agent 正在改 `WINDOWS_IADE_PERF_BASELINE-2026-12-26.json`（baseline ops 出现 `list-orders-1000-vm-only` vs 测试期望 `list-orders-1000`）而红，非 T-01 改动文件；T-01 相关聚焦集与 C# Core 全绿 |

## 改动文件（T-01 范围）

- `results/app/WINDOWS_IADE_AUDIT-2026-12-21/WINDOWS_IADE_FEATURE_LEDGER-2026-12-24.json`（82 行 done 的逐页 requirement/status/test/notes + summary）
- `results/app/WINDOWS_IADE_AUDIT-2026-12-21/WINDOWS_IADE_FEATURE_LEDGER_EVIDENCE-2026-12-27.json`（82 行证据）
- `scripts/windows_feature_ledger_gate.py`（新）
- `app/tests/test_windows_feature_ledger.py`（改接 gate）
- `app/windows/tests/NFStudio.App.Core.Tests/BaselinePageBehaviorTests.cs`（新）
- `app/windows/tests/NFStudio.App.Core.Tests/Program.cs`（仅加 1 行调用 + 注释）
- `app/windows/src/NFStudio.App/Pages/PerformancePage.xaml.cs`（修复 OnMeasure 导出前创建 out 目录）
- 本报告 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-T01-CLOSURE-REPORT.md`

## 遗留 / 设计偏差 / 观察

- 行为证据深度为 Core 层 + 静态接线，不是 WinUI 点击/UIA 实跑；UIA 仅既有 UiSmoke 范围，本轮未重跑。
- BlocksPage 只读无可失败动作，error 锚点采用空 Markdown 边界；AiPage 成功/失败锚点为 provider 层并带 security 路径；
  TranslatePage 为 TranslationService/Batch/Memory 层；这些 residual 都写在 evidence 中。
- 观察到 `UxStatesTests` / `UxIllustrationTests` 在 App.Core.Tests 的 Program.cs 中未见 Run 调用（未改，另案）。
- 共享工作区本轮同时有其它 agent 改动（`app/core/src/ops/order.rs`、`P01PerfHarness.cs`、`app/results/GATES.json`、`SELF_AUDIT.json` 等），非本任务改动；未触碰。
- 未 commit。
