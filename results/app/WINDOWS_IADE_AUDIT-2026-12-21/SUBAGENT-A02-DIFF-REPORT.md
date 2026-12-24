# SUBAGENT-A02-DIFF-REPORT — A-02「JsonObject 退场」：DiffPage typed view model/parser

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-24
- 范围：仅 `app/windows/src/NFStudio.App/Pages/DiffPage.xaml.cs`、新增 `NFStudio.App.Core/Domain/Diff/**`、`NFStudio.App.Core.Tests/DiffViewTests.cs` + `Program.cs` 接线 3 行、新增 `app/tests/test_windows_diff_typed_view.py`、本报告。未改 XAML、DiffService、baseline/threshold、GATES/SELF_AUDIT/conftest/测试列表；未 git reset/stash/checkout；未 commit。
- 结论：DiffPage 读/展示路径全部切到 typed view/parser/state VM；页面 JSON token 清零。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/Diff/`）

- `DiffViews.cs`（290 行）：全部读面的 typed record —— `DiffSourceRef / DiffSide / DiffLine / DiffHunk / DiffLineStats / DiffLineDiff / DiffChange / DiffSummary / DiffInputSide / DiffInputs / DiffAlign / DiffReport / DiffInvalidFile / DiffReportRow / DiffReportListView / DiffIssue / DiffVerifyInput / DiffVerifyView / DiffSaveView / DiffChosen / DiffAcceptView / DiffAcceptPointer / DiffAcceptCurrent / DiffAcceptRow / DiffAcceptanceListView / DiffSourceSummary / DiffSourceItem / DiffSourceView`。展示字段保留旧 `PageUi.S` 的字符串形态（缺键/null 为空、非字符串值取紧凑 JSON 文本），`SourceRefsBrief` 复刻旧 `RefsBrief` 的 `kind:ref @ path locator` + `" | "` 连接。
- `DiffText.cs`（49 行）：`DiffText.NodeText / Str` 等价旧 `S`；`DiffRead.Object / Array / ArrayCount` 只接受对象/数组，其它形状按旧 `as JsonObject` / `is JsonArray` 语义视为缺失。
- `DiffViewParser.cs`（169 行）+ `DiffResultParser.cs`（222 行）：`Report / ReportList / Verify / Save / Accept / AcceptanceList / Source` 的 `CoreResponse` → typed 唯一边界。缺键/null/非对象/非数组/数组内非对象项逐项复刻旧读取路径；结果不是 JSON 对象或不可解析返回 null，由页面走旧 `Err(res)`。
- `DiffPageViewModel.cs`（38 行）：typed 状态 `CurrentReport / Changes`；`ApplyReport / Reset` 复刻旧 `ShowReport / ClearDisplay` 的状态切换；`CurrentReportId(typedId)` 复刻旧 `CurrentReportId`；`ResolveChangeId(typedChangeId)` 复刻旧 `OnSource` 的「输入框 trim 优先，否则仅 changes[0] 为对象时取其 id」。
- `DiffJson.cs`（15 行）：typed `DiffReport` → diff-save 的 `JsonObject`。`DiffReport.RawJson` 保留核心返回原文，`ReportObject` 用 `JsonNode.Parse` 原样回传，不重排/不丢失未展示字段（`future_field`、完整 line_diff 等），核心 digest 校验不变。这是 Domain 中唯一接触 JSON 节点类型的文件（4 个 `JsonObject` token + 1 个 `JsonNode` token）。

### 2) 页面接入（只改 `DiffPage.xaml.cs`；412 → 358 行；XAML 未改）

- 页面 token 实测：`JsonObject` 50→0、`JsonNode` 1→0、`JsonArray` 15→0、`JsonValue` 0、`GetValue<` 0、`System.Text.Json` 1→0；无 `.ToJsonString(` / `Truth(`。
- 页面保留 `_svc.Diff.Build / Show / Verify / List / Save / Accept / ListAcceptances / Source` 8 个真实调用（V6-43 的 `AppServices.Diff.*` 静态契约经 conftest 兼容读取 `_svc.`→`AppServices.` 继续成立），每次返回的 `CoreResponse` 交给 `DiffViewParser` 转 typed；`OnSaveReport` 经 `DiffJson.ReportObject(_vm.CurrentReport)` 回传。
- 全部 XAML 控件名、事件处理器与签名、旧文案/错误码/状态文案保持在页面；`StateTag`、`CurrentReportId`、保存/接受确认闸逻辑不变。页面只持有 `_vm` typed 状态。
- 旧页面全部字符串字面量（正则提取）在新页面 + Domain/Diff 中逐字存在（缺失 0）；仅去掉 `using System.Text.Json.Nodes;`。

### 3) 测试与静态门

- 新增 `app/windows/tests/NFStudio.App.Core.Tests/DiffViewTests.cs`（`DiffViewTests.Run(Check)`，`Program.cs` 追加 1 条调用）：覆盖完整报告（summary/inputs/align/changes/before/after/source_refs/line_diff/stats/hunks/lines）、S 标量语义（number/bool/null/string/object/缺失）、数组/对象形状（空/非数组/非对象元素/首元素非对象）、ReportList+Invalid、Verify、Save、Accept、AcceptanceList（current/pointer/chosen/坏形状）、Source、`DiffJson.ReportObject` 与 `JsonNode.DeepEquals` 原样往返（含未建模字段）、`DiffPageViewModel` 状态与 id 规则。
- 新增 `app/tests/test_windows_diff_typed_view.py`（6 条静态门）：Domain 文件/API 形状；页面零 JSON token；页面全部走 typed parser/VM/`DiffJson`；8 个 `_svc.Diff.*` 调用与 V6-43 token 保留；XAML 事件集合/控件名/约 80 条旧文案锚点保留；Core 测试接线。

## 验证证据（本机实跑，2026-12-24）

```
# Core 单测（含新增 DiffViewTests.Run）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release
# exit 0：PASS: layout clamp/roundtrip + ... （failures>0 会 exit 1）

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal -clp:Summary
# 已成功生成：NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误 · exit 0

# 质量棘轮
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# json_object 2051 -> 2005 (-46)；json_node 182 -> 182（页面 -1 / DiffJson +1）；
# get_value_generic 254；max_member_block_lines 123；member_blocks_ge_60 21（各新方法 < 60 行）

# 新静态门 + 相关 v6 / Windows 静态门
python -X utf8 -m pytest app/tests/test_windows_diff_typed_view.py app/tests/test_windows_dataset_typed_view.py app/tests/test_windows_object_modeler_typed_view.py app/tests/test_v6_43_e2e.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_perf_slo.py -q --tb=short
# 66 passed

# 完整 V6-43 e2e（含 studio 静态面）
python -X utf8 -m pytest app/tests/test_v6_43_e2e.py -q --tb=short
# 14 passed

# 全部 Windows 静态模块
$files = Get-ChildItem -Path app/tests -Filter 'test_windows_*.py' | ForEach-Object { $_.FullName }
python -X utf8 -m pytest @files -q --tb=short -p no:cacheprovider
# 100 passed, 1 failed：test_windows_gates_freshness.py::test_gates_freshness_green_blocking
#   stale GATES.head / SELF_AUDIT.head = b8d1e8e… != git HEAD 97a52760b1b0328965818bf45a3513137f59d618
#   （约束禁止改 GATES/SELF_AUDIT；既有收口待 lead 刷新，非本次 Diff 改动引入）
```

## 剩余 / 遗留

1. 未做真实 WinUI/UIA 运行时 smoke / 手工点击验证：已做 Release x64 编译 + 纯 Core typed parser/VM 单测 + 新静态门 + V6-43 全量。原页面 XAML 与交互行为未改，建议 lead 的 UI smoke 再确认。
2. `test_windows_gates_freshness.py::test_gates_freshness_green_blocking` 仍失败：GATES/SELF_AUDIT 的 head 落后当前 git HEAD（`b8d1e8e…` vs `97a52760…`）；按约束本任务不动 GATES/SELF_AUDIT，需 lead 收口时刷新。
3. 未 commit（按限制）；工作区仅本报告列出的 Diff 专属文件；未改 baseline/threshold、GATES/SELF_AUDIT、conftest、测试列表，未 git reset/stash/checkout。
4. A-02 其余页面不在本任务范围，由 lead 汇总。

## 设计偏差/取舍（需 lead 知晓）

- **页面仍直接调 `_svc.Diff.*` 并把 `CoreResponse` 交给 typed parser**，而不是把 8 个调用藏进 VM：V6-43 的 Studio 静态门明确要求页面源码含 `_svc.Diff.Build/Show/Verify/List/Save/Accept/ListAcceptances/Source`（测试把 `_svc.` 映射为 `AppServices.`），保留真实调用才能让该门继续以本意通过。`DiffPageViewModel` 因此是 typed 状态 + 旧 id 规则，`DiffViewParser` 是 typed 边界；`DiffService` 与其 `CoreResponse` 信封未改。
- **展示字段为 `string`（旧 S 文本）而非 bool/int**：旧页面把几乎所有字段直接字符串拼接，缺键时为 `""` 而非 `false/0`；保留字符串才能使畸形/缺失输入与旧展示逐字一致。只有结构性字段（`DiffReport.HasChangeEntries / FirstChangeId`、`InvalidCount`、`Before/After/LineDiff/Stats/Chosen/Pointer` 可空性、列表集合）为 typed 控制流字段，已有单测覆盖。
- **diff-save 回传原文**：`DiffReport.RawJson` 保留核心返回的完整报告（含未展示字段），`DiffJson.ReportObject` 还原为 `JsonObject` 传给原 `DiffService.Save`；不把 typed 投影序列化回报告（那会丢字段、破坏核心 digest 复核）。仅 `DiffJson.cs` 出现 `JsonObject/JsonNode`（4+1 token），页面与其余 5 个 Domain 文件为 0。
