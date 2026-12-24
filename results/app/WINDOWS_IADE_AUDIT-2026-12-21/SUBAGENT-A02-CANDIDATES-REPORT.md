# SUBAGENT-A02-CANDIDATES-REPORT — A-02「JsonObject 退场」：CandidatesPage typed view/parser/VM

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-24
- 范围：仅 `app/windows/src/NFStudio.App/Pages/CandidatesPage.xaml.cs`、新增 `app/windows/src/NFStudio.App.Core/Domain/Candidates/**`、`app/windows/tests/NFStudio.App.Core.Tests/CandidatesViewTests.cs` + `Program.cs` 接线 3 行、新增 `app/tests/test_windows_candidates_typed_view.py`、本报告。未改 XAML、CandidatesService、baseline/threshold、GATES/SELF_AUDIT/conftest/测试列表；未 git reset/stash/checkout；未 commit。
- 结论：CandidatesPage 的读/展示路径全部切到 typed view/parser/VM；页面 JSON token 清零（JsonObject 49→0、JsonNode 1→0、JsonArray 15→0、System.Text.Json 1→0、GetValue< 0→0），新增 typed 领域自身也无 JsonObject/JsonNode/JsonArray/GetValue<。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/Candidates/`）

- `CandidatesViews.cs`（60 行）：全部读面的 typed record —— `CandidateIssue / CandidateValidation / CandidateDecision / CandidateHistoryEntry / CandidateDiffLine / CandidateDiffHunk / CandidateDiffStats / CandidateDiff / CandidateAcceptance / CandidateTarget / CandidateOrigin / CandidateItem / CandidateBatch / CandidateSubmitView / CandidateListItem / CandidateInvalid / CandidateListView / CandidateShowView / CandidateDiffView / CandidateVerifyItem / CandidateVerifyBatch / CandidateVerifyView / CandidateAcceptView / CandidateRejectView / CandidateReviseView / CandidateDiscardView`。展示字段保留旧 `PageUi.S` 的字符串形态；结构化字段（可空对象/列表/Truth 布尔/HasAfter）承载旧页面分支控制。
- `CandidatesText.cs`（50 行）：旧 `PageUi.S` / `Truth` 的 typed 等价物 —— `NodeText`（字符串/数字/布尔/缺失|null/对象与数组紧凑 JSON）、`Read`、`Truth`（兼容 JSON 字符串 true/false，大小写不敏感）、`RawOrFallback`/`RawValue`（复刻 `?.ToJsonString() ?? fallback` 的 `[]`/`null` 回退）。
- `CandidatesViewParser.cs`（308 行）：`Submit / List / Show / Diff / Verify / Accept / Reject / Revise / Discard` 9 个 `CoreResponse` → typed 唯一边界；只读 `JsonDocument`/`JsonElement`，结果根不是 JSON object 或不可解析返回 null（页面走旧 `Err(res)`）；缺键/null/非对象/数组内非对象项逐项复刻旧 `as JsonObject`/`is JsonArray` 行为；`HistoryCount`（数组长度）与 history 对象行分离，保留旧 Show/Revise 的计数差异；`after` 为 missing/null 与空串区分（`HasAfter`）。
- `CandidatesPageViewModel.cs`（63 行）：`CandidatesCall<T>`（typed `Value` + 原 `CoreResponse` 信封）与 `CandidatesPageViewModel`；原样转发 `CandidatesService` 的 9 个 op（Submit/List/Show/Diff/Verify/Accept/Reject/Revise/Discard），不改请求/信封/核心调用；响应统一经 `CandidatesViewParser` 转 typed。

### 2) 页面接入（只改 CandidatesPage.xaml.cs；301 行；XAML 未改）

- 去掉 `using System.Text.Json.Nodes;`，接入 `using NFStudio.App.Core.Domain.Candidates;`；`OnNavigatedTo` 内按可用 Candidates 服务创建 `_vm`（`_svc.Candidates is null ? null : new CandidatesPageViewModel(_svc.Candidates)`），每次动作沿用旧的「候选区服务未就绪：…」守卫文案。
- `ShowIssues(IReadOnlyList<CandidateIssue>?)`、`ShowItem(CandidateItem)`、`ShowProvenance(CandidateBatch)`、`RenderDiff(CandidateDiff)` 保留旧方法名并改为 typed 参数；全部 9 个 XAML 事件处理器签名/名称/旧逻辑保留；`OnPageKeyDown`/`OnCandidateIdKeyDown`/`OnReasonKeyDown` 未改。
- 旧页面全部字符串字面量（正则提取 255 条）在新页面 + Domain/Candidates 中逐字存在，缺失 0；旧错误码/确认闸/状态文案/`ShowIssues(null)` 行为保持。
- 页面保留 `_svc = e.Parameter as ServiceGraph ?? _svc;` 与 `_svc.Candidates?.Root`，V6-46 页面静态锚点（OnList/OnSubmit/...、[NF-CAND-030]/[NF-CAND-031]/[ACCEPTED 已接受]/[REJECTED 已拒绝]、ShowIssues/ShowItem/ShowProvenance/RenderDiff 等）全部保留。
- 移除旧 `OnSubmit` 中未使用的 `var items = (r["batch"] as JsonObject)?["items"] as JsonArray;` 死变量。

### 3) 测试与静态门

- 新增 `app/windows/tests/NFStudio.App.Core.Tests/CandidatesViewTests.cs`（`CandidatesViewTests.Run(Check)`；`Program.cs` 追加 `CandidatesViewTests.Run(Check)`）：覆盖 `CandidateText` 的 S/Truth/raw 语义（字符串/数字/布尔/null/缺失/对象/数组/true 字符串大小写/raw fallback），Submit（batch/origin/model/input_refs/items/validation issues 计数与对象筛选/decision/diff stats/hunks/lines/first-item 语义/sparse fallback），List（candidates/invalid/skip junk）、Show（candidate/batch 两分支、history 对象 vs 计数、acceptance/acceptance_valid、truth 变体、缺失 kind）、Diff（before/after 空串 vs missing/null、stale truth、hunks/lines）、Verify（batches/items/issues）、Accept（成功/拒绝/缺 target）、Reject/Revise/Discard（含 history_count 3 vs objects 2、数组 raw fallback），以及非 object/null/不可解析结果返回 null。
- 新增 `app/tests/test_windows_candidates_typed_view.py`（6 条静态门）：Domain 4 文件/API 形状；页面零 JSON token 且 Domain 无 UI 依赖/无节点类型；页面经 typed parser/VM/typed view 并保留 ShowIssues/ShowItem/ShowProvenance/RenderDiff；9 个 `_vm.*` 调用与 V6-46 页面锚点；XAML 事件集合 13 个/31 个控件名/约 110 条旧文案锚点；Core 测试接线。

## 验证证据（本机实跑，2026-12-24）

```
# Core 单测（含新增 CandidatesViewTests.Run）
dotnet run --project app\windows\tests\NFStudio.App.Core.Tests\NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成：NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误 · exit 0

# 质量棘轮
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)

# 新静态门 + 相关 V6-46
python -X utf8 -m pytest app/tests/test_windows_candidates_typed_view.py app/tests/test_v6_46_e2e.py -q --tb=short -p no:cacheprovider
# 20 passed

# 相关 Windows 静态门
python -X utf8 -m pytest app/tests/test_windows_candidates_typed_view.py app/tests/test_v6_46_e2e.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_i18n_lint.py -q --tb=short -p no:cacheprovider
# 57 passed

# 全部 Windows 静态模块
$files = Get-ChildItem -Path app\tests -Filter 'test_windows_*.py' | ForEach-Object { $_.FullName }
python -X utf8 -m pytest @files -q --tb=short -p no:cacheprovider
# 118 passed, 1 failed：test_windows_gates_freshness.py::test_gates_freshness_green_blocking
#   stale GATES.head / SELF_AUDIT.head = b8d1e8e… != git HEAD 12aa6cc…（既有收口待 lead 刷新，约束禁止改 GATES/SELF_AUDIT；非本次 Candidates 改动引入）
```

## 剩余 / 遗留

1. 未做真实 WinUI/UIA 运行时 smoke / 手工点击：已做 Release x64 编译 + 纯 Core typed parser/VM 单测 + 新静态门 + V6-46 全量；XAML 未改，交互行为按旧代码保留，建议 lead 的 UI smoke 再确认。
2. `test_windows_gates_freshness.py::test_gates_freshness_green_blocking` 仍失败：GATES/SELF_AUDIT 的 head 落后当前 git HEAD（b8d1e8e… vs 12aa6cc…）；按约束本任务不动 GATES/SELF_AUDIT，需 lead 收口时刷新。
3. 未 commit（按限制）；工作区另有并发 agent 的 ComboWorkbench typed 改动（其目录/测试/页面 + Program.cs 共同接线），本任务未触碰；最终全量编译/单测在两者共存时通过。验证期间曾因该并发改动中途报错，对端修复后复跑通过，未见其遗留影响。
4. A-02 其余页面不在本任务范围，由 lead 汇总。

## 设计偏差/取舍（需 lead 知晓）

- **页面调用改为 `_vm.*`（VM 包装原 CandidatesService），不再在页面直接写 `_svc.Candidates.*`**：与 DatasetPage 的 A-02 做法一致。CandidatesService 本身未改，9 个 op 的请求字段/`confirm`/`reason`/`by=studio` 与 `CoreResponse` 信封完全保留；V6-46 既有静态门只检查页面事件/旧文案/服务类本身，无直接调用锚点依赖，已实跑 V6-46 14 项全通过。
- **展示字段仍为 `string`（旧 S 文本）**：缺键/null 为 `""`，数字/布尔为 JSON 文本，对象/数组为紧凑 JSON，才能与旧页面拼接逐字一致；控制流用 typed 字段：可空 Validation/Decision/Diff/Target/Origin/Batch/Item、`ValidTruth`/`StaleTruth`/`OkTruth`、`HasAfter`、`History`（仅对象行）与 `HistoryCount`（原数组长度）、`Validation.IssuesCount/ChecksCount`（原数组长度）、`Batch.FirstItemId`（仅首元素为对象时非 null，保留旧 `its[0] is JsonObject` 语义）。
- **Domain 完全不使用 JsonObject/JsonNode/JsonArray**：parser 只用 `JsonDocument/JsonElement`，text 只用 `JsonSerializer.Serialize(JsonElement)` 复刻 `ToJsonString` 的紧凑文本；本次没有需要回写核心的 typed→JSON 请求转换（VM 直接转发原字符串入参给 CandidatesService），因此全仓节点类型 token 净减不增。
- **解析失败形状**：`response.Result` 缺失/null/非 object/不可解析 → parser 返回 null，页面按旧逻辑走 `Err(res.Response)`；Submit/Reject/Revise/Discard 保留旧的 `res.Error is not null || result 非 object` 判断，List/Show/Diff/Verify/Accept 保留旧的只看 result 形状（错误在后续按旧分支显示），Accept 的 `res.Error is null && Truth(ok)` 分支逐字保留。
