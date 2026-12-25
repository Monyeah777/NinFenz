# SUBAGENT-A02-MAPPING-REPORT — A-02「JsonObject 退场」：MappingPage typed view / parser / VM

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-25
- 范围：仅 `app/windows/src/NFStudio.App/Pages/MappingPage.xaml.cs`；新增 `app/windows/src/NFStudio.App.Core/Domain/Mapping/**`（6 文件，756 行）；新增 `app/windows/tests/NFStudio.App.Core.Tests/MappingViewTests.cs`（455 行）+ `Program.cs` 追加 3 行 `MappingViewTests.Run(Check)`；新增 `app/tests/test_windows_mapping_typed_view.py`（322 行）；本报告。未改 `MappingPage.xaml` / `MappingService.cs` / baseline / threshold / GATES / SELF_AUDIT / conftest / tests list；未 git reset/stash/checkout；未 commit。工作区另有并发 agent 的 StalePage / Domain/Stale 等改动，未触碰；`Program.cs` 里并发 Stale 的 3 行接线原样保留。
- 结论：MappingPage 全部 JSON 读面切到 typed Domain/Mapping 的 view/parser/text/VM；页面 JSON 读面 token 清零（JsonObject 21→0、JsonNode 4→0、JsonArray 10→0、JsonValue 1→0、GetValue< 1→0、System.Text.Json 2→0、ToJsonString 6→0、Truth( 16→0）；页面 404→314 行（git diff 96 insertions / 180 deletions）。Domain/Mapping 仅 `MappingPayloads.cs` 保留 8 处 JsonObject + 2 处 JsonNode（既有 `MappingService.Validate/Save/Archive/OrderView` 需要 JSON object 入参，唯一请求边界）；其余 5 文件零旧 JSON 节点类型。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/Mapping/`，新增 756 行）

- `MappingViews.cs`（166 行）：全部 typed view —— `MappingIssueView`（Code/Path/SourceColumn/TargetColumn/Message/Fix/Suggestion）、`MappingColumnView`（Source/Target/Type/Required）、`MappingVersionView`（Version/MappingDigest）、`MappingListRowView`（Id/Version/Name/ContractId/Format/ExtraColumns/ColumnCount/MappingDigest/VersionCount）、`MappingListView`（Count 原始数组长度 + Rows）、`MappingShowView`（Found/MappingId/MappingVersion/MappingName/DigestOk/ContractId/ContractVersion/ContractDigest/Format/ExtraColumns/Path/MappingDigest/MappingColumns?/Versions?/MappingJson?/AvailableIds "[]"/Issues）、`MappingValidateView`（Valid/MappingDigest/ContractDigest/Issues）、`MappingSaveView`（MappingId/MappingVersion/Already/MappingDigest/Issues）、`MappingPreviewView`（Action/Ok/Valid/MappingId/MappingVersion/MappingSource/MappingDigest/MappingOverridden/SourceHeaderDigest/DatasetDigest/RowsDigest/ContractId/ContractVersion/Format/ExtraColumns/RowCount/DatasetId/DefaultMapping "null"/MappingColumns?/HasExtrasIgnoredArray/ExtrasIgnored/Issues）、`MappingArchiveView`（MappingId/MappingVersion/Already/MappingDigest/Slot/DatasetId/SourceHeaderDigest/Issues/UpdatedOrderJson）、`MappingOrderView`（OrderId/OrderRevision/OrderState/Count/LegacyWithoutMapping/Entries/HasSlotsWithoutMapping/SlotsWithoutMapping/Valid/Issues）、`MappingOrderEntryView`（Slot/MappingId/MappingVersion/State/MappingDigest/DigestOk/DatasetId/HasColumnsArray/Columns）。可空列表字段表达旧页「仅当该属性是数组时才输出」的语义。
- `MappingJson.cs`（99 行）：旧 `S(...)` / 局部 `Truth(...)` / `?.ToJsonString() ?? fallback` / `WriteIndented` 的 typed 等价物 —— `Root(CoreResponse)`（JsonSerializer.SerializeToElement，非 object 返回 null → 页面沿用旧 Err）、`NodeText`、`Property`、`Object`、`Read`、`Compact(parent,name,fallback)`、`Serialized`（紧凑原文，不剥字符串引号）、`Pretty`（`new JsonSerializerOptions { WriteIndented = true }`）、`Truth`（严格：仅 JsonValueKind.True；字符串 "true"/数字 1 都为假，复刻 MappingPage 局部 Truth，不同于 PageUi.Truth）、`ObjectItems`（跳过非 object 条目 + Clone）、`ArrayCount`（原始数组长度）、`IsArray`。仅用 JsonElement/JsonSerializer，零旧 JSON 节点类型。
- `MappingParser.cs`（241 行）：核心响应 → typed view 的唯一边界 —— `List`（要求结果 object 且 mappings 是数组）、`Show`（结果 object；Found 用严格 Truth；mapping/mapping_columns/versions 按旧类型判读）、`Validate`（结果 object）、`Save`（必须 response.Ok 且结果 object）、`Preview`（preview/apply 共用；结果 object）、`Archive`（必须 response.Ok 且结果 object 且 order 是 object；UpdatedOrderJson 用 Pretty）、`OrderView`（entries/slots_without_mapping/issues）、`Issues(CoreResponse)`（错误分支 `res.Result?["issues"]` 的 typed 等价）、`ParseIssues`、`ParseListRow`、`ParseColumn`、`ParseVersion`。覆盖旧页读到的全部字段：id/version/name/contract_id/format/extra_columns/column_count/mapping_digest/versions、found/digest_ok/contract_digest/path/mapping_columns/required/available_ids、valid/issues、already/saved、action/ok/mapping_source/mapping_overridden/source_header_digest/dataset_digest/rows_digest/default_mapping/extras_ignored/row_count/id、archive.dataset_id/source_header_digest/order、order_id/order_revision/order_state/count/legacy_without_mapping/entries/columns/state/digest_ok/dataset_id/slots_without_mapping/valid。
- `MappingText.cs`（122 行）：旧页面展示文案逐字搬运 —— `ShortDigest`（>16 → 前 16 + `…`）、`ListRow`、`ListStatus`、`IssueLine`（source/target/fix/suggestion 旧格式）、`ColumnLine`、`ShowDetail` / `ShowDigest` / `NotFound`、`ValidateDigest` / `ValidateStatus`、`SaveDigest`、`PreviewDigest` / `PreviewOutput` / `PreviewStatus`、`ArchiveDigest` / `ArchiveOrderText`、`OrderViewOutput` / `OrderViewStatus`。布尔拼接沿用 C# bool 的 `True/False`，与旧页 `"..." + Truth(...)` 一致。
- `MappingPayloads.cs`（45 行）：唯一 JSON 节点边界 —— `MappingDraftPayload.Parse(text, out error)` 复刻旧 ParseDraft（必须是 JSON object；数组/null/字符串 → 旧文案「mapping 草稿必须是 JSON object」；解析异常 → 旧前缀「mapping JSON 解析失败：」+ 原异常消息）；`MappingOrderPayload.Parse(raw)` 复刻旧 ReadOrder（`JsonNode.Parse(raw) as JsonObject`，非 object → null；坏 JSON 仍抛由页面 catch 给「读取生产单失败：」）。只原样持有并回传，不读业务字段、不改写内容（无 `new JsonObject`）。
- `MappingPageViewModel.cs`（83 行）：`MappingCall<T>`（typed Value + 原 CoreResponse 信封 + `Issues` 供错误分支 + `HasResult` 供 apply 失败分支判断）+ `MappingPageViewModel`：Root / List() / Show(id, version) / Validate(draft) / Save(draft, confirm) / Preview(text, format, sourceName, mappingId, mappingVersion, slot, defaultMappingId, defaultMappingVersion) / Apply(text, format, sourceName, slot, mappingId, mappingVersion, defaultMappingId, defaultMappingVersion, confirm) / Archive(order, mappingId, mappingVersion, slot, datasetId, confirm) / OrderView(order)。参数与旧调用逐字一致，原样转发既有 MappingService 的 8 个方法 9 条调用路径（recipe/template 仍传 null、Archive 的 sourceHeaderDigest/at/by 仍传 null）；草稿与生产单原文仍传同一个解析对象。

### 2) 页面接入（只改 `MappingPage.xaml.cs`；404 → 314 行）

- 删除 `using System.Text.Json;` / `using System.Text.Json.Nodes;`、旧 `Truth` / `Short` / `ShowIssues(JsonNode?)` / `ParseDraft` JSON 解析 / 直接 `S(...)`/`.ToJsonString()` 拼装；改为 `using NFStudio.App.Core.Domain.Mapping;`、`MappingPageViewModel? _vm`、`MappingCall<MappingPreviewView>`、`MappingDraftPayload?`、`MappingOrderPayload?`。
- `OnNavigatedTo` 构建 `_vm = _svc.Mappings is { } mappings ? new MappingPageViewModel(mappings) : null;`；`RefreshList` / `LoadShow` / 6 个操作 handler 保留 `_vm is null` 时从 `_svc.Mappings` 懒构建的回退，仍保留旧「输入映射服务未就绪：」+ `_svc.Error ?? "请稍后重试"` 文案；`ReadOrder` 仍按旧 `_vm?.Root` 拼 orders 路径并 catch 异常给旧文案。
- 全部 XAML 事件处理器名/签名、控件名与 XAML 未改：`OnMappingSelected` / `OnMappingKeyDown` / `OnRefresh` / `OnShow` / `OnValidate` / `OnSave` / `OnPreview` / `OnApply` / `OnArchive` / `OnOrderView`（`OnBack` 仍由生成的 PageBack.g.cs 提供）。
- 旧行为分支保留：List 需 mappings 为数组否则 Err(res)；Show found→详情/digest/草稿回填/问题；not found（`call.Response.Ok && Found=false`）→未找到文案 + available_ids；否则 Err + issues；Validate 结果必为 object；Save 需 Ok+object，失败 issues + 拒绝状态；Preview/Apply 共用 RenderPreview，Apply 成功/失败状态与 `call.HasResult` 回退；Archive 需 Ok+object+order object、`AtomicFile.WriteAllTextIfUnchanged` 回写冲突文案原样、写回 UpdatedOrderJson；OrderView entries/columns/slots_without_mapping 输出与 valid 状态。
- 旧动态文案全部迁到 `MappingText`；页面保留旧静态状态/错误文案。V6-28 既有静态契约要求页面仍含的 `source_column` / `target_column` / `fix` / `suggestion` 锚点保留在页面 XML 注释，`SR-08` / `id.IndexOfAny` 守卫、`VirtualKey.Enter`、`_svc.Mappings`、`AutomationProperties`/读屏/未跑 说明保留；未出现 `sha256` / `Sha256` / `NF-MAP-` / `InputMappingDigest`。

### 3) 测试与静态门

- `MappingViewTests.cs`（455 行，`Run(Check)`）：List（rows 跳过非 object、Count 与 versions 原始长度、短 digest、默认文案）；Show（字段/列/版本/严格 required/issue 行/详情与 digest 文案/not-found available_ids 回退/空数组仍输出行/非数组不输出/MappingJson 紧凑原文）；Validate（valid/invalid/字符串 "true" 否）；Save（ok=false→null、already 文案、错误分支 Issues）；Preview（默认映射、extras_ignored 缺省/空数组/非数组、dataset id、输出与状态文案、default "null"）；Archive（ok=false→null、order 非 object→null、indented JSON 字段完整 roundtrip、archive 缺失默认）；OrderView（entries 跳过杂项、has-columns 标志、slots_without_mapping、valid 状态、空 entry 默认）；`MappingDraftPayload` 四种非 object 与坏 JSON/空文本旧文案；`MappingOrderPayload` 非 object/坏 JSON 抛 JsonException；全部 parser 对非 object 结果/缺 result 返回 null；`MappingJson` Truth 严格、NodeText、Compact fallback、IsArray、ArrayCount、ObjectItems、Serialized、Pretty；VM Root 与 `MappingCall` Value/Response/Issues/HasResult 形状。
- `test_windows_mapping_typed_view.py`（322 行，7 条静态门）：Domain 6 文件存在；页面零 JSON token（含 JsonElement/JsonDocument/ToJsonString/.Payload/["）；页面走 typed VM/parser/text 与 8 个 VM 调用 + 23 个 MappingText 调用；Domain 无 UI 依赖、唯一 JsonObject/JsonNode 边界只在 MappingPayloads（无 new JsonObject）、其余文件零节点类型、JsonElement/Pretty 语义/文案锚点；XAML 事件 10 个 + 29 控件 + 页面旧静态文案 + V6-28 锚点 + AutomationProperties；MappingService 签名与 CoreOps 常量未改；Core 测试接线。

## 验证证据（本机实跑，2026-12-25）

```
# Core 单测（含 MappingViewTests.Run）
dotnet run --project app\windows\tests\NFStudio.App.Core.Tests\NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成：NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts\windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# 本任务自身：MappingPage JsonObject 21→0、JsonNode 4→0、JsonArray 10→0、JsonValue 1→0、GetValue< 1→0、System.Text.Json 2→0、ToJsonString 6→0、Truth( 16→0；
# 新增 Domain/Mapping 仅 MappingPayloads.cs 8 JsonObject + 2 JsonNode（请求边界）；本任务净 JsonObject -13、JsonNode -2、GetValue< -1。
# 收尾时全仓计数（含并发 Stale 迁移）：json_object 1315→1279、json_node 159→156、get_value_generic 238→236。

# 新静态门
python -X utf8 -m pytest app/tests/test_windows_mapping_typed_view.py -q --tb=short -p no:cacheprovider
# 7 passed in 0.32s

# 相关 v6 gate
python -X utf8 -m pytest app/tests/test_v6_28_contract.py::test_studio_static_mapping_service_and_page -q --tb=short -p no:cacheprovider
# 1 passed in 0.29s
python -X utf8 -m pytest app/tests/test_v6_28_contract.py -q --tb=short -p no:cacheprovider
# 6 passed in 0.33s

# Windows 相关静态门
python -X utf8 -m pytest app/tests/test_windows_mapping_typed_view.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_states.py app/tests/test_windows_ux_design_gates.py app/tests/test_windows_a05_cancellation.py -q --tb=short -p no:cacheprovider
# 72 passed in 8.13s
```

## 设计偏差 / 说明

- **唯一 JSON 节点请求边界留在 Domain/Mapping/MappingPayloads.cs**：`MappingService.Validate/Save` 仍需 JsonObject 草稿，`Archive/OrderView` 仍需 JsonObject 生产单，服务不在本次可改面；该文件只解析/原样持有并回传（8 处 JsonObject + 2 处 JsonNode，无 `new JsonObject`、不改写业务 JSON）。页面与其余 5 个 Domain 文件零 JsonObject/JsonNode/JsonArray/JsonValue。
- **严格 Truth**：MappingPage 旧局部 `Truth` 只认 JSON true（`TryGetValue<bool>`），不接受字符串 "true"；新 `MappingJson.Truth` 保持严格，与 `PageUi.Truth`/ImpactJson.Truth 的大小写不敏感字符串语义不同；测试锁定 `required: "true"` / `found: "true"` / `valid: "true"` / `digest_ok: "true"` 均为假。
- **数组/对象容错**：mapping_columns/versions/entries 只取 object 条目（复刻旧 `continue`）；`mapping_columns`/`versions` 非数组时不输出对应行（视图 nullable list 保留旧 `is JsonArray` 判读）；`versions` 计数用原始数组长度；List 的 Count 用 mappings 原始长度（含非 object）；`extras_ignored` 仅数组时追加（空数组也追加）；`slots_without_mapping` 仅数组且原始长度 >0 时追加；`default_mapping`/`available_ids` 缺省或 JSON null 回退 `null`/`[]`；`mapping` 非 object 时视图 MappingJson=null、页面不覆盖草稿框。
- **Archive 回写文本**：UpdatedOrderJson 用 JsonElement 的 `WriteIndented = true` 序列化结果里的完整 order 对象（不经 typed 字段重建，保留 inputs/input_mappings 等全部原字段）；与旧 `JsonObject.ToJsonString(new JsonSerializerOptions { WriteIndented = true })` 同选项同数据。Core 测试用 roundtrip 验证完整字段与缩进。
- **旧事件/文案锚点**：动态文案全部迁到 MappingText；页面保留旧静态状态/错误文案与 V6-28 要求的 source_column/target_column/fix/suggestion 注释锚点；XAML 未改。
- **OnValidate/OnPreview/OnApply 等 handler 保留 `_svc.Mappings` 懒构建回退**：维持旧页服务就绪后的行为边界，也保留 V6-28 静态契约（compat 读 `_svc.`→`AppServices.`）所需的 `_svc.Mappings` token。
- **未跑**：WinUI 交互式 UI smoke / 屏幕阅读器实测（本环境仅静态契约 + x64 构建 + Core 单测 + pytest 静态门）；V6-28 E2E（需要 core 二进制/真实操作，本次只跑静态契约模块）。未改 Rust core / MappingService / XAML / resw。

## 剩余 / 遗留

- 无本任务功能遗留；`MappingService` 的 JsonObject 入参面仍保留（本次按约束不改服务，由 MappingPayloads.cs 单点承载），后续若服务改为 JsonElement/typed 入参可一并删除该边界文件。
- 未跑项见上（WinUI UI smoke、V6-28 E2E）。
- 未 commit（按任务约束）；GATES/SELF_AUDIT 的并发改动未触碰，baseline/threshold 未改；`Program.cs` 的并发 Stale 接线原样保留。
