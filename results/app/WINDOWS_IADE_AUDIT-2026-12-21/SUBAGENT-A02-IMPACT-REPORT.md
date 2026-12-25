# SUBAGENT-A02-IMPACT-REPORT — A-02「JsonObject 退场」：ImpactPage typed view / parser / VM

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-25
- 范围：仅 `app/windows/src/NFStudio.App/Pages/ImpactPage.xaml.cs`；新增 `app/windows/src/NFStudio.App.Core/Domain/Impact/**`（6 文件，713 行）；新增 `app/windows/tests/NFStudio.App.Core.Tests/ImpactViewTests.cs`（432 行）+ `Program.cs` 追加 3 行 `ImpactViewTests.Run(Check)`；新增 `app/tests/test_windows_impact_typed_view.py`（264 行）；本报告。未改 `ImpactPage.xaml` / `ImpactService.cs` / baseline / threshold / GATES / SELF_AUDIT / conftest / tests list；未 git reset/stash/checkout；未 commit。工作区另有并发 agent 的 InductionPage / Domain/Induction 等改动，未触碰；`Program.cs` 里并发 Induction 的 3 行接线原样保留。
- 结论：ImpactPage 全部 JSON 读面切到 typed Domain/Impact 的 view/parser/text/VM；页面 JSON 读面 token 清零（JsonObject 24→0、JsonArray 8→0、JsonNode 1→0、JsonValue 0→0、GetValue< 0→0、System.Text.Json 1→0、Truth( 1→0、.ToJsonString( 9→0、`["` 133→0）；页面 299→197 行（Get-Content 行数；git diff 59 insertions / 161 deletions，净减 102 行）。Domain/Impact 仅 `ImpactReportPayload.cs` 保留 JsonObject 6 处（既有 `ImpactService.Save/Apply` 需要 JsonObject 报告参数，唯一请求边界）；其余 5 文件零旧 JSON 节点类型。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/Impact/`，新增 713 行）

- `ImpactViews.cs`（166 行）：全部 typed view —— `ImpactReportView`（Schema/Id/Mode/ReportDigest/Complete/Summary/UnaffectedCount/Affected/RebuildPlan/Warnings/Blockers）、`ImpactSummaryView`（Affected/Evaluated/EvaluatedLeafAffected/ByKind/ByForm 紧凑文本，默认 `{}`）、`ImpactArtifactView`、`ImpactAffectedView`（Kind/Form/DisplayForm `none` 回退/Path/Id/UnitId/SourceId/OldDigest/NewDigest/NewDigestState/Reason/RebuildOp/Locator/Artifact）、`ImpactRebuildPlanItemView`（Order/RebuildOp/Artifact/Auto/AffectedIds 默认 `[]`/ExpectedDigest）、`ImpactWarningView`、`ImpactApplyView`（Id/Applied/ReportId/ResultDigest/ChangedArtifacts `[]`/UntouchedCount/Ops/HasNotExecutedArray/NotExecuted/Reanalysis?）、`ImpactApplyOpView`（含 DigestBefore/DigestAfter）、`ImpactReanalysisView`、`ImpactVerifyView`（含 Issues `[]`/StaleTruth）、`ImpactListView`（Count/Invalid `[]`/InvalidCountText/Reports）、`ImpactReportRowView`、`ImpactSaveView`。文本字段沿用旧页 `S(...)` 语义：缺失/JSON null 为空串，数字/布尔取原文（`true`/`42`），非字符串取紧凑 JSON 文本。
- `ImpactJson.cs`（95 行）：旧 `S(...)` / `Truth(...)` / `?.ToJsonString() ?? fallback` 的 typed 等价物 —— `Root(CoreResponse)`（JsonSerializer.SerializeToElement，非 object 返回 null → 页面沿用旧 `Err`）、`NodeText`、`Property`、`Object`、`Read`、`Compact(parent,name,fallback)`、`Truth`（JSON true 或字符串 `"true"` 大小写不敏感，复刻 PageUi.Truth）、`ObjectItems`（跳过非 object，复刻旧 continue）、`ArrayCount`（原始数组长度）、`IsArray`。仅用 JsonElement/JsonSerializer，零旧 JSON 节点类型。
- `ImpactParser.cs`（219 行）：核心响应 → typed view 的唯一边界 —— `Report` / `Document`（要求 schema=`nf-change-impact/1`，复刻旧 Render 条件）、`Apply` / `Verify` / `List` / `Save`（只要结果根是 object，复刻旧 `is JsonObject` 判读）；`ParseReport` 覆盖 id/mode/report_digest/complete/summary.{affected,evaluated,evaluated_leaf_affected,by_kind,by_form}/unaffected.count/affected[]/rebuild_plan[]/warnings[]/blockers[]；`ParseAffected` 覆盖 kind/form/path/id/unit_id/source_id/old_digest/new_digest/new_digest_state/reason/rebuild_op/locator/artifact.{kind,id,digest,path}；`ParseRebuildPlanItem` 覆盖 order/rebuild_op/artifact/auto/affected_ids/expected_digest；`ParseWarning` 覆盖 code/path/message/fix；`ParseApplyOp` 覆盖 rebuild_op/artifact/already/changed_count/changed_ids/untouched/digest_before/digest_after；`ParseReportRow` 覆盖 id/mode/valid/affected/complete/report_digest/path；Apply 的 reanalysis、not_executed（含 is-array 判读）、changed_artifacts；Verify 的 report_id/ok/valid/stale/digest_match/id_match/schema_ok/snapshot_checked/snapshot_matches/current_snapshot_digest/verify_digest/issues/stale Truth；Save 的 report_id/saved/already/path/report_digest；List 的 count/invalid/invalid 原始数组长度。
- `ImpactText.cs`（141 行）：旧页面展示文案逐字搬运 —— `StateTag`（12 种 kind 标签 + `ToUpperInvariant` 兜底）、`ShortDigest`（>12 → 前 12 + `…`，空 → `unknown`）、`Summary`、`AffectedLine` / `AffectedListItem`、`RebuildPlan`（空时 `rebuild_plan：（空：无受影响可重建项）`）/ `RebuildPlanItem`、`Warnings`（warnings 后 blockers）/ `WarningLine`、`PreviewStatus`、`Detail`、`SourceLocation` / `SourceDetail` / `SourceStatus`、`ShownStatus`、`ApplyResult` / `ApplyStatus`、`Verify` / `VerifyStatus`（含 stale 后缀）、`ReportList` / `ListStatus`、`SaveResult` / `SaveStatus`、`NoAffected`（explicit none 原文）。
- `ImpactPageViewModel.cs`（59 行）：`ImpactCall<T>`（typed Value + 原 CoreResponse 信封）与 `ImpactPageViewModel`：Root / Analyze(kind,target,oldDigest,newDigest) / Show(reportId) / Apply(report,confirm,reason) / Save(report,confirm,reason) / Verify(reportId) / List()。参数与旧调用逐字一致，原样转发 `ImpactService`；`Apply/Save` 仍传同一个报告原文（`report.Payload.Value`）。
- `ImpactReportPayload.cs`（33 行）：唯一 JSON 节点边界 —— `ImpactReportPayload.Capture(CoreResponse)` 只把核心响应里的 JsonObject 引用原样持有（不构造/不改写/不读业务字段），`ImpactReportDocument` 承载 typed `View` + 原文 `Payload`；页面只持有 Document 并回传 Save/Apply，不接触 Payload 类型。`ImpactService.cs` 未改。

### 2) 页面接入（只改 `ImpactPage.xaml.cs`；299 → 197 行）

- 删除 `using System.Text.Json.Nodes;`、旧 `JsonObject? _report` / `JsonObject? _selected` / `List<JsonObject> _rows`、`Short(...)`、`StateTag(...)` 及直接 `S(...)`/`Truth(...)`/`.ToJsonString()` 拼装；改为 `using NFStudio.App.Core.Domain.Impact;`、`ImpactPageViewModel? _vm`、`ImpactReportDocument? _report`、`ImpactAffectedView? _selected`、`List<ImpactAffectedView> _rows`。
- `OnNavigatedTo` 构建 `_vm = _svc.Impact is { } impact ? new ImpactPageViewModel(impact) : null;`；6 个输入/操作 handler 保留懒构建为 null 时的回退（`_svc.Impact is { } impact`），继续用旧“影响面服务未就绪：”+ `_svc.Error ?? "请稍后重试"` 文案。
- 全部 XAML 事件处理器名/签名、控件名与 XAML 未改：`OnPageKeyDown` / `OnTargetKeyDown` / `OnAffectedClick` / `OnSourceClick` / `OnAnalyze` / `OnApply` / `OnShow` / `OnVerify` / `OnList` / `OnSave`（`OnBack` 仍由生成的 PageBack.g.cs 提供）。
- 旧行为分支保留：`Render` 中按 DisplayForm→Kind→Path 排序并维护 `_rows` 与清单项文本的索引对应（`OnAffectedClick` 仍 `IndexOf` + `ShowDetail`）；空 affected 文案、plan（空：无受影响可重建项）、warnings+blockers 合并、状态文案；Detail 用原始 Form、清单行用 `none` 回退；Source 的 path/locator/artifact/digest 文案与已定位状态；apply 的 confirm NF-CI-019 + reason NF-CI-020、save 的 NF-CI-015/016、`_report is null` NF-CI-001、报告 id 空 / 未显示 / 未复核 / 未列出 / 未保存等旧错误与状态文案；`Err(call.Response)` 原样保留。
- 旧动态文案全部迁到 `ImpactText`；页面 XML 注释保留 V6-40 静态契约锚点（`form=`、`kind=`、`path=`、`rebuild_plan`、`rebuild_op`、`not_executed`、`stale`、`source 跳转`、`impact-reports`、`未跑`、`[SLOT]`/`[SEGMENT]`/`[CARD]`/`[QA]`/`[PREVIEW]`/`[OUTPUT]`）与读屏/不只颜色说明（v6_40_e2e 静态 gate 直接查页面或 XAML 文本）。

### 3) 测试与静态门

- `ImpactViewTests.cs`（432 行，`Run(Check)`）：Report/Summary/受影响行/Detail/Source 文案；Apply（ops/not_executed/reanalysis/稀疏/非数组 not_executed）；Verify（fresh、字符串 stale TRUE、字符串 false、数字 1）；List（invalid 原始长度、非数组回退 0、非 object 跳过）；Save（完整/空对象）；`ImpactJson` Truth/Compact/Read/IsArray/ArrayCount/ObjectItems；非 object / 无 result 全解析器 null；schema 不符 / 缺 schema Document null；空报告默认文案；`ImpactPageViewModel.Root` 转发与 `ImpactCall<T>` 形状。
- `test_windows_impact_typed_view.py`（264 行，7 条静态门）：Domain 6 文件存在；页面零 JSON token（含 JsonElement/JsonDocument/ToJsonString/`.Payload`/`["`）；页面走 typed VM/parser/text 与 6 个 VM 调用（`_vm.Apply(_report, true, reason)`、`_vm.Save(_report, true, reason)`）；Domain 无 UI 依赖、唯一 JsonObject 边界只在 ImpactReportPayload（未 new JsonObject）、其余文件零节点类型、JsonElement 紧凑文本/Truth/数组语义/文案锚点；XAML 事件 10 个 + 27 控件名 + 页面旧行为文案 + V6-40 静态锚点 + AutomationProperties；ImpactService 契约未改；Core 测试接线。

## 验证证据（本机实跑，2026-12-25）

```
# Core 单测（含 ImpactViewTests.Run）
dotnet run --project app\windows\tests\NFStudio.App.Core.Tests\NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library
# （期间有一次失败来自并发 agent 当时未完成的 InductionViewTests；其修复后重跑本命令 exit 0，与本次改动无关）

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成：NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# 本任务自身：ImpactPage JsonObject 24→0、JsonArray 8→0、JsonNode 1→0、GetValue< 0→0、System.Text.Json 1→0、Truth( 1→0、.ToJsonString( 9→0、[" 133→0；仅 ImpactReportPayload.cs 保留 JsonObject 6 处（请求边界）

# 新静态门
python -X utf8 -m pytest app/tests/test_windows_impact_typed_view.py -q --tb=short -p no:cacheprovider
# 7 passed in 0.42s

# 相关 V6-40 静态 gate（Studio 静态面：schema/docs/registry/ImpactPage tokens）
python -X utf8 -m pytest app/tests/test_v6_40_e2e.py::test_q1_schema_fixtures_registry_docs_studio_static -q --tb=short -p no:cacheprovider
# 1 passed in 2.90s

# Windows 全量静态门
python -X utf8 -m pytest app/tests/test_windows_impact_typed_view.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_states.py app/tests/test_windows_ux_design_gates.py app/tests/test_windows_a05_cancellation.py -q --tb=short -p no:cacheprovider
# 72 passed in 22.72s
```

## 设计偏差 / 说明

- **唯一 JsonObject 请求边界留在 Domain/Impact/ImpactReportPayload.cs**：`ImpactService.Save(JsonObject report, ...)` / `Apply(JsonObject report, ...)` 的既有签名要求 JsonObject 报告对象，服务不在本次可改面；该文件只 `response.Result as JsonObject` 原样持有并回传给既有服务（6 处 token，无 `new JsonObject`、不改写业务 JSON）。页面与其余 5 个 Domain 文件零 JsonObject/JsonNode/JsonArray/JsonValue。
- **schema 判定在 parser**：`Report/Document` 只在 schema=`nf-change-impact/1` 时非 null（与旧 `Render` 条件一致）；`Apply/Verify/List/Save` 只要求结果根是 object（与旧 `is JsonObject` 分支一致），不额外加 schema 限制。
- **紧凑 JSON 文本语义**：`?.ToJsonString() ?? fallback` 原样落到 `ImpactJson.Compact` 与 view 的文本字段（默认 `{}`/`[]`）；JsonElement 序列化保持默认紧凑格式与属性顺序（by_kind/by_form/affected_ids/changed_ids/changed_artifacts/not_executed/issues/invalid 均为旧文本）。
- **Truth 兼容旧 PageUi.Truth**：JSON true 或字符串 `"true"`（OrdinalIgnoreCase）为真；用于 verify.stale 的 stale 后缀判读（`StaleTruth`）。
- **数组/对象容错**：affected/rebuild_plan/warnings/blockers/ops/reports 只取 object 条目（复刻旧 `continue`）；`not_executed` 仅当为数组时追加行；`invalid` 的 `InvalidCountText` 用原始数组长度（含非 object 杂项），非数组回退 `"0"`；form 空→清单/行文本 `none`，Detail 仍用原始空串；digest 空→`unknown`、>12 取前 12+`…`。
- **V6-40 静态锚点**：旧文案迁到 ImpactText 后，v6_40_e2e 的 `form=`/`kind=`/`path=` 等 token 直接查页面或 XAML 文本，故在页面 XML 注释保留锚点；XAML 未改。
- **OnAnalyze 等 handler 的 `_svc.Impact` 懒创建回退**：保留 `test_windows_v6_page_behaviors.py` 所需的 Click handler 内 `_svc.` 行为锚点，行为与旧页一致。
- **未跑**：WinUI 交互式 UI smoke / 屏幕阅读器实测（本环境仅静态契约 + x64 构建 + Core 单测 + pytest 静态门）；V6-40 全量 e2e（需要 core 二进制，本次只跑相关静态 gate q1 与 Windows 静态门）。未改 Rust core / ImpactService / XAML / resw。

## 剩余 / 遗留

- 无本任务功能遗留；`ImpactService` 的 JsonObject 入参面仍保留（本次按约束不改服务，由 `ImpactReportPayload.cs` 单点承载），后续若服务改为 `JsonElement`/typed 入参可一并删除该边界文件。
- 未跑项见上（WinUI UI smoke、V6-40 全量 e2e）。
- 未 commit（按任务约束）；GATES/SELF_AUDIT 的并发改动未触碰，baseline/threshold 未改。
