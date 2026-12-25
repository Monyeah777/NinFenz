# SUBAGENT A-04 blocks-1 报告：RunAssemble / FillAdeNodes / OnPrint 拆到 Core + 页面 helper

- Timeline: `tree=tree-8e24d54d8f5d9ac3` / `task=a-04`
- 验证时 HEAD: `c2855a147`（共享工作区，其它 agent 同时在改别的块与本单文件之外的内容）
- 本单未 commit、未 git reset；未改 baseline/threshold，未动 `GATES.json` / `SELF_AUDIT.json` / conftest / CI tests list。

## 做了什么

### 1) `WorkbenchPage.Assemble.cs::RunAssemble` 89 行 → 18 行

新增 `app/windows/src/NFStudio.App.Core/Domain/Workbench/WorkbenchAssembleFlow.cs`（纯函数，App.Core.Tests 直接覆盖）：

- `ComposeSourceText(blockTexts, fallbackText)`：空白块过滤、空行（`Environment.NewLine + Environment.NewLine`）拼接、全空时回退编辑器正文。
- `ResolveTitle(allSources, docTitle)`：全源固定 `三源合并报告`；单源的 null/空白/`未选择文档` 回退 `Workbench 报告`，其它标题原样保留。
- `DescribePlan(schema, stepCount, moduleCount, slotCount, metaDigest, validation)`：原 L0 三态文案（通过含步/模块/槽位与 12 字 md 摘要；失败含 code/message；validation 为 null 走 `未返回 spec/plan`）。
- `DescribeMissingPlan(schema)`、`DescribeAssembled(markdownLength, uncitedCount)`：原样保留状态行格式（未定位 claim 仅在 >0 时追加）。

`RunAssemble` 现在只保留编排：`Ensure` → 读 claim → 取正文 → `workbench.Title/SetText/Build` → `ShowAssemblePlan` → 状态行 → provenance。新增页内 helper：

| helper | 行数 |
|---|---:|
| `ReadAssembleClaims()` | 7 |
| `ResolveAssembleText(bool allSources)` | 20 |
| `ShowAssemblePlan(ProductionWorkbench)` | 20 |
| `PersistAssembleProvenance(ProductionWorkbench)` | 16 |

行为保持：`EvidenceToggle` 关时 claims 为空；全源逐文档 `Open` + `WorkbenchViewParser.Open`；`BlockText.Text` 回退与 `没有可装配正文`；`workbench.Title = title` 锚点；`PlanList.Items.Count` 计入步数；L0 `_svc.Production.Require().Validate(...)` 仍在页面；`ProvenanceFor` → `AttachAssetProvenance` → `AtomicFile.WriteAllText(workbench-provenance.json)` → `ProvenanceIndented` 及写盘失败文案均保留。

### 2) `WorkbenchPage.Agent.cs::FillAdeNodes` 67 行 → 12 行

新增 `app/windows/src/NFStudio.App.Core/Domain/Workbench/AdeGraphProjector.cs`：

- `AdeGraphNode`（`NodeId/Type/Label/Ref/Digest/Depth`）取代原页面私有 `AdeNode` record；`AdeGraphProjection { Nodes, Children }`。
- `AdeGraphProjector.Project(WorkbenchGraphView graph)`（38 行）搬出原 `FillAdeNodes` 的全部图算法：跳过空 id 节点/空端点边；`contains` 建 `docOf` 与去重子索引（后到的 `contains` 覆盖 root 映射，两个父都保留 child 边）；`annotates`/`derived_from` 建 `parentOf`；`RootOf`/`DepthOf` 带 visited 环保护；排序比较器逐字保持 root id → depth → type → label 的 ordinal。

`FillAdeNodes` 只清字段/列表、写 `_adeGraphDigest`、判 `HasNodesArray`、`AdeGraphProjector.Project(graph)` 后 `_adeNodes.AddRange(projection.Nodes)` / 拷贝 `Children`，最后 `ApplyAdeFilter()`。

`WorkbenchPage.xaml.cs` 仅 4 处类型引用迁移：`_adeNodes`/`_adeView` 的 `List<AdeGraphNode>`、`OnEditModule` 的 `AdeGraphNode? node`，并删除私有 `AdeNode` record（不再有同名双份）。`ApplyAdeFilter`/`AdeGraphView.ScopeClosure` 使用的 `_adeChildren` 形状不变。

### 3) `ReaderPage.xaml.cs::OnPrint` 63 行 → 23 行

`OnPrint` 保留外层 `try/catch/ReportUiException` → 内层 `try/catch/finally` 结构，拆为页内小方法：

| helper | 行数 |
|---|---:|
| `TryBeginPrint(out IntPtr hwnd)` | 7 |
| `ShowPrintNote(string text)` | 4 |
| `BuildPrintPages()` | 6 |
| `BuildPrintPage(string chunk)`（static） | 11 |
| `AttachPrintDocument()` | 20 |
| `AttachPrintTask(IntPtr hwnd)` | 9 |
| `DetachPrintTask()` | 6 |

`PrintPaginator.TaskTitle(string? docTitle)`（Core，新增 1 个静态 helper）：空白/ null 回退 `NF Studio`，否则原样返回（打印任务标题）。

行为保持：core/句柄失败文案与 `PrintNote.Visibility`；`PrintPaginator.Paginate(_fullText)` 页宽 720 / padding 24 / 12pt Segoe UI / Wrap；`PrintTrace("paginate pages=...")`、`paginate-event`、`preview page=` 证据；`SetPreviewPageCount`/`SetPreviewPage`/`AddPage`/`AddPagesComplete`；`PrintTaskRequested` 订阅与 finally 退订置空；`打印对话框已关闭` / `打印失败：` 文案；`async void OnPrint` 的 `ReportUiException` 兜底。

### 4) 测试与静态 gate（含最小必要迁移）

- 新增 `app/windows/tests/NFStudio.App.Core.Tests/A04BlockHelperTests.cs`：47 处 `check(`，覆盖 AssembleFlow（空白块过滤/空行拼接/回退/标题各分支/状态行/plan 通过·失败·缺 spec/短摘要/空摘要）、AdeGraphProjector（空投影、根/深度/排序、`annotates`/`derived_from`、contains 去重、后到 contains 改根、环保护、未知类型、type/label 次序、字段透传）、`PrintPaginator.TaskTitle` 与分页回归。`Program.cs` 已接线 `A04BlockHelperTests.Run(Check)`。
- 更新既有 `app/tests/test_windows_workbench_typed_view.py`：`DOMAIN_FILES` 加入 `WorkbenchAssembleFlow.cs` / `AdeGraphProjector.cs`（让搬进 Core 的旧文案 `三源合并报告`、`Workbench 报告`、`L0 失败`、`未返回 spec/plan` 继续被同一组合面断言，并照旧受 UI-free/禁 JSON 节点检查）；末尾新增 `A04BlockHelperTests.Run(Check)` 与覆盖 needles 断言。未删任何旧断言、未调阈值。
- 新增 `app/tests/test_windows_a04_blocks1_split.py`（4 条 pytest）：锁三块 ≤60、6 个触碰文件全部成员块 ≤60、页面→Core 实质委派与 helper 锚点/旧本地函数移除、App.Core.Tests 接线且 ≥20 条 check。**按约束未改 CI tests list / README，新增 app/tests 文件请 lead 统一列入。**
- 未改 `test_windows_a04_block_split.py`（前序 A-04 gate）、未改 baseline。

### 5) Ratchet 口径的成员块行数（`scripts/windows_internal_quality_ratchet.py::_member_blocks`）

| 块 | 改前 | 改后 |
|---|---:|---:|
| `WorkbenchPage.Assemble.cs::RunAssemble` | 89 | **18** |
| `WorkbenchPage.Agent.cs::FillAdeNodes` | 67 | **12** |
| `ReaderPage.xaml.cs::OnPrint` | 63 | **23** |
| `WorkbenchAssembleFlow.cs::ComposeSourceText` | 新增 | 7 |
| `WorkbenchAssembleFlow.cs::ResolveTitle` | 新增 | 5 |
| `WorkbenchAssembleFlow.cs::DescribePlan`（含签名折行块） | 新增 | 6 |
| `AdeGraphProjector.cs::Project` | 新增 | 38 |
| `ReadAssembleClaims` / `ResolveAssembleText` / `ShowAssemblePlan` / `PersistAssembleProvenance` | 新增 | 7 / 20 / 20 / 16 |
| `TryBeginPrint` / `BuildPrintPages` / `BuildPrintPage` / `AttachPrintDocument` / `AttachPrintTask` / `DetachPrintTask` | 新增 | 7 / 6 / 11 / 20 / 9 / 6 |

收尾时 `collect()` 实测：成员块 total 9574，**max_lines 58，ge_60 0，ge_100 0**（其它 agent 同时已收掉其余 9 个 >60 块）；baseline 文件仍保持原值 `max_lines 89`（未改，lead 集成时按需更新）。触碰的 6 个文件成员块最大 38（AdeGraphProjector.Project）；`WorkbenchPage.Agent.cs` 的既有 `OnAgentPlan` 48 行未触碰。

## 验证（本机实测，最终状态）

1. `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release` → **exit 0**；末行 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`（包含并发 blocks-2 接线与本次 A04BlockHelperTests；无 FAIL）。
2. `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo` → **exit 0，0 error**；构建 `NFStudio.CoreClient` / `NFStudio.App.Core` / `NFStudio.App` 三层（App 与 App.Core 的 `TreatWarningsAsErrors` 均开启）。
3. `python scripts/windows_internal_quality_ratchet.py --check` → `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`；`--self-test` → `self-test ok (3 regressions detected, decrease allowed)`。
4. 相关 gate 批 A：`python -m pytest app/tests/test_windows_a04_blocks1_split.py test_windows_workbench_typed_view.py test_windows_a04_block_split.py test_windows_internal_quality_ratchet.py test_windows_quality_ratchet.py test_windows_v6_pages.py test_windows_v6_page_behaviors.py -q` → **42 passed**。
5. 相关 gate 批 B（含 ux 全 glob）：a04 blocks1/split、workbench/formpreview/iade typed view、quality ratchet ×2、v6 pages/behaviors、docs_stats、xaml_wellformed、a02 app json cleanup、i18n lint/resources、`test_windows_ux_*.py`（14 个）→ **158 passed**。
6. `python -m pytest app/tests/test_v6_37_e2e.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_i18n_resources.py -q` → **25 passed**。
7. `python scripts/windows_i18n_lint.py --check` → `ok true, xaml_untagged 0, cjk_code_literals 2009 == baseline 2009`。
8. `python scripts/windows_docs_stats.py --check` → `WINDOWS DOCS STATS: ok`；advisory：新 `test_windows_a04_blocks1_split.py` 不在 README 静态门命令列表（未改 README/tests list，按约束留 lead 统一处理，advisory 不阻断）。

## 遗留 / 未做

- 新增的 `app/tests/test_windows_a04_blocks1_split.py` 与 App.Core 新测试文件按约束未加入 CI tests list / README；请 lead 一并列入。
- 未跑 WinUI 实际 UI / UiSmoke / 真实打印对话框：`OnPrint` 的控件/事件接线只由 App Release x64 编译 + 静态锚点 + `PrintPaginator` Core 单测覆盖；没有对 Windows 打印栈做人工点验。
- 未 commit（共享工作区交 lead 集成）；baseline 未下调（按任务要求不改 baseline，收尾 collect 已 max 58 / ge_60 0，lead 可在集成后按需 `--write` 收紧）。
- 共享 `Program.cs` 还含并发 blocks-2 的 `A04Blocks2HelperTests` 等接线；本次 Core 测试 exit 0 是当前共享状态的实测。

## 设计偏差（显式）

- `AdeNode` 由页面私有 record 提升为 Core `AdeGraphNode`（字段同名同序，仅 `WorkbenchPage.xaml.cs` 4 处类型引用迁移 + 删除重复 record），公开页面签名/事件未变。
- 保留 `workbench.Title = title` 字面锚点：RunAssemble 用 `var title = WorkbenchAssembleFlow.ResolveTitle(...)` 再赋值（既有 typed-view gate 断言该调用字形）。
- `PrintPaginator.TaskTitle(DocTitleLabel())` 在每次打印任务请求中只读一次标题（旧 lambda 读两次同一属性），字符串结果相同，无行为差异。
- 新 Core 文案 relocated（非删）：`三源合并报告`、`Workbench 报告`、`未选择文档`、`L0 失败`、`未返回 spec/plan` 等现位于 `WorkbenchAssembleFlow.cs`；因此把两个新 Workbench Core 文件加入既有 `DOMAIN_FILES` 清单（最小 gate 迁移），未删除任何旧断言。
- `ShowAssemblePlan` 用 `PlanList.Items.Count` 作为步数（与旧状态行同源），L0 通过/失败/缺 spec 三态改写进 `DescribePlan`/`DescribeMissingPlan`（逐字一致，含失败无 error 时旧有的空槽与尾随空格）。
