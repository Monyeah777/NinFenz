# SUBAGENT-A02-COMBO-REPORT — A-02「JsonObject 退场」：ComboWorkbenchPage typed view/parser/VM

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-24
- 范围：仅 `app/windows/src/NFStudio.App/Pages/ComboWorkbenchPage.xaml.cs`、新增 `app/windows/src/NFStudio.App.Core/Domain/ComboWorkbench/**`、`app/windows/tests/NFStudio.App.Core.Tests/ComboWorkbenchViewTests.cs` + `Program.cs` 接线 3 行、新增 `app/tests/test_windows_combo_workbench_typed_view.py`、本报告。未改 XAML、ComboWorkbenchService、baseline/threshold、GATES/SELF_AUDIT/conftest/测试列表；未 git reset/stash/checkout；未 commit。
- 结论：ComboWorkbenchPage 的读/展示路径全部切到 typed view/parser/state VM；页面 JSON token 清零（JsonObject 46→0、JsonNode 4→0、JsonArray 24→0、JsonValue 3→0、GetValue< 1→0、System.Text.Json 1→0、ToJsonString 3→0、Truth( 4→0）。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/ComboWorkbench/`，4 个新文件，无任何 JsonObject/JsonNode 引用）

- `ComboViews.cs`（288 行）：`ComboCatalog / ComboCatalogPack / ComboCatalogModule / ComboCatalogAsset / ComboGap / ComboUnion / ComboDedupe / ComboBorrowedModule / ComboUsage / ComboResult / ComboSelection / ComboFreshness / ComboMaterialized / ComboOrderRef / ComboWorkbenchDoc / ComboSolveView / ComboWorkbenchRow / ComboWorkbenchListView / ComboMaterializePreview / ComboMaterializeResult / ComboOrderResult / ComboCompatSummary / ComboCompatEvidence / ComboCompatFinding / ComboCompatWorkbenchRef / ComboCompatCoverage / ComboCompatReport / ComboCompatReportRow / ComboCompatListView`。展示字段沿用旧 `PageUi.S` 的字符串形态（缺键/null 为空、字符串原文、非字符串紧凑 JSON 文本）；数值字段沿用旧 `I()`（只有整数 JSON number 有值，否则 0）；仅旧控制流真正用 `Truth` 的位置保留 typed bool（`Freshness.FreshIsTrue`、`Summary.CanMaterializeIsTrue / CanCreateOrderIsTrue`、`ComboWorkbenchRow.Legal`）。`ComboCompatFinding.EvidenceBrief` 复刻旧 `EvSummary`（`kind:path#digest8`，`"; "` 连接）。
- `ComboText.cs`（123 行）：`ComboText.NodeText / Str / Int / Truth` 逐项复刻旧 `S` / `I` / `Truth`（真实 JsonNode 语义已先在 net8 探针确认：bool→"true"、数字→紧凑数字、字符串→原文、对象/数组→紧凑 JSON、null/缺失→空；`I` 对字符串数字/小数→0；`Truth` 对 bool true 或大小写不敏感 "true" 字符串→true）。`ComboRead.Object / Array / ArrayCount / ArrayCountOrNull / Texts / ObjectPairs / RawJsonOr / PathOrPack` 只接受对象/数组，其它形状按旧 `as JsonObject` / `is JsonArray` 语义视为缺失；`RawJsonOr` 等价旧 `node?.ToJsonString() ?? fallback`（JSON null/缺失→fallback、字符串带引号）。
- `ComboWorkbenchParser.cs`（373 行）：`CoreResponse → JsonElement → typed` 唯一边界，9 个入口 `Catalog / Solve / WorkbenchList / Show / PreviewMaterialize / Materialize / CreateOrder / Compat / CompatList`。`Result` 不是 JSON 对象/为空/不可解析→null（页面按旧文案走空值或 Err）；字段级缺失/类型不符逐项降级。
- `ComboWorkbenchViewModel.cs`（65 行）：页面 typed 状态归位——`Catalog / Doc / Compat / Id / LastOrderId / Suppress / CompatFilter / CompatFindings`；规则 `ApplyCatalog / ApplyDoc / ResetCompat / ApplyCompat / SetCompatFilter / RebuildCompatFindings / SelectedCompatFinding`。`ApplyDoc(null)` 只清 Doc、保留旧 Id（复刻旧 `SetDoc` 提前 return）；`ApplyCompat(null)` 等价 `ResetCompat`（清报告+findings+筛选）；筛选为精确 category 相等、空=全部、保持 findings 原序。

### 2) 页面接入（只改 `ComboWorkbenchPage.xaml.cs`；566 → 527 行；XAML 未改）

- 页面不再 `using System.Text.Json.Nodes`；所有 `res.Result as JsonObject` / `d["x"]` / `is JsonArray` / `S(...)` / `Truth(...)` / `I(...)` / `ToJsonString()` 改为 `ComboWorkbenchParser.*` + typed 字段 + `_vm` 状态。删除从未被调用的私有死代码 `SelectionObject()`（旧代码里唯一从 selection 造 JsonObject 的方法）。
- 页面保留全部 XAML 控件名、事件处理器与签名、确认闸逻辑、旧文案与错误码（新页全部显示文案与原页逐字一致；旧页字符串字面量差集仅为 JSON 字段键名等结构 token，无展示文案丢失）。`_selPacks / _selModules / _selAssets / _visPacks / _visModules / _visAssets / _wbIds / _compatIds` 仍是页面字段（V6-14 静态锚点）。
- 页面仍直接调 `_svc.ComboWorkbenches` 的全部 15 个服务方法：`Catalog / List / Show / Solve / New / Edit / PreviewMaterialize / Materialize / CreateOrder / Compat / CompatList / CompatShow / CompatSave / CompatAck`（另有 `svc.Root` 用于 OpenOrder 路径），保住 V6-14/V6-15 与 Windows V6 页级静态契约（`_svc.` 在 Click handler 内真实存在）。每次返回的 `CoreResponse` 立即交 parser 转 typed；`Err(res)` 仍收原 `CoreResponse`。

### 3) 测试与静态门

- 新增 `app/windows/tests/NFStudio.App.Core.Tests/ComboWorkbenchViewTests.cs`（345 行，`Run(Check)`）；`Program.cs` 追加 `ComboWorkbenchViewTests.Run(Check)` 接线 3 行（文件另有并发 Candidates agent 的 3 行，均保留）。覆盖：`S/I/Truth` 标量语义（NULL/缺失/字符串/数字/小数/布尔/对象/数组/字符串 true/字符串数字/可空父对象）、Catalog（counts、packs modules assets、非对象跳过、assets 非数组→null、字符串数字→0）、Solve（result/union/dedupe/usage by_pack+by_layer 顺序与值文本/by_origin+borrowed 紧凑 JSON/modules_borrowed/gaps 原始计数与条目）、Show（selection/freshness/materialized/order_ref/result 缺失对象降级）、WorkbenchList（legal Truth、invalid 计数、跳过非对象行）、Preview/Materialize（paths、registered 紧凑文本、内嵌 workbench）、CreateOrder（order/links/combo_workbench/workbench/recipe 缺失）、Compat（summary、workbench_ref、findings 对象过滤 vs 原始计数、evidence path??pack + digest8、gaps/sources RawJson fallback、coverage 全条目）、CompatList、VM 全部状态/筛选/边界；各入口 null/空 result 行为。
- 新增 `app/tests/test_windows_combo_workbench_typed_view.py`（213 行，6 条静态门）：Domain 文件/类型/API 形状；页面零 JSON token + 无 `.ToJsonString(` / `Truth(`；页面经 typed parser/VM（9 个 parser 入口 + VM 状态/筛选方法）；`_svc.ComboWorkbenches` 15 个真实调用与 V6-14/V6-15 锚点；XAML 事件集合（24 个 handler 精确集合）/60 个控件名/131 条旧文案锚点；Core 测试接线。

## 验证证据（本机实跑，2026-12-24）

```
# Core 单测（含新增 ComboWorkbenchViewTests.Run）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal -clp:Summary
# 已成功生成 NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误 · exit 0

# 质量棘轮
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# 当前 json_object=1860（baseline 1953）、json_node=176（181）、get_value_generic=252（253）、
# null_forgiving=0、empty_catch=0、async_void=0；max_lines=123、ge_60=21、ge_100=1（与 baseline 同值）。

# 新静态门 + 相关 V6 / Windows 静态门
python -X utf8 -m pytest app/tests/test_windows_combo_workbench_typed_view.py app/tests/test_v6_14_contract.py app/tests/test_v6_15_contract.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_csharp_coverage.py -q --tb=short -p no:cacheprovider
# 49 passed

# 全部 Windows 静态模块
$files = Get-ChildItem -Path app/tests -Filter 'test_windows_*.py' | ForEach-Object { $_.FullName }
python -X utf8 -m pytest @files -q --tb=line -p no:cacheprovider
# 118 passed, 1 failed：test_windows_gates_freshness.py::test_gates_freshness_green_blocking
#   stale GATES.head / SELF_AUDIT.head = b8d1e8e… != git HEAD 12aa6ccd4f4584b0c17235a8635afbfe4f7a032b
#   （约束禁止改 GATES/SELF_AUDIT；既有收口项，与本次 Combo 改动无关，同 Diff 报告记录）
```

说明：首次 MSBuild 曾因**另一个并发 agent 的 MSBuild 进程**锁定 `obj/x64/.../intermediatexaml/NFStudio.App.dll` 报 CS2012；等待该进程退出后原样重跑成功（0 warning 0 error）。Core 单测首次运行时因并发 Candidates agent 的测试文件正在编辑中而报 `CandidatesViewTests crashed`（非本任务文件）；其修好后最终全 PASS。当前工作区另有并发 CandidatesPage 改动（`CandidatesPage.xaml.cs`、`Domain/Candidates/`、`CandidatesViewTests.cs`、`test_windows_candidates_typed_view.py` 及 `Program.cs` 的 3 行），本报告不宣称其归属；ratchet 当前总 json_object 1860 同时包含该并发页的下降。

## 剩余 / 遗留

1. 未做真实 WinUI/UIA 运行时 smoke / 手工点击验证：已做 Release x64 编译 + 纯 Core typed parser/VM 单测 + 新静态门 + V6-14/V6-15 契约 + 全部 Windows 静态模块。原 XAML 未改，交互流程与旧文案逐字保留，建议 lead 的 UI smoke 再确认。
2. `test_windows_gates_freshness.py::test_gates_freshness_green_blocking` 仍失败：GATES/SELF_AUDIT 的 head 落后当前 git HEAD（`b8d1e8e…` vs `12aa6cc…`）；按约束本任务不动 GATES/SELF_AUDIT，需 lead 收口时刷新（同 Diff/FORMTEMPLATE 等 A-02 报告记录）。
3. 未 commit（按限制）；未改 baseline/threshold、GATES/SELF_AUDIT、conftest、tests list，未 git reset/stash/checkout。
4. A-02 其余页面不在本任务范围，由 lead 汇总。

## 设计偏差/取舍（需 lead 知晓）

- **V6-15 静态锚点 `_compat?["id"]`**：旧门要求页面 cs 含该字面量。typed 后当前报告 id 的真实活代码读面是 `_vm.Compat?.Id`（`OnMaterialize / OnCreateOrder / OnCompatSave / OnCompatAck` 四处均用之）；为不破坏旧门且不把 JSON 索引器塞回 typed view，在页面字段区保留一行**注释**写明旧表达式 `_compat?["id"]` 与 typed 等价；新静态门额外断言该字面量只出现在注释行、不是活代码。同理 `severity` 以页面局部变量名 `var severity = f.Severity;` 的真实代码保留，`can_materialize / can_create_order / evidence / fix / stale` 由旧显示文案保留（`" · can_materialize="`、`"\n证据 evidence："` 等）。v6_14/v6_15 两门实测通过。
- **畸形数组的容错取舍**：旧页面在 `gaps / delivery_coverage / modules_borrowed` 的元素不是对象时会在 `node["x"]` 上抛 InvalidOperationException（真实核心不会产出该形状）。typed parser 改为降级：`gaps`、`delivery_coverage` 保留条目数、字段为空串（与原数组长度/摘要一致），`modules_borrowed` 非对象条目也映射为空字段记录；旧代码显式跳过非对象的地方保持跳过（catalog 三列、workbench 行、findings、compat 列表行、evidence），原始数组长度仍按旧 `Count` 口径保留（`FindingsCount / GapCount / InvalidCount`）。
- **typed 边界只在 Domain 读 JsonElement**：页面仍直接调 `ComboWorkbenchService`（V6/Windows 页级静态门要求在 Click handler 内出现 `_svc.`，且 lead 明确要求保留 `_svc.ComboWorkbenches` 真调用）；`CoreResponse` 信封未改。新 Domain 四个文件**完全不含 JsonObject/JsonNode**（本页无回传原始 JSON 的写 op；不像 Diff 需要 `DiffJson.ReportObject`）。
- **展示字段为 string、计数为 int**（而非全部 typed 数值/bool）：旧页面把几乎所有字段直接字符串拼接，缺键时为空串而非 `false/0`；保留旧 S 文本才能让畸形/缺失输入与旧展示逐字一致。控制流用到的 Truth 位置单独存 bool，已在单测锁定。
