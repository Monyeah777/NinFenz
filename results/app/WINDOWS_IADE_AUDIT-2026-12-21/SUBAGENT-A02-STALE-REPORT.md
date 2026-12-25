# SUBAGENT-A02-STALE-REPORT — A-02「JsonObject 退场」：StalePage typed view / parser / VM

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-25
- 范围：仅 `app/windows/src/NFStudio.App/Pages/StalePage.xaml.cs`；新增 `app/windows/src/NFStudio.App.Core/Domain/Stale/**`（5 文件，620 行：StaleViews 150 / StaleJson 84 / StaleParser 208 / StaleText 124 / StalePageViewModel 54）；新增 `app/windows/tests/NFStudio.App.Core.Tests/StaleViewTests.cs`（445 行）+ `Program.cs` 追加 3 行 `StaleViewTests.Run(Check)`；新增 `app/tests/test_windows_stale_typed_view.py`（284 行）；本报告。未改 `StalePage.xaml` / `DataStaleService.cs` / baseline / threshold / GATES / SELF_AUDIT / conftest / tests list；未 git reset/stash/checkout；未 commit。
- 结论：StalePage 全部 JSON 读面切到 typed Domain/Stale 的 view/parser/text/VM；页面 JSON 读面 token 清零（JsonObject 23→0、JsonNode 1→0、JsonArray 11→0、JsonValue 1→0、GetValue< 1→0、System.Text.Json 1→0、Truth( 3→0、.ToJsonString( 0→0、[" 95→0）；页面 272→195 行（git diff：79 insertions / 150 deletions，含并发 Program.cs）。Domain/Stale 5 文件均零旧 JSON 节点类型（词边界）、零 GetValue<、零 UI 依赖。全局 ratchet `--check` ok；Core 测试 PASS；MSBuild Release x64 0 error / 0 warning。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/Stale/`，新增 620 行）

- `StaleViews.cs`（150 行）：`StaleReportView`（Schema/Id/State/ReportDigest/Summary/Preflight/StaleItems/UnknownItems/Items）、`StaleSummaryView`（Stale/Fresh/Unknown/StaleOutputs）、`StaleReportPreflightView`（Blocking/CanDeliver）、`StaleItemView`（State/Kind/Id/Name/Path/Source/Reason/Slot/NodeId/DocumentId/TargetRef/RecordedDigest/CurrentDigest/ValueDigest/RecordedComputedDigest/CurrentComputedDigest/RecordedDatasetDigest/CurrentDatasetDigest/RecordedOutputDigest/RecordedValue/RecordedDisplay/CurrentError）、`StaleErrorView`（Code/Message/Fix）、`StaleBlockerView`（Code/Kind/Id/Path/Message/Fix）、`StalePreflightView`（CanDeliver/CanDeliverTruth/Summary/Blockers/BlockerCount/Report）、`StaleReportsView`（Count 原始数组长度 + Reports）、`StaleReportRowView`、`StaleRecomputeView`（Ok/Report/ReportBeforeDigest/ReportAfterDigest/ChangedCount/Path/Failed）、`StaleFailureView`、`StaleIgnoreView`（Report/Already/By/AcksCount）。文本字段沿用旧 `S(...)` 语义：缺失/JSON null 为空串，数字/布尔取原文（true/42），非字符串取紧凑 JSON 文本。
- `StaleJson.cs`（84 行）：旧 `S(...)` / 本地 `Truth(...)` 的 typed 等价物 —— `Root(CoreResponse)`（`JsonSerializer.SerializeToElement`，非 object 返回 null → 页面沿用旧 `Err`）、`NodeText`、`Property`、`Object`、`Read`、`Truth`（只认严格 JSON bool true；字符串 "true" 不算，与旧页本地 Truth 实测一致）、`ObjectItems`（跳过非 object，复刻旧 continue）、`ArrayCount`（原始数组长度，含非 object 杂项）、`IsArray`。仅用 `JsonElement` / `JsonSerializer`，无旧节点类型。
- `StaleParser.cs`（208 行）：核心响应 → typed view 的唯一边界。`Check`（root object 且 schema=`nf-data-stale/1`）、`Preflight`（root object 且 schema=`nf-data-stale-preflight/1`；blockers 原始长度 + object 行；report 是 object 才非 null）、`Show`（reports 必须是 JSON array → `StaleReportsView`；否则 null → 旧 Err 分支）、`Recompute`（root object 即非 null；Ok=Truth(ok)、Report=object 时解析、ChangedCount=changed 原始长度、Failed 只取 object 行）、`Ignore`（root object 且 report 是 object 才非 null；Already/By/AcksCount）。`ParseReport` 覆盖 id/state/report_digest/summary.{stale,fresh,unknown,stale_outputs}/preflight.{blocking,can_deliver}/stale_items[]/unknown_items[]；`ParseItem` 覆盖旧页 Line/ShowDetail 读到的全部字段与 current_error.{code,message,fix}；`Items` = stale_items 后 unknown_items（顺序即清单下标）。嵌套 report 不校验 schema（旧 FillReport 同样不校验）。
- `StaleText.cs`（124 行）：旧页面展示文案逐字搬运 —— `Icon`（⚠ STALE / ？UNKNOWN / ✓ FRESH 与 fallback）、`ItemLine`、`Summary`、`ListItem`（idx + 全角 ｜）、`ItemBlocker`（stale→data_stale，否则 data_stale_unknown）、`AllFreshDetail`/`AllFreshDigest`/`AllFreshOldDraft`、`Detail`、`Digests`、`OldDraft`、`CurrentError`、`CheckStatus`、`PreflightLine`、`BlockerLine`、`PreflightStatus`、`ReportRow`、`ReportsStatus`、`RecomputeResult`、`RecomputeDoneStatus`、`FailureLine`、`RecomputeFailedResult`/`RecomputeFailedStatus`、`IgnoreResult`/`IgnoreStatus`、`ViewOldStatus`/`ViewOldNoSelection`/`RecomputeUnconfirmed`/`IgnoreUnconfirmed`/`IgnoreMissingBy`。
- `StalePageViewModel.cs`（54 行）：`StaleCall<T>`（typed Value + 原 CoreResponse 信封）与 `StalePageViewModel`：Root / Check() / Preflight() / Show() / Recompute(bool confirm) / Ignore(string by, string note, bool confirm)。逐字转发同一 `DataStaleService` 的 5 个调用（参数与旧页一致），原样返回解析后的 typed view；VM 无缓存状态。
- 无额外请求边界文件：`DataStaleService` 的 5 个方法只收 string/bool 参数（无 JsonObject 入参），因此 Domain/Stale 全 5 文件零旧节点类型是真实的，不需要 payload 边界。

### 2) 页面接入（只改 `StalePage.xaml.cs`；272 → 195 行）

- 删除 `using System.Text.Json.Nodes;`、`JsonObject? _report` / `JsonArray? _rows`、`private static bool Truth(JsonNode?)`、`Icon(string)`、`Line(JsonObject)`、所有直接 `S(...)` / `Truth(...)` / `DeepClone()` / `as JsonObject/JsonArray` 读面；改为 `using NFStudio.App.Core.Domain.Stale;`、`List<StaleItemView>? _rows`、`FillReport(StaleReportView)`、`ShowDetail(StaleItemView)`、`SelectedItem()` 返回 `StaleItemView?`。
- 5 个操作 handler 仍先判 `_svc.Stale is not { } stale` → `ShowStaleServiceUnavailable()`（保留 `_svc.` 行为锚点与旧「数据陈旧服务未就绪：…」文案），成功后 `new StalePageViewModel(stale).Check()/Preflight()/Show()/Recompute(confirm)/Ignore(by, trimNote, confirm)`，按 `call.Value` 分支、失败走 `Err(call.Response)`。
- XAML 事件处理器名/签名、控件名与 XAML 未改：OnCheck / OnPreflight / OnShowReports / OnStaleSelected / OnStaleKeyDown / OnViewOld / OnRecompute / OnIgnore（OnBack 仍由 PageBack.g.cs 提供）。可见文本统一经 `StaleText.*`，控件赋值（SummaryText/PreflightText/DetailText/DigestText/OldDraftText/ResultText/StatusText/ErrorText/StaleList/BlockerList）与旧页一致。
- 旧行为分支保留：`FillReport` 按 Items 顺序建 `_rows` 与清单项下标对应（`SelectedItem` 仍按全角 ｜ 解析前缀 + 边界检查）；SetError 清空时 `ErrorState.Hide()`；空项显示 `AllFreshState.Show(PageStates.StaleAllFresh())` 与三条旧文案；preflight 的 `FillReport(report)` → `PreflightText` → 清空 BlockerList → 追加 object blockers；ShowReports 的 `_rows = null` / `ShowReportsEmpty()`/`HideReportsEmpty()` / 原始 Count 状态文案；Recompute 的 confirm 校验、成功 before→after/changed/path、失败 failed 行或 Err(response) 回退、整次回滚/状态文案；Ignore 的 confirm + by 必填校验、`already/by/acks` 文案；ShowDetail 的 current_error 分支；ViewOld 的未选错误与旧稿状态。
- 仅删除从未被读取的 `_report` 死字段（旧 FillReport 只赋值、全页无读取）。页面 XML 注释保留 V6-24 静态契约 token 锚点（stale_items / unknown_items / report_digest / recorded_digest / current_digest / recorded_dataset_digest / current_dataset_digest / can_deliver / 旧稿 / 不只颜色 / 读屏 / 回滚 / ignore / nf stale recompute --confirm）。

### 3) 测试与静态门

- `StaleViewTests.cs`（445 行，Run(Check)）：Check report 解析 + Summary/ItemLine/ListItem/ItemBlocker/Detail/Digests/OldDraft/CurrentError/CheckStatus/AllFresh 旧文案逐字断言；稀疏条目与非 object 条目跳过 + Items 顺序；Preflight（can_deliver false/true/字符串 true 严格 Truth、blockers 原始长度 3 vs object 行 2、非数组/non-object report/summary、嵌套报告）；Show（reports 原始长度含 junk、空数组、非数组/缺失 → null）；Recompute（成功/失败/failed 行/changed 原始长度/字符串 ok 不真/缺 report）；Ignore（成功/缺 report 或非 object → null/already/by/acks 原始长度）；StaleJson 的 NodeText（null/缺失/数字/布尔/数组/对象）、Read、Truth 严格 bool、Object、IsArray、ArrayCount、ObjectItems；非 object 结果与无 result → 5 个 parser 全 null；schema 不符 → null；空报告与 summary/preflight 非 object 默认空串；StalePageViewModel Root 转发、typed call 形状、5 个方法签名参数。
- `test_windows_stale_typed_view.py`（284 行，7 条静态门）：Domain 5 文件存在；页面零 JSON token（含 JsonDocument/JsonElement/JsonSerializer/.StructuredContent/PageUi.S(/["）；页面走 typed VM/parser/text 与 5 个 VM 调用、view 签名；Domain 无 UI、无旧节点类型、无 System.Text.Json.Nodes、JsonElement 紧凑文本/严格 Truth/数组语义/旧文案锚点；XAML 8 个事件 + 26 控件名 + 旧行为/旧文案 token + V6-24 锚点 + AutomationProperties；DataStaleService 契约未改；Core 测试接线覆盖。
- 既有门回归未改任何测试资产：`test_v6_24_contract.py` 7 passed；Windows 静态套件 72 passed（含新门、quality ratchet、csharp coverage、xaml wellformed、i18n lint、v6 pages、v6 page behaviors、ux_states、ux_design_gates、a05 cancellation）。

## 验证证据（本机实跑，2026-12-25）

```
# Core 单测（含 StaleViewTests.Run）
dotnet run --project app\windows\tests\NFStudio.App.Core.Tests\NFStudio.App.Core.Tests.csproj -c Release
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成：NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误（25.80s）

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# 实测全局计数：json_object 1315→1279、json_node 159→156、get_value_generic 238→236（含并发 Mapping agent 的 src 改动；最后复核仍 ok）

# 新静态门
python -X utf8 -m pytest app/tests/test_windows_stale_typed_view.py -q --tb=short -p no:cacheprovider
# 7 passed in 0.32s

# 相关 V6-24 gate（整文件）
python -X utf8 -m pytest app/tests/test_v6_24_contract.py -q --tb=short -p no:cacheprovider
# 7 passed in 1.41s

# Windows 静态门套件 + 新门
python -X utf8 -m pytest app/tests/test_windows_stale_typed_view.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_states.py app/tests/test_windows_ux_design_gates.py app/tests/test_windows_a05_cancellation.py -q --tb=short -p no:cacheprovider
# 72 passed in 9.10s

# 旧本地 Truth 语义实测（临时 net8 探针，不在仓库内）：JsonValue.TryGetValue<bool> 仅 JSON bool true 为真；"true"/"TRUE"/1 均 false
# 旧 PageUi.S 语义实测：bool/数字/数组/对象 GetValue<string>() 抛 InvalidOperationException → catch 走 ToJsonString()（true/42/[1,2]/{...}），字符串取原文，null/缺失 ""
```

## 设计偏差 / 说明

- **Truth 严格化**：StalePage 旧 `Truth` 是页面本地实现（与 PageUi.Truth 不同）——只有 JSON bool true 为真；经 net8 探针实测字符串 "true"/"TRUE"/数字 1 都不为真。`StaleJson.Truth` 按此实现并在测试中钉死；`CanDeliverTruth` / `Ok` 使用它，文本字段仍保留 `S(...)` 原文（如字符串 "true" 显示 "true" 但 Truth=false）。Impact 的 PageUi.Truth 兼容字符串，本页不沿用那一套。
- **错误文案迁往 StaleText**：旧页内联的全部展示/状态/校验文案（含三处 confirm/by 校验与 ViewOld 提示）统一由 `StaleText` 产出；页面仅保留结构代码与 V6-24 token 注释锚点。逐字断言在 StaleViewTests，静态门锁锚点；XAML 未改。
- **不使用 payload 边界文件**：DataStaleService 只接收 string/bool 参数，无需 JsonObject 请求边界（对比 Impact 有 Save/Apply 的 JsonObject 入参）。因此 Domain/Stale 5 文件零旧节点类型，不存在 6 处 JsonObject 保留。
- **原始数组长度语义保留**：blockers/changed/acks/reports 的展示计数用 `ArrayCount`（原始数组长度，含非 object 杂项）；清单/行只列 object 条目（复刻旧 `continue`）。
- **嵌套 report 不再校验 schema**：与旧页 `pf["report"] is JsonObject rep` / `op["report"] is JsonObject rep` 一致，只看是否 object。
- **页面不含 `_report` 死字段**：旧页仅赋值从未读取，已随 JSON 字段一并删除。
- **未跑**：WinUI 交互式 UI smoke / 屏幕阅读器实测（本环境仅静态契约 + x64 构建 + Core 单测 + pytest 静态门）；Git 未 commit（按任务约束）。
- 工作区存在并发 agent 改动：`app/windows/tests/NFStudio.App.Core.Tests/Program.cs` 中另有 MappingPage 的 3 行接线、`Domain/Mapping/**` 等（非本任务，未触碰）；`GATES.json`/`SELF_AUDIT.json` 的并发改动亦未触碰。

## 剩余 / 遗留

- 无本任务功能遗留。`DataStaleService.cs` 未改（其内部仍用旧的 JSON 节点做协议读写，属后续可由服务自身 typed 化的范围，不在本任务可改面）。
- 未跑项见上；未 commit。
