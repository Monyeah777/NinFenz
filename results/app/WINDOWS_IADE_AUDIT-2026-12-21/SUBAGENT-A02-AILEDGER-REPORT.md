# SUBAGENT-A02-AILEDGER-REPORT — A-02「JsonObject 退场」：AiLedgerPage typed view / parser / VM

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-25
- 范围：仅 `app/windows/src/NFStudio.App/Pages/AiLedgerPage.xaml.cs`；新增 `app/windows/src/NFStudio.App.Core/Domain/AiLedger/**`（5 文件，702 行：AiLedgerViews 211 / AiLedgerJson 91 / AiLedgerParser 233 / AiLedgerText 105 / AiLedgerPageViewModel 62）；新增 `app/windows/tests/NFStudio.App.Core.Tests/AiLedgerViewTests.cs`（447 行）+ `Program.cs` 追加 3 行 `AiLedgerViewTests.Run(Check)`；新增 `app/tests/test_windows_ailedger_typed_view.py`（327 行）；本报告。未改 `AiLedgerPage.xaml` / `AiLedgerService.cs` / baseline / threshold / GATES / SELF_AUDIT / conftest / tests list；未 git reset/stash/checkout；未 commit。工作区另有并发 QaPage / Domain/Qa 等改动，未触碰；`Program.cs` 里并发 Qa 的 3 行接线原样保留。
- 结论：AiLedgerPage 全部 JSON 读面切到 typed Domain/AiLedger 的 view/parser/text/VM；页面 JSON 读面 token 清零（`JsonObject` 20→0、`JsonArray` 4→0、`System.Text.Json` 1→0、`ToJsonString` 6→0、`Truth(` 3→0、`StructuredContent` 5→0；`JsonNode` / `JsonValue` / `GetValue<` 原本 0 仍 0）；页面 267→173 行。Domain/AiLedger 5 文件 702 行：旧节点类型 0、`GetValue<` 0、`System.Text.Json.Nodes` 0、UI 依赖 0。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/AiLedger/`，新增 702 行）

- `AiLedgerViews.cs`（211 行）：全部 typed view —— `AiLedgerSubjectView`（Kind/Id/Path/DigestBefore/DigestAfter）、`AiLedgerProviderRefView`、`AiLedgerUsageView`（PromptTokens/CompletionTokens/TotalTokens/Cost/Unit/Source）、`AiLedgerAcceptanceView`（AcceptedBy/AcceptedAt/AcceptanceDigest）、`AiLedgerSourceView`、`AiLedgerRecordView`（LedgerSeq/Id/At/Subject/Provider/Model/PromptVersion/ContextManifestId/ContextDigest/Usage/OutputDigest/TaskId/TaskDigest/CandidateId/ActionIds/Acceptance/Source/RecordDigest）、`AiLedgerHistoryView`（Count/Total/LedgerDigest/HeadDigest/ListDigest/Selection/Records）、`AiLedgerAppendView`（AddedTruth/AlreadyTruth/RecordId/Seq/Count/LedgerDigest/HeadDigest/AppendDigest/Record）、`AiLedgerLedgerView`、`AiLedgerSubjectLiveView`（Exists/Path/Digest/MatchesDigestAfter）、`AiLedgerTaskView`、`AiLedgerContextView`（Status/ContextManifestId/CallId/ContextDigest/DigestMatches/ManifestPath/ManifestDigest/Proof）、`AiLedgerProviderCardView`（Status/ProviderId/Kind/CardId/CardDigest/ActualDigest/Path）、`AiLedgerTraceItemView`（RecordId/TraceDigest/Ledger/SubjectLive/Task/Context/Provider/CandidateRaw/ActionRaw/AcceptanceRaw/Record?）、`AiLedgerTraceView`、`AiLedgerIssueView`（Code/Path/Message/Fix）、`AiLedgerVerifyView`（Ok/Count/LedgerDigest/RecomputedLedgerDigest/HeadDigest/RecomputedHeadDigest/VerifyDigest/Issues）、`AiLedgerExportView`（Count/Format/File/ManifestFile/FileSha256/ExportDigest/ManifestDigest/LedgerDigest/HeadDigest/Filters/RecordDigests）。字段全部为解析后的展示文本/布尔，默认空串/空列表等价旧页 `c?[...]` 缺失；`Record?` 保留旧页「仅 record 是 object 才输出 record 行」语义。
- `AiLedgerJson.cs`（91 行）：旧 `S(...)` / `Truth(...)` / `ToJsonString()` / `action_ids` 拼接的 typed 等价物；**只用 JsonElement/JsonSerializer**。`Root(CoreResponse)`（SerializeToElement，非 object/null → null）、`NodeText`（缺失/JSON null → 空串，字符串取原文，其他紧凑 JSON 文本）、`Property`、`Object`（旧 as-object 语义）、`Read`、`Truth`（复刻 `PageUi.Truth`：JSON bool true 或字符串 "true"（OrdinalIgnoreCase）为真，字符串 "1"/数字/"yes" 为假）、`ObjectItems`（仅 object 条目 + Clone）、`CompactOr`（旧 `?.ToJsonString() ?? fallback`：字符串保留 JSON 引号，缺失/JSON null 回退）、`ArrayText`（旧 `"[" + string.Join(",", aa.Select(S)) + "]"`，非数组 → "[]"）。
- `AiLedgerParser.cs`（233 行）：`CoreResponse` → view 的唯一解析入口。`History`（count/total/ledger_digest/head_digest/list_digest/selection + records 仅 object）、`Append`（added/already 的 Truth、receipt 字段、record 仅 object 否则空记录）、`Trace`（count/digests + items 仅 object）、`Verify`（ok/count/六个摘要 + issues 仅 object）、`Export`（manifest 全部字段 + filters/record_digests 紧凑原文）；私有 `ParseRecord` / `ParseSubject` / `ParseProviderRef` / `ParseUsage` / `ParseAcceptance` / `ParseSource` / `ParseTraceItem` / `ParseLedger` / `ParseSubjectLive` / `ParseTask` / `ParseContext` / `ParseProviderCard`。覆盖旧页读到的全部字段（record/subject/provider/usage/acceptance/source/action_ids、trace 的 ledger/subject_live/task/context/provider/candidate/action/acceptance、verify issues code/path/message/fix、export filters/record_digests、append receipt）。**解析永不返回 null**：结果非 object/缺 result → 全默认 view（旧页 S(null) 空串语义），页面仍以 `response.Ok` 判定成功/失败与 Err 文案。
- `AiLedgerText.cs`（105 行）：旧动态文案逐字搬运 —— `RecordLine(AiLedgerRecordView?)`、`HistoryRow`、`History`（史料 count/total 条 + 摘要 + filters）、`Append`（同为 already 幂等 / 已追加 / 史料回执头 + 尾 `\n` 换行，**无尾随空格**）、`Trace` + `AppendTraceItem`（追源头 + 每项 9 行 subject_live/task/context/provider/candidate/action/acceptance/record）、`IssueLine`、`Verify`（账本复核 ok=… + `[ISSUE]` 行）、`Export`（已导出史料 … format/file/manifest/file_sha256/export_digest/manifest_digest/ledger_digest/head_digest/filters/record_digests）。全部标点、空格、`→`、`·`、全角冒号与旧页一致。
- `AiLedgerPageViewModel.cs`（62 行）：`AiLedgerCall<T>`（typed Value + 原 `CoreResponse` 信封，供 `Err(call.Response)` 与 Ok 判断）+ `AiLedgerPageViewModel`：`Root => _service.Root`、`Append(sourceKind, sourceId, confirm, reason)`、`History(objectRef, kind, id, path, pathPrefix, digest, taskId, candidateId, actionId)`、`Trace(recordId, objectRef, kind, id, path, pathPrefix, digest, taskId, candidateId, actionId)`、`Verify()`、`Export(format, outPath, confirm, reason, objectRef, kind, id, path, pathPrefix, digest, taskId, candidateId, actionId)`。参数顺序与旧调用逐字一致，原样转发既有 `AiLedgerService` 的 5 个方法（history/trace/verify 只读；append/export 写 op 的 confirm/reason/筛选原样传入），无缓存、无 UI 依赖。

### 2) 页面接入（只改 `AiLedgerPage.xaml.cs`；267 → 173 行）

- 删除 `using System.Linq;` / `using System.Text.Json.Nodes;`、旧 `RecordLine(JsonObject)` JSON 解析/拼装、直接 `S(...)`/`Truth(...)`/`.StructuredContent`/`.ToJsonString()`；改为 `using NFStudio.App.Core.Domain.AiLedger;`、`List<AiLedgerRecordView> _records`、四处 `if (_svc.AiLedger is not { } ledger)` + `new AiLedgerPageViewModel(ledger).<op>(...)`。
- 五个服务 handler `OnAppend` / `OnHistory` / `OnTrace` / `OnVerify` / `OnExport` 的校验、旧失败前缀与 `ShowError`/`ClearErrors`/`AutomationProperties.SetName` 顺序保持：`call.Response.Ok` 失败 → 旧前缀 + `Err(call.Response)` + `ShowError(call.Response)`；成功 → `AiLedgerText.<Result>(call.Value)` + ClearErrors + SetName。`OnHistory` 的 `HistoryList.Items.Clear()`/`_records.Clear()`/foreach 列表填充保持，仅改为 typed Records + `AiLedgerText.HistoryRow`；`OnHistorySelected` 用 `_records[i].Id` 回填 `RecordIdBox`、`AiLedgerText.RecordLine(_records[i])` 回填 `TraceText`。
- XAML 控件名/事件/旧文案未改：全部 12 个事件处理器（含 `OnPageKeyDown` / `OnObjectKeyDown` / `OnRecordKeyDown` / `OnHistorySelected` / `OnClear` / `OnHelp` / `OnBack` 生成 partial）与 36 个控件名、`RootText` 数据根说明、五条错误前缀、`失败原因与修复`/`已清空`/`帮助已切换` 读屏文案、V6-52 静态契约 token（`OnAppend`/`OnHistory`/`OnTrace`/`OnVerify`/`OnExport`/`OnBack`/`AutomationProperties.SetName`/`VirtualKey.Escape`/`VirtualKey.Enter`）、`A-02` 说明注释均保留。
- 未改 `AiLedgerPage.xaml`、`AiLedgerService.cs`、`ServiceGraph`/`AppServices.cs`、CoreOps/核心 Rust；服务调用仍全部经同一 `AiLedgerService` 五 op。

### 3) 测试与静态门

- `AiLedgerViewTests.cs`（447 行，`Run(Check)`）：History（records 跳非 object、count/total 原文本、selection 紧凑 JSON、RecordLine/HistoryRow/History 旧文案全文、空/缺字段、action_ids S 语义）；Append（added/already 真值、三头文案、record 缺失/非 object 空记录、尾换行无多余空格）；Trace（嵌套 ledger/subject_live/task/context/provider/raw 全字段、字符串保留引号、JSON null → "-"、record 非 object 不输出行、全文 20 行旧文案）；Verify（ok 全文、tampered ok=false + 两条 issue、issue 行与跳非 object）；Export（全字段、filters/record_digests 紧凑原文、缺失/JSON null 回退 "{}"/"[]"）；helper（Root 非 object、NodeText 各类型、Read、Object、Truth 布尔/字符串大小写不敏感/非真值、CompactOr 引号/回退、ArrayText null/object/string/非数组、ObjectItems 跳非 object）；EdgeCases（五种 parser 对非 object/缺 result 全默认 view、非数组 records/items/issues、selection 字符串、trace record 非 object）；ViewModelShape（Root 转发、泛型 call、五个方法与 9/10/0/13 参数类型与名、Call 保持 Value+Response）。
- `test_windows_ailedger_typed_view.py`（327 行，7 条静态门）：Domain 5 文件存在；页面零 JSON token（含 JsonDocument/JsonElement/JsonSerializer/.ToJsonString/.StructuredContent/.Payload/["/旧 Truth/旧 RecordLine/直接 `_svc.AiLedger.<op>(`）；页面走 typed VM/Parser/Text 与 5 条 VM 调用/7 处 Text 调用/5 个 `_svc.AiLedger` 捕获；VM 签名与 service 原样转发；Domain 无 UI/无旧节点类型/无 GetValue</无 Nodes，Views 18 类与语义字段、Json helper、Parser 全部解析字段/锚点、Text 全部旧文案锚点；页面 12 handler + 36 控件 + 旧静态文案/读屏/键位 + XAML Accessibility 计数（Name ≥30、LiveSetting ≥6）+ V6-52 锚点；`AiLedgerService` 签名/op 常量/UI-free 契约未改；Core 测试接线与覆盖标签存在。

## 验证证据（本机实跑，2026-12-25）

```
# Core 单测（含 AiLedgerViewTests.Run）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成：NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误 · 已用时间 00:00:30.19

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# 当前 cjk_code_literals=2153 <= baseline 2164；本轮所有新 Domain 方法块 <60 行，未触 ge_60/ge_100

# 新静态门
python -X utf8 -m pytest app/tests/test_windows_ailedger_typed_view.py -q --tb=short -p no:cacheprovider
# 7 passed in 0.50s（另一次 7 passed in 0.27s）

# 相关 v6 gate（V6-52：AiLedger static studio contract）
python -X utf8 -m pytest app/tests/test_v6_52_e2e.py -q --tb=short -p no:cacheprovider
# 14 passed in 12.48s

# Windows 相关静态门 + V6-52 static
python -X utf8 -m pytest app/tests/test_windows_ailedger_typed_view.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_states.py app/tests/test_windows_ux_design_gates.py app/tests/test_windows_a05_cancellation.py app/tests/test_v6_52_e2e.py::test_11_cli_parity_permissions_mcp_and_studio_static -q --tb=short -p no:cacheprovider
# 73 passed in 11.75s
```

## 设计偏差 / 说明

- **无 JsonObject 请求边界**：`AiLedgerService` 五个方法签名本来就返回 `CoreResponse`（内部用 CoreOps/CoreNative），不要求页面传 JsonObject；Domain 全程只用 JsonElement/JsonSerializer 读响应，旧节点类型零残留（无需 MappingPayloads 类边界）。未改服务、XAML、Rust 核心。
- **typed view 不返回 null**：旧页在 `r.Ok == true` 但 `StructuredContent` 非 object 时仍用 `c?[...]` 输出空标签，因此 parser 对非 object/缺 result 返回全默认 view 保持相同展示；成功/失败由页面 `call.Response.Ok` 决定，默认 view 不会被当作成功回执伪造（错误仍走旧前缀 + Err）。
- **Truth 语义**：沿用旧页全局 `PageUi.Truth`（bool true 或字符串 "true" 大小写不敏感），不是 Stale/MappingJson 的严格只认 bool true；`verify.ok` 只做 `S()` 文本（"true"/"false"），不做真值切换。
- **CompactOr / ArrayText**：旧 `?.ToJsonString() ?? fallback` 的字符串带 JSON 引号与缺失/null 回退语义、旧 `action_ids` 的 `S(x)`（字符串不加引号）语义分别保留；测试锁定 `candidate` 字符串带引号、null → "-"、空元素 → 空、对象紧凑、`action_ids` 数组文本。`selection`/`filters`/`record_digests` 非法类型/JSON null 回退 `{}`/`[]`。
- **嵌套对象容错**：旧 `as JsonObject` 判读对应 `AiLedgerJson.Object(...)`；非 object（含数组/字符串/null）一律按空 view 处理，字段全空；`ObjectItems` 跳过非 object 条目，顺序保持。
- **未改 baseline/threshold/tests list**：按任务约束不触碰 `results/app/WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json`、i18n baseline、`.github/workflows/app-native.yml` 的 tests list；故新增的 `test_windows_ailedger_typed_view.py` **尚未被测试清单引用**（CI 若需要纳入请 lead 统一加一行）；棘轮当前指标均 <= baseline，`--check` 仍 ok（未刷新 baseline 的 json_object 等更高旧值不构成回归）。
- **并发工作区**：本任务开始时 `app/results/GATES.json`、`SELF_AUDIT.json` 已有并发改动；执行中 QaPage / Domain/Qa / QaViewTests / Program.cs Qa 接线等并发改动出现，未触碰、未回滚；`Program.cs` 仅追加本任务 AiLedger 3 行（另见并发 Qa 3 行原样保留）。
- **未跑**：WinUI 交互式 UI smoke / 屏幕阅读器实测（本环境仅静态门 + x64 构建 + Core 单测 + pytest；V6-52 全模块 E2E 已跑 14 passed）。

## 剩余 / 遗留

- 本任务功能无遗留；`AiLedgerPage` 的 JSON 读面已全部 typed，Domain 无后续 JSON 边界需删。
- 待 lead 统一处理：把新静态门加入 `.github/workflows/app-native.yml` 的 tests list（按约束未自行改）；可选刷新质量/i18n baseline（当前 check 已 ok）。
- 未跑项见上（WinUI UI smoke / 屏幕阅读器实测）。
- 未 commit（按任务约束）。
