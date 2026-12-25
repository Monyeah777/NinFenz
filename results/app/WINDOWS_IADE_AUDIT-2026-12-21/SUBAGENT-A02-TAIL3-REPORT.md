# SUBAGENT-A02-TAIL3-REPORT — A-02「JsonObject 退场」：AssemblyViewPage + CommandPalettePage typed view / parser / VM

- Timeline：tree=tree-8e24d54d8f5d9ac3 · task=a-02
- 日期：2026-12-26
- 范围：修改 app/windows/src/NFStudio.App/Pages/AssemblyViewPage.xaml.cs（173→170 行）、CommandPalettePage.xaml.cs（185→179 行）；新增 app/windows/src/NFStudio.App.Core/Domain/AssemblyView/**（4 文件、414 行）、Domain/CommandPalette/**（5 文件、192 行）；新增 app/windows/tests/NFStudio.App.Core.Tests/AssemblyViewViewTests.cs（406 行）、CommandPaletteViewTests.cs（225 行）并在 Program.cs 追加 2 行接线（同文件后段的其他测试接线属于并发 agent，未触碰）；新增 app/tests/test_windows_assemblyview_typed_view.py（247 行、6 条静态门）、app/tests/test_windows_commandpalette_typed_view.py（254 行、6 条静态门）；本报告。
- 约束遵守：未改 XAML / AssemblyViewService.cs / MyActionsService.cs / AgentService.cs / CommandPlanCompiler.cs / CapabilityCatalog.cs / AppServices / MainWindow；未改 baseline/threshold、GATES / SELF_AUDIT / conftest、.github 测试列表；未 git reset / stash / checkout；未 commit。工作区中 LocalModel / EvidenceGap / HumanConfirm / ReadingSet / OfflineTaskPackage / Iade 等改动及 GATES/SELF_AUDIT 修改是并发 agent 的产物，不属于本任务。
- 结论：两页各自 JsonObject / JsonNode / JsonArray / JsonValue / GetValue< / System.Text.Json 全部为 0（见下表）。新增 Domain/<Page> 的 typed view / parser / text / view model；AssemblyView 的 show / select / actions / submit-task / execute 与 CommandPalette 的能力目录 / 我的动作 / 计划校验 / 组合计划全部改走 typed 边界；XAML 未改，旧控件名/事件/旧文案/服务调用/既有测试锚点全部保留。旧页 60 / 53 条 C# 字符串字面量在 page+Domain 全部可找到（0 缺失）。

| 页面 | JsonObject | JsonNode | JsonArray | JsonValue | GetValue< | System.Text.Json |
|---|---:|---:|---:|---:|---:|---:|
| AssemblyViewPage.xaml.cs（旧→新） | 3→0 | 4→0 | 4→0 | 0→0 | 0→0 | 1→0 |
| CommandPalettePage.xaml.cs（旧→新） | 2→0 | 1→0 | 1→0 | 0→0 | 0→0 | 4→0 |

## 做了什么

### Domain/AssemblyView（4 文件、414 行）

- AssemblyViewViews.cs（113 行）：AssemblyViewNodeView（Id/State/Title/Digest）、AssemblyViewStageView（Kind/Label/Nodes）、AssemblyViewMissingView（Stage/NodeId/Reason）、AssemblyViewView（Id/ViewDigest/SummaryText/SummaryAvailable/SummaryMissing/Stages/Missing + FirstNode）、AssemblyViewActionView（Action/Available/AvailableTruth/Why/InputTemplate）、AssemblyViewDiffLineView、AssemblyViewDiffView（Available/Kind/Digest/Summary/Reason/Lines）、AssemblyViewDetailView（Text/Actions）、AssemblyViewSelectionView（ViewDigest/NodeId/NodeDigest/DetailDigest/DiffDigest/Detail/PreviewContent/Diff）、AssemblyViewSubmitTaskView（TaskId/TaskDigest/LinkPath/Already）、AssemblyViewExecuteView（GateAction/RecordId/Already）。
- AssemblyViewText.cs（94 行）：CoreResponse → JsonElement 的唯一读边界（JsonSerializer.SerializeToElement；只用 JsonElement / JsonValueKind，不使用旧节点类型）。Text 复刻旧 PageUi.S（字符串原文；数字/布尔/对象/数组紧凑 JSON；缺键/null 空串）；Compact 复刻旧 `node?.ToJsonString() ?? ""`（保留 JSON 字符串引号）；Truth 复刻旧 PageUi.Truth（bool true 或字符串 "true" 大小写不敏感）；Object / ArrayItems / ObjectItems 复刻旧 as 对象 / is 数组 / 只收对象条目。
- AssemblyViewViewParser.cs（150 行）：Show / Select / Diff / SubmitTask / Execute 五个入口；Result 非对象/不可序列化/null → null（页面沿用旧 Err 分支）。Show 的 stages/nodes 只收对象条目、missing 跳过 JSON null；Select 的 detail 文本用 old ToJsonString 紧凑形态、preview.content 走 S、diff 非对象为 null、actions 只收对象；SubmitTask/Execute 字段走 S 文本。
- AssemblyViewPageViewModel.cs（57 行）：Order / ViewDigest / SelectedId / View / Selection / Loading；SetOrder / BeginLoading / EndLoading / AcceptView（替换 view、清 selection 与 selectedId）/ DropSelection（只清 selection，对应旧失败分支）/ IsCurrentSelection（同 id + selection 非空 + selection.view_digest == 当前 view_digest）/ AcceptSelection / Action（按 action 文本取第一条）/ ClearView。不接触 JSON / XAML、不发服务调用。
- 修改 AssemblyViewPage.xaml.cs：删除 using System.Text.Json.Nodes 与全部 JsonNode 字段；新增 using NFStudio.App.Core.Domain.AssemblyView 与 private readonly AssemblyViewPageViewModel _vm = new()；OnShow / SelectNode / OnDiff / ShowDiff / ActionNode / UpdateActionHints / OnRollbackHint / OnSubmitTask / OnExecute 全部改吃 typed view。6 个 AssemblyViewService 调用（Show / Select×2 / Actions / SubmitTask / Execute）与入参次序原样保留，OnSubmitTask 的 OnShow 回链后仍只写 task_id + link；OnExecute 成功仍 SelectNode(_selectedId)，失败仍显示「被拒（零写，尊重 V6-56 gate）：」+ Err。所有旧文案、行格式、a11y 文案、控件 Tag / 选中抑制都保留在页面。

### Domain/CommandPalette（5 文件、192 行）

- CommandPaletteViews.cs（23 行）：CommandPaletteMyActionView（Id/Name/Version/StepCount/WriteStepCount/ActionDigest）、CommandPaletteMyActionsView（Actions/Shown/Total/InvalidCount/ListDigest；默认 Total "0"、InvalidCount "0"，等价旧 res null 的 ?. 访问）。
- CommandPaletteText.cs（60 行）：CoreResponse → JsonElement 读边界；Trimmed 复刻 `(node?.ToJsonString() ?? "").Trim('"')`（缺失/JSON null 为空，紧凑 JSON 去掉首尾双引号）；RawOr 复刻 `node?.ToJsonString() ?? fallback`（缺失/JSON null 回退，其余保留引号）；ArrayItems 复刻 is 数组 后逐项遍历。
- CommandPaletteViewParser.cs（38 行）：MyActions(CoreResponse) → typed view；actions 只收对象条目；id/name/action_digest 用 Trimmed，version/step_count/write_step_count 用 RawOr（"?"/"0"/"0" 回退），list 级 total/invalid_count 用 RawOr，list_digest 用 Trimmed，Shown = 实际加入的对象条目数；根非对象/null → null（页面用 new CommandPaletteMyActionsView() 空默认值）。
- CommandPalettePayload.cs（35 行）：CommandPalettePlanDraft + CommandPalettePlanJson 是旧 JSON 节点类型唯一允许的薄请求边界。Parse 用 `JsonNode.Parse(text ?? "") is JsonObject node`，语法错误照旧抛 JsonException，根非对象返回 null；PlanObject 返回解析的 JsonObject 供 AgentService.CheckPlanObject；PlanText 供 OnCompose 调既有 CommandPlanCompiler.Compile(routes).ToJsonString()。
- CommandPalettePageViewModel.cs（36 行）：Catalog / ShownCapabilities / FillingCapabilities；AcceptCatalog / ClearCatalog（等价 catch 的 _catalog=null + _shownCapabilities 清空）/ BeginCapabilities / EndCapabilities / SearchCapabilities / CapabilityAt。不接触 JSON / XAML、不发服务调用。
- 修改 CommandPalettePage.xaml.cs：删除 _catalog / _shownCapabilities / _fillingCapabilities 三字段，新增 _vm；LoadCapabilityCatalog / ShowCapabilities / OnCapabilitySelectionChanged 改走 VM；LoadMyActions 走 CommandPaletteViewParser.MyActions；OnValidatePlan 走 CommandPalettePlanJson.Parse + PlanObject；OnCompose 走 CommandPalettePlanJson.PlanText(CommandPlanCompiler.Compile(routes))（编译调用仍在页面）。CapabilityCatalog.LoadDefault() / Describe() / RegistryDigest 三个既有静态测试锚点原样保留；_svc.Ensure() 仍为 2 处；_svc.MyActions.Require().List()、_svc.Agent.Require().CheckPlanObject(...)、_workspace.Commands / CommandHistory / CommandNl / 19 条路由表 / MyActionsPage 导航全部原样。

### 语义保持要点

- 旧 PageUi.S：字符串取原文；数字/布尔/对象/数组紧凑 JSON；缺键/JSON null/Undefined 为空串。AssemblyViewText.Text 与旧 S 逐值对照；CommandPalette 的 Trimmed/RawOr 与旧 ToJsonString/Trim 表达式逐值对照。
- 旧 PageUi.Truth：仅 JSON bool true 或字符串 "true"（OrdinalIgnoreCase）为真；数字 1、false、null/缺失为假。执行按钮 IsEnabled 与回滚资格继续用 Truth；available 的展示仍用 S 文本（execute 可能显示 "true"/"false"/字符串）。
- AssemblyView detail：DetailBox 继续显示 detail 对象的紧凑 JSON 原文（ToJsonString 等价）；preview.content 用 S；ShowDiff 的 lines 跳过 JSON null、逐行 "op text"；diff 缺失/JSON null/非对象 → ShowDiff(null) 清空 DiffBox。rollback input_template 缺失/JSON null 为空串；字符串保留 JSON 引号；对象为紧凑 JSON。
- AssemblyView selection：selection/detail_digest/diff_digest 缺失/非对象 → 空串；detail.actions 仅当 detail 是对象且 actions 是数组时逐项取对象；ActionNode 按 action 文本匹配（同旧 FirstOrDefault）；OnDiff 只替换 selection 并重画 DiffBox/SelectedNodeText，不重建动作列表（同旧控制流）。
- AssemblyView 状态：OnShow 成功才 AcceptView（失败时保留旧 view 状态如旧页）；SelectNode 失败只 DropSelection 不改 SelectedId（同旧 _selection=null 不改 _selectedId）；早退条件同旧；加载标记 Loading 抑制列表 SelectionChanged（同旧 _loadingLists）。
- AssemblyView 空/畸形容错：核心正常响应完全一致；对非对象/非数组 stages/nodes/missing/actions/diff 等，新 parser 读成空集合而不是让旧 JsonNode 下标抛异常（仅畸形响应的稳健性偏差）。FirstNode 只从对象节点中取首个（同旧页对正常响应的结果；旧页遇到首个节点为非对象标量会抛异常）。
- CommandPalette 我的动作行：id/name/action_digest 用 Trimmed（JSON 字符串去首尾引号；数字/布尔/对象紧凑文本去首尾引号）；version/step_count/write_step_count 用 RawOr 保留 JSON 字符串引号（旧页没有对这三个字段 Trim）；missing/null 回退 "?"/"0"/"0"；非对象条目跳过、shown 只计对象条目；meta 行 total/invalid_count/list_digest 的回退与 Trim 同旧页。测试用旧页同形表达式逐条对照 typed row / meta。
- CommandPalette 计划：PlanBox.Text 只接受根对象（旧 JsonNode.Parse as JsonObject）；空/空白/错误 JSON 仍抛 JsonException 并被页面既有 catch 显示「计划解析失败：」+ Message；非对象/null 根 → plan null → response null → 旧状态文本 ": "；PlanObject 传给 CheckPlanObject 前不做复制（服务内部自行 DeepClone，同旧页）。
- 文案仍全部留在页面（与 TaskCenter 同型）；Domain 只承载 typed 数据与 JSON 读取语义，不拼 UI 文案、不调用服务、不重算 schema/digest/权限/排序。

## 验证证据（本机实跑，2026-12-26，最终快照包含并发 agent 回稳后的改动）

```
# Core 单测（含新增 AssemblyViewViewTests / CommandPaletteViewTests）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成 NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误（exit 0）

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)

# 新静态门 12 条 + 相关 v6 / Windows 静态门
python -X utf8 -m pytest app/tests/test_windows_assemblyview_typed_view.py app/tests/test_windows_commandpalette_typed_view.py app/tests/test_v6_62_e2e.py app/tests/test_v6_60_e2e.py app/tests/test_capability_registry.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_states.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_ux_p2_screenshot.py -q --tb=short -p no:cacheprovider
# 114 passed in 41.51s（exit 0；含新静态门 12 条）

git diff --check -- app/windows/src/NFStudio.App/Pages/AssemblyViewPage.xaml.cs app/windows/src/NFStudio.App/Pages/CommandPalettePage.xaml.cs app/windows/tests/NFStudio.App.Core.Tests/Program.cs app/windows/tests/NFStudio.App.Core.Tests/AssemblyViewViewTests.cs app/windows/tests/NFStudio.App.Core.Tests/CommandPaletteViewTests.cs app/tests/test_windows_assemblyview_typed_view.py app/tests/test_windows_commandpalette_typed_view.py app/windows/src/NFStudio.App.Core/Domain/AssemblyView app/windows/src/NFStudio.App.Core/Domain/CommandPalette
# exit 0

# 自检：两页旧版 60 / 53 条 C# 字符串字面量 → page+Domain 缺失 0 / 0（扫描器排除 char 字面量与注释）
# 自检：表头两页 6 类 JSON token 计数全部 0→0；
# 自检：Domain/AssemblyView 全文件旧 JSON 节点类型 0；Domain/CommandPalette 除 CommandPalettePayload.cs 外旧 JSON 节点类型 0（boundary 仅增 JsonObject 7 / JsonNode 2）
```

- 说明：首次 Core 测试时并发 agent 的 LocalModel 正在半成品，出现 2 条与其相关的失败（localmodel run output compact json / record output json）；其收口后本轮重跑全量 PASS。首次 MSBuild 因另一 MSBuild.exe 持有 obj/intermediatexaml/NFStudio.App.dll 报 CS2012 文件锁（非代码错误），重试后 0 warning / 0 error。这两次噪声均来自并发工作区，不是本任务改动。

### 新测试覆盖

- AssemblyViewViewTests（406 行）：Show 全字段/阶段排序/对象过滤/null title/短长 digest/FirstNode/missing 过滤/缺失数组与 summary 默认/非对象根；Select 全字段/detail 紧凑文本与旧 ToJsonString 逐字对照/actions 逐项 legacy S·Truth·ToJsonString 对照/字符串 "TRUE"·数字 1·对象 why·JSON 字符串 input_template/空字段默认/标量 detail/diff 全字段·跳过 null 行·unavailable/无基线 diff/lines 非数组/非对象 diff；SubmitTask 与 Execute 字段/null record/S 文本 already/非对象根；Text/Truth/Compact 与旧 PageUi 助手逐类对照（字符串/数字/布尔/对象/数组/null/空串/缺失）；ViewModel 初始/SetOrder/Begin-EndLoading/AcceptView 清 selection/DropSelection 保留 id/IsCurrentSelection/AcceptSelection/Action/早退条件/ClearView/拒绝 null。
- CommandPaletteViewTests（225 行）：MyActions 全字段/非对象条目跳过/带引号 JSON 文本·数字·布尔·null·对象·缺失的 Trimmed/RawOr 回退/旧 row·meta 表达式逐条对照/空默认/非数组/非对象根/null Result；TextSemantics 逐类型对照 legacy Trim/ToJsonString/RawOr/ArrayItems；PlanPayload Parse 对象/空白/数组/null/数字/字符串根/错误 JSON throws JsonException/PlanObject DeepEquals 旧 JsonNode.Parse 对象/引用不复制/PlanText 与旧 Compile(routes).ToJsonString() 逐字对照/空参数 throws；ViewModel 初始/拒绝 null/AcceptCatalog/SearchCapabilities 与 CapabilityCatalog.Search 同源同数/CapabilityAt/Begin-End/无目录搜索/ClearCatalog。
- 新静态门（各 6 条）：页面零 JSON token/旧 S·Truth/服务调用与入参/typed parser 与 VM 接线/旧控件名·事件·方法·文案·a11y·v6 静态锚点/Domain UI-free·非 boundary 文件零旧节点类型·boundary 锚点/旧字符串与 Core 测试接线覆盖。
- 既有门未改：test_v6_62_e2e、test_v6_60_e2e、test_capability_registry、test_windows_v6_pages、test_windows_v6_page_behaviors 等 114 条全部通过。

## 剩余 / 遗留

- 未做 WinUI 真机 UI smoke / 屏幕读屏器实测（本环境只做编译 + Core 单测 + 静态/e2e 门；XAML 未改，旧「未跑」注记仍在）。
- 未 commit；新静态门未登记进 .github 显式 pytest 列表（按约束不动该列表，留给 lead 收口）。
- 工作区中的其他页面迁移（LocalModel / EvidenceGap / HumanConfirm / ReadingSet / OfflineTaskPackage / Iade 等）、Domain 对应目录、app/results/GATES.json / SELF_AUDIT.json、根目录临时物/报告是并发会话或既有状态，不属于本任务改动；本轮验证为并发改动回稳后的最终复跑结果。
- A-02 其他页面不在本任务范围。

## 设计偏差

- 与 TaskCenter 同型：展示文案/行格式全部留在页面，旧页字符串字面量在 page+Domain 60/60、53/53 可找到；Domain 只承载 typed view / parser / text 语义 / VM / plan payload 边界，不做文案拼装。
- CommandPalette 的薄 JSON 边界独立在 CommandPalettePayload.cs：因为 AgentService.CheckPlanObject 的既有签名要求 JsonObject，且 CommandPlanCompiler.Compile 返回 JsonObject；页面自身不接触任何旧节点类型，只调 CommandPalettePlanJson.Parse / PlanObject / PlanText 与原有 CommandPlanCompiler.Compile(routes)。Domain 非 boundary 文件零旧节点类型（与 ProjectionSpecRequestJson / WorkbenchJsonBoundary 同型）。
- CommandPalette 的 OnCompose 把旧 `CommandPlanCompiler.Compile(routes).ToJsonString()` 拆成 `CommandPalettePlanJson.PlanText(CommandPlanCompiler.Compile(routes))`；编译调用字面量与入参仍在页面，序列化收进边界。
- 对畸形核心响应比旧页更宽容（空集合/空串默认而非旧 JsonNode 下标抛异常）；正常核心响应字段/顺序/文案/分支保持一致。
- AssemblyView OnShow / Select / OnDiff / SubmitTask / Execute 在 Ok 且 Result 非 null 但 parser 返回 null 时进入既有 Err/失败分支（正常核心响应不会发生）；旧页在这种畸形 Result 上可能抛异常。仅稳健性偏差。
- 旧 AssemblyViewPage 中 `Truth(exec?["available"])` 与 `S(exec?["available"])` 分离为 AvailableTruth（bool）与 Available（string）两个 typed 字段；旧 CommandPalette 的 Trim 与 Raw fallback 分离为 Trimmed/RawOr 两个 helper。已用单测逐值对照旧语义。
