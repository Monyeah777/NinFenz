# SUBAGENT-A02-WORKBENCH-REPORT — A-02「JsonObject 退场」：WorkbenchPage 全组 partial typed view / parser / 边界

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-25
- 范围：改 `app/windows/src/NFStudio.App/Pages/WorkbenchPage.xaml.cs`、`WorkbenchPage.Ade.cs`、`WorkbenchPage.Agent.cs`、`WorkbenchPage.Assemble.cs`、`WorkbenchPage.Code.cs`；新增 `app/windows/src/NFStudio.App.Core/Domain/Workbench/**`（6 文件、1,103 行）；新增 `app/windows/tests/NFStudio.App.Core.Tests/WorkbenchViewTests.cs` + `Program.cs` 追加 Workbench 接线；新增 `app/tests/test_windows_workbench_typed_view.py`；本报告。未改 XAML、baseline/threshold、GATES/SELF_AUDIT/conftest/.github 测试清单；未 git reset/stash/checkout；未 commit。
- 结论：5 个 Workbench partial 的 JSON 节点 / `GetValue<` / `System.Text.Json` 全部清零（JsonObject 65→0、JsonNode 9→0、JsonArray 45→0、JsonValue 1→0、GetValue< 122→0、System.Text.Json 12→0）。读、展示、写盘、回传路径全部经 typed domain；既有 IadeWorkspace / Agent / Production / ProductionWorkbench 调用、XAML 控件名/事件、旧文案与方法锚点保留。Core 单测、Release x64 MSBuild、ratchet、新静态门与相关 Windows/v6 合约门均通过。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/Workbench/`，6 文件 1,103 行）

- `WorkbenchViews.cs`（107 行）：全部 CoreResponse 读面 typed view —— `WorkbenchDocumentView` / `WorkbenchBlockView` / `WorkbenchAnnotationView` / `WorkbenchSearchHitView` / `WorkbenchSearchPageView` / `WorkbenchDocumentOpenView` / `WorkbenchClaimView`（含 `Raw` 原对象与 `WorkbenchAnchorView` span 语义）/ `WorkbenchPlanStepView` / `WorkbenchPlanView` / `WorkbenchGraphView` / `WorkbenchGraphNodeView` / `WorkbenchGraphEdgeView` / `WorkbenchAgentExecuteView` / `WorkbenchAgentEventView` / `WorkbenchAgentReportView` / `WorkbenchReportPlanStepView` / `WorkbenchValidationView` / `WorkbenchCheckpointView` / `WorkbenchAssetView`。
- `WorkbenchJson.cs`（98 行）：`CoreResponse.Result → JsonElement` 唯一读边界；只读 JsonElement（`ValueKind` / `TryGetProperty` / `TryGetInt32` / `TryGetBoolean` 语义），字段缺失、null、形状不符回退旧页 `??` 默认值；不出现旧节点类型。
- `WorkbenchViewParser.cs`（363 行）：`CoreResponse → typed view` 唯一解析边界，入口覆盖 Documents / Stats / Open / Claims / Annotations / Search / ImportFolder / Repair / DocumentId / FirstBlockId / Asset / Validation / Checkpoint / Status / Verdict / Path / ImportedCount / AgentExecute / AgentReport / Graph；并给出 `AgentPlan(JsonElement)` / `PlanView(JsonElement?)` / `MetaDigest(JsonElement?)` 的 typed 读面。列表只收 JSON 对象条目；数组原始长度（`total`/`errors`/`nodes` 计数、非对象步骤条目）保留与旧页一致的语义。`AgentStep` 同时保留紧凑原文（`RawJson`）供回传服务。
- `WorkbenchModels.cs`（121 行）：页面持有的 typed 状态 —— `WorkbenchModule`（原 `_module`，保留紧凑原文/Id/Title/Schema/PropertyCount/IsEmpty）、`WorkbenchAgentStep`（`RawJson`/Id/Tool/Risk）、`WorkbenchAgentPlan`（`RawJson` + steps typed 读面 + 非对象条目为 null 的原始长度）、`WorkbenchAgentRun`、`WorkbenchArtifact`、`WorkbenchAssembleInputs`（有序槽位字典 + 原位替换）、`WorkbenchProvenanceView`、`WorkbenchAdeTask`（首步 expected/后续步骤 id 规则）、`WorkbenchAdePlanStep`、`WorkbenchAdePatch`。
- `WorkbenchDisplay.cs`（15 行）：`WorkbenchDisplay.StepLine` 复刻 `WorkbenchPlanText.StepLine` 的 `id · stage · executor [· module]` 输出（`? ` 与空串回退一致）。
- `WorkbenchJsonBoundary.cs`（399 行）：既有服务签名要求 `JsonObject` 的唯一薄边界（`using System.Text.Json.Nodes` 仅此文件；Domain 不出现 `JsonNode`/`JsonValue`/`GetValue<`）。提供 `JsonObject`/`JsonArray` 请求构造与序列化：模块 Parse/Indented/Object、PlanView/MetaDigest、ClaimObjects、AssembleInputsObject、ArtifactObjects、ProvenanceFor/AttachAssetProvenance/ProvenanceIndented、SearchHistory Parse/Serialize、Agent Builtin/Auto/Custom/Export/NormalizeArgs/CreateStep/AgentPlanObject/SingleAgentStep/AgentRunJson/ParseAgentRun、ModuleRunJson/ParseModuleRunBlocksBefore、AdeTaskJson/AdePatchCompact/AdePatchJson、FormatJson（JSON 缩进格式化）。

### 2) 页面接入（5 个 partial，xaml.cs 1,524 行 ≤ 1,600 门限）

- 全部删除 `using System.Text.Json.Nodes;`，增加 `using NFStudio.App.Core.Domain.Workbench;`；字段改为 typed：`List<WorkbenchDocumentView>` / `WorkbenchBlockView` / `WorkbenchAnnotationView` / `WorkbenchClaimView` / `WorkbenchSearchHitView` / `WorkbenchAgentStep` / `WorkbenchArtifact`、`WorkbenchModule`、`WorkbenchAgentPlan?`、`WorkbenchAssembleInputs`、`WorkbenchAdeTask?`。
- xaml.cs：文档/块/claim/annotation/open/搜索/导入统计/repair/graph/validation/checkpoint/asset/CCOS/agent execute/report 读面全部走 `WorkbenchViewParser`；搜索历史读写走边界；模块加载/编辑/格式化走边界；claim span 用 `WorkbenchAnchorView.At/Count`；`OnDocSelected` / `Refresh` / `OnDocTitleTapped` / `OnExportAssetDefault` / `OnVerifyAsset` / `OnThreeSourceDemo` / `OnFloatLeft` / `OnFloatRight` / `OnModuleDragStarting` / `OnAgentDrop` / `OnRollbackModuleRun` 的 JSON 读写全部替换为 typed 访问，行为与分支顺序保留。
- Ade.cs：`SaveAdeTrace` 改收已缩进文本；`OnAdeTask` 用 `WorkbenchAdeTask`；`OnAdeAddTaskStep` 用 `_adeTask.AddStep`；claim/annotation/block/artifact 查找改 typed；patch 用 `WorkbenchAdePatch` + `AdePatchCompact` 计算摘要 + `AdePatchJson` 落盘（digest 前/后 JSON 与旧 `JsonObject` 构造 DeepEquals 级一致，单测锁字节）。`ApplyAdeSelectedNode` / `ApplyAdeTaskSteps` / 回滚逻辑保留。
- Agent.cs：`OnAgentPlan` 的 custom/builtin 计划经 `CustomAgentPlan`/`BuiltinAgentPlan` + `AgentPlanObject` 校验；`OnAgentExport` 经 `ExportAgentPlan`；`OnAgentReport` 传 `ModuleObject(_module)` 并读 typed `AgentReport`；`OnAgentAutoPlan`/`OnAgentAddStep`/`OnAgentStep`/`OnAgentLoadRun`/`SaveAgentRun`/`OnAgentResume`/`OnAgentExecute` 全部 typed；`FillAdeNodes` 改吃 `WorkbenchGraphView`；`OnAttachArtifact`/`OnCcosTask`/`OnCcosImport` typed；`_agentSteps` 保留 raw 供计划回传。
- Assemble.cs：claims 以 `WorkbenchClaimView.Raw` 原样回传 `workbench.Build`；`_assembleInputs` 以 typed 字典经边界还原；plan 列表/plan schema/meta digest/module+slot 计数改 `PlanView` + `WorkbenchDisplay.StepLine`；provenance 经 `ProvenanceFor`/`AttachAssetProvenance`/`ProvenanceIndented`；L1/checkpoint/export artifact typed。
- Code.cs：`OnFormatCode` 改 `WorkbenchJsonBoundary.FormatJson`（JSON null → 原文不动；非法 JSON 仍抛 `JsonException` 进页面 catch 显示 `格式化失败：…`）；其余代码编辑器/高亮逻辑未动。

### 3) 测试与静态门

- 新增 `WorkbenchViewTests.cs`（512 行，`Run(Check)`）：Coverage 全部 parser 读面、分隔/缺失/非对象条目语义、claim span 与 sentence_span 回退/原始 Count、`Raw` 透传；边界 parity —— module compact/indented 与 `JsonNode.Parse(...).ToJsonString(...)` 逐字比对，PlanView/`WorkbenchPlanText.StepLine`、ProvenanceFor/`WorkbenchPlanText.ProvenanceFor`（entries/labels/indented）、agent builtin/auto/manual step/custom/export/single-step/run/module-run 与旧 `JsonObject` 构造 `JsonNode.DeepEquals` 或等文本比对、AdeTask/AdePatch 字节 parity、FormatJson parity、搜索历史 parity；`NormalizeAgentArgs` 空/对象/数组/null/非法异常；默认值 `?`/空串/缺省 0 的旧 `??` 语义。
- 新增 `app/tests/test_windows_workbench_typed_view.py`（8 条静态门）：5 个 partial 的 JSON token 0（含 JsonElement/JsonDocument/JsonSerializer/.ToJsonString/.DeepClone）；typed 域全路径接线 + 30 个边界方法 + 20 个 parser 方法；既有 IadeWorkspace/Agent/Production/ProductionWorkbench/AgentPolicyStore/WorkbenchCodeOps 调用与旧方法/文案锚点；Domain UI-free 且旧节点类型仅 `WorkbenchJsonBoundary.cs`；XAML 控件/事件/可访问性锚点；xaml.cs CJK 0 且 UxCode 资源锚点仍在；Core 测试接线与覆盖锚点。
- `Program.cs` 仅追加 4 行 `// ... WorkbenchViewTests` + `NFStudio.App.Core.Tests.WorkbenchViewTests.Run(Check);`。

## 验证证据（本机实跑，2026-12-25）

```
# Core 单测（含 WorkbenchViewTests.Run）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# exit 0：已成功生成。 0 个警告 0 个错误（NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App）

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# 本轮现场：json_object 1156 baseline → 1115（页面 -65、Domain 边界净增 +44，净 -41）；
# json_node 151 → 143（页面 -9、Domain 0）；get_value_generic 228 → 105（页面 -122、Domain 0）；
# null_forgiving 0；ensure_calls 102（不变）；async_void 0；max_lines 123 / ge_60 14 / ge_100 1 / cancellation_token 26 均不高于基线。

# 新静态门
python -X utf8 -m pytest app/tests/test_windows_workbench_typed_view.py -q --tb=short -p no:cacheprovider
# 8 passed

# 相关 Windows 静态 / UX / v6-14/15 合约 / A05 门（共 20 文件）
python -X utf8 -m pytest app/tests/test_windows_workbench_typed_view.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_a05_cancellation.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_ux_i18n.py app/tests/test_windows_i18n_resources.py app/tests/test_windows_ux_a11y.py app/tests/test_windows_ux_states.py app/tests/test_windows_ux_design_gates.py app/tests/test_windows_ux_responsive.py app/tests/test_windows_q0_encoding.py app/tests/test_windows_ux_terms.py app/tests/test_v6_14_contract.py app/tests/test_v6_15_contract.py app/tests/test_windows_ux_p2_screenshot.py -q --tb=short -p no:cacheprovider
# 129 passed in 80.12s

# 旧文案字面量回归（git snapshot .ptc-tmp/a02fp-59492f01 的旧 5 个 partial vs 新 page+Domain+XAML）
# old unique literals: 554；missing: 3 —— 全部是插值模板（"步骤 {_agentCursor + 1}/{steps.Count} · {step[...]}..."/"执行 {verdict}，事件 {events?.Count ?? 0}；可重试。"），
# 仅表达式改 typed；用户可见渲染文本保持 "步骤 N/M · tool · verdict" / "执行 verdict，事件 N；可重试。"。其余 551 条固定字面量 0 缺失。
```

## 剩余 / 遗留

- 未做 WinUI 真机 UI smoke / 屏幕阅读器实测（本环境只做编译 + Core 单测 + 静态/e2e 门；XAML 未改，旧「未实跑」注记仍在）。
- 未跑全仓 pytest / 全量 check12；只跑上述受影响面。
- 未 commit；未改 baseline/threshold、GATES/SELF_AUDIT/conftest、.github 测试清单；新静态门未登记进显式 pytest 列表（约束禁止），由 lead 统一收口。工作区中 Context/InputLock 等其它并发改动不属于本任务。
- 未做 WinUI 真机冒烟验证「畸形响应」路径；Core 单测覆盖正常形状与常见缺失/非对象形状。

## 设计偏差 / 说明

- 服务签名需要 `JsonObject` / `IEnumerable<JsonObject>`（WorkbenchGraph、ProductionWorkbench.Build、Agent.CheckPlanObject/ExecutePlanObject、Production.Validate/RunAssemble/AgentReport），因此 Domain 新增 `WorkbenchJsonBoundary.cs` 作为唯一节点边界（允许的薄 payload/CoreResponse 边界），页面 0 token。Domain 其它文件仅 `JsonElement` / typed。
- `WorkbenchAgentPlan` / `WorkbenchClaimView` / `WorkbenchModule` / `WorkbenchAdeTask` 同时保留原对象紧凑文本或 typed 字段；回传服务时重建等值 `JsonObject`（单测 DeepEquals/文本 parity 锁定；ClaimObjects 保留 claim 全部额外字段，不丢 Build 所需字段）。
- 旧页对字段类型不符（如 bool 字段放字符串、int 放字符串、cursor 放字符串）会抛异常；新 parser 统一容错为旧 `??` 默认值（null/0/false/空串/空数组），只在畸形响应上偏离，正常形状输出逐字一致（Projection 等已迁页同样取舍）。`modules`/`slots` 非数组时旧页会抛，新 parser 计 0；`LoadSearchHistory` 对数组内非字符串项跳过而非中断（旧会抛被外层 catch）。
- `WorkbenchJsonBoundary` 的缩进选项带 `DefaultJsonTypeInfoResolver`（.NET 8 对程序化构造的 `JsonNode` 调 `ToJsonString(options)` 需要它）；输出与旧 `ToJsonString(WriteIndented)` 在单测中逐字 parity。页面的 JSON 缩进格式化等价于旧 `JsonNode.Parse(...).ToJsonString(WriteIndented)`。
- `OnAgentStep` / `OnAgentExecute` 的状态插值模板表达式由 `steps.Count` / `step["tool"]?.GetValue<string>()` / `events?.Count ?? 0` 改为 typed 对应值，渲染文本一致；这是 554 条旧字面量中唯一 3 条「差异」（模板 token 非固定文案）。
- `_module` 不再持有原 `JsonObject` 实例，但保留完整紧凑原文，`ModuleObject` 重建后在 `WorkbenchGraph` / `AgentReport` 与旧页字段等价；测试覆盖 module compact/indented 与中文转义 parity。
- `WorkbenchPage` 原本无 `OnBack`（`PageBack.g.cs` 也不含它），未新增/删除该绑定；其它页面通用 `OnBack` 锚点不受影响。
- 未改 `WorkbenchPlanText.cs` / `AgentPlanFactory.cs` / `ProductionWorkbench.cs` / 服务；页面不再直接调 `WorkbenchPlanText.StepLine` / `ProvenanceFor`，由 Domain `WorkbenchDisplay` 与 `WorkbenchJsonBoundary.ProvenanceFor` 调/等价实现，原 helper 与其旧测试仍在并保持绿。
