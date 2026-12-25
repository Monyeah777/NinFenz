# SUBAGENT-A02-CONTEXT-REPORT — A-02「JsonObject 退场」：ContextPage typed view / parser / VM

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-25
- 范围：仅 `app/windows/src/NFStudio.App/Pages/ContextPage.xaml.cs`；新增 `app/windows/src/NFStudio.App.Core/Domain/Context/**`（4 文件，416 行）；新增 `app/windows/tests/NFStudio.App.Core.Tests/ContextViewTests.cs`（301 行）+ `Program.cs` 追加本任务 3 行接线；新增 `app/tests/test_windows_context_typed_view.py`（6 条静态门，283 行）；本报告。未改 XAML、ContextService、baseline/threshold、GATES/SELF_AUDIT/conftest/测试列表；未改其他页面/Domain；未 git reset/stash/checkout；未 commit。
- 结论：ContextPage 的 JSON 读面全部移到 typed domain；页面 JSON token 清零（旧页 JsonObject 15→0、JsonNode 1→0、JsonArray 8→0、JsonValue 0→0、JsonElement 0→0、GetValue< 0→0、System.Text.Json 1→0、ToJsonString( 0→0；`\bJson[A-Z]` 匹配 24→0）。旧行为 / 旧文案 / XAML 控件与事件 / 全部 ContextService 调用保持。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/Context/`，新增 4 文件 416 行）

- `ContextViews.cs`（138 行）：全部读面 typed record —— `ContextTokenEstimateView`、`ContextItemView`、`ContextDecisionView`、`ContextSkippedView`、`ContextManifestView`、`ContextIssueView`、`ContextInvalidView`、`ContextListEntryView`、`ContextListView`、`ContextVerifyManifestView`、`ContextVerifyView`。文本字段保持旧 `PageUi.S` 语义（缺失/null 为空串，字符串取原值，其余取紧凑 JSON 文本）；`ContextItemView.Included/Truncated` 与 `ContextVerifyManifestView.Ok` 由旧 `PageUi.Truth`（bool true 或字符串 true，大小写不敏感）落成 bool；`ContextVerifyView.Ok` 仍是旧 `S()` 文本（bool→`true`/`false`，数字→文本）。`ContextManifestView.ItemCount/SkippedCount` 与 `ContextListView.InvalidCount` 是旧 `?.Count ?? 0` 的原始数组长度（含非对象杂项），展示列表只含对象项；`ContextManifestView.TokenEstimate` 在 `token_estimate` 不是对象时为 null（旧 `te?` 语义）。
- `ContextText.cs`（80 行）：旧页面 `S` / `Truth` / `as 对象` / `is 数组` / `Count` 的 typed 等价物，只用 `JsonElement` / `JsonSerializer`：`Root(CoreResponse)`（`JsonSerializer.SerializeToElement(response.Result)`，非对象/null/异常返回 null）、`Property`、`Text`、`Truth`、`Object`、`ObjectItems`（只留对象项并 Clone）、`ArrayCount`（原始长度）。
- `ContextViewParser.cs`（152 行）：唯一 `CoreResponse → typed view` 边界，入口 `Manifest / Listing / Verify`；顶层不是对象（或 Result 为 null / 不可序列化）返回 null，页面沿用旧 `Err(res)` 失败分支；字段级沿用旧页缺失/非对象回退，数组只保留对象项；`token_estimate` 非对象→null；不重算 digest/token/裁剪/顺序，只读 core 输出。
- `ContextPageViewModel.cs`（46 行）：保存 typed 的 `Manifest` / `Listing` / `Verification` 与当前 `Issues`；`AcceptManifest` / `AcceptList` 清空 issues，`AcceptVerify` 采用 `view.Issues` 并保留 Manifest，`Clear` 全部清空；空值 `ArgumentNullException.ThrowIfNull`。不接触 JSON 或 XAML、不发服务调用。

### 2) 页面接入（只改 `ContextPage.xaml.cs`；251 → 224 行）

- 删除 `using System.Text.Json.Nodes;` 与全部 JSON 读取；新增 `using NFStudio.App.Core.Domain.Context;`，字段改为 `private readonly ContextPageViewModel _vm = new();`。`ClearOutputs` 开始处 `_vm.Clear()`；`ShowIssues()` 改为无参、遍历 `_vm.Issues` 拼旧格式并在 0 条时显示「（无 issue）」。
- `OnAssemble / OnShow` 经 `ContextViewParser.Manifest(res)`；`OnList` 经 `ContextViewParser.Listing(res)`；`OnVerify / OnVerifyAll` 经 `ContextViewParser.Verify(res)`；仍以 `res.Error is not null || ... is null` 判失败并沿用旧 `Err(res)` / 旧 VerdictText 文案。`RenderManifest(ContextManifestView)` / `RenderVerify(ContextVerifyView)` 用 typed 字段拼旧文本；`OnList` 的摘要行/invalid 行改读 typed 字段。
- 保留全部旧行为：5 个入口的 `_svc.Contexts is null` 服务未就绪分支、非负整数预算校验与旧错误文案、成功装配后自动回填空 `LookupCallIdBox`、清单项状态 `truncated/included/dropped` 顺序、decisions/skipped 空态文案、verify 通过/不过文案、清空输出、全选/换行切换/帮助口径、Escape 返回与 Enter 触发 OnShow。
- 全部 ContextService 调用原样保留：`_svc.Contexts.Assemble(CallIdBox.Text, TaskIdBox.Text, TaskJsonBox.Text, budget, RefsJsonBox.Text, AtBox.Text, ByBox.Text)`、`Show(LookupCallIdBox.Text)`、`List()`、`Verify(LookupCallIdBox.Text)`、`Verify(null)`；`_svc.Contexts?.Root` 数据根说明保留。
- XAML 未改；31 个 `x:Name` 控件、14 个 XAML 事件接线全部保留（`OnBack` 仍在 `PageBack.g.cs` partial，未改）；旧页面 129 条唯一字符串字面量在 new page + Domain 中 0 缺失（脚本比对 `git show HEAD:...ContextPage.xaml.cs`）。

### 3) 测试与静态门

- 新增 `ContextViewTests.cs`（301 行，`Run(Check)`）：`ContextText.Text / Truth / Object / ObjectItems / ArrayCount / Root` 对同输入与旧 `JsonNode` 路径（本地 `LegacyS` / `LegacyTruth`）比对；`Manifest` 全字段、`token_estimate` 存在/缺失/非对象/部分字段、items/decisions/skipped 对象过滤与原始 Count、string-true 布尔、缺失/null 默认；`Listing` 全字段、invalid 原始 Count 含非对象项、对象过滤、非数组回退、大小写敏感；`Verify` 全字段、manifest string-true/false、issues 对象过滤、空结果回退；VM 起始空/三个 Accept/清空/清 issues/null 拒绝；parser 非对象 Result/error envelope/null Result 回退。
- 新增 `app/tests/test_windows_context_typed_view.py`（6 条静态门）：页面 JSON token/旧边 0；typed parser/VM 接线（Manifest×2、Listing×1、Verify×2）与全部 5 个 service 调用、预算/回填口径保留；Domain 文件存在、UI-free、无节点类型（词边界 `JsonObject/JsonNode/JsonArray/JsonValue`）、文本/parser/view/VM 语义锚点；XAML 控件/事件/旧文案/读屏锚点；Core 测试接线与覆盖标签。
- Core 测试接线：`Program.cs` 追加本任务 3 行：注释 + `NFStudio.App.Core.Tests.ContextViewTests.Run(Check);` + 空行（位于 `if (failures.Count > 0)` 前）。

## 验证证据（本机实跑，2026-12-25）

```
# Core 单测（含 ContextViewTests.Run）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# exit 0：已成功生成。0 个警告 0 个错误（NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App）

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)

# 新静态门
python -X utf8 -m pytest app/tests/test_windows_context_typed_view.py -q --tb=short -p no:cacheprovider
# 6 passed in 0.24s

# 相关 V6 gate（V6-48 上下文装配单全量 e2e，含 Studio 静态/键盘/读屏门）
python -X utf8 -m pytest app/tests/test_v6_48_e2e.py -q --tb=short -p no:cacheprovider
# 14 passed in 9.35s
```

另跑相关 Windows 静态门组合（新静态门 + V6-48 q12 + `test_windows_v6_pages.py` + `test_windows_v6_page_behaviors.py` + `test_windows_ux_states.py` + quality ratchet / csharp coverage / XAML / i18n / encoding / UX a11y/terms/design gates/responsive/resources / A05 cancellation）：97 passed；唯一失败 `test_windows_internal_quality_ratchet_green` 源自并发 agent 当时正在写 InputLock / Workbench 页面使全局 ratchet 瞬时 REGRESSED（json_node 151→152/153、json_object 1156→1186），非本任务文件；待其落稳后重跑 `python -X utf8 -m pytest app/tests/test_windows_internal_quality_ratchet.py -q` → `2 passed`，`python -X utf8 scripts/windows_internal_quality_ratchet.py --check` → `ok (20 metrics <= baseline)`。

## 并发 / 时序说明

- 验证期间并发 agent 在写 `InputLockPage` / `WorkbenchPage` / Domain 新文件，`Program.cs` 也出现其接线（`InputLockViewTests.Run(Check);`）；本任务未触碰其文件，`Program.cs` 本任务 diff 仅 3 行且已确认 `ContextViewTests.Run(Check);` 在并发改动后仍存在（1 处）。
- Core 单测与 Release x64 构建在并发改动落稳后均重跑 exit 0；新静态门 6 passed 与 V6-48 14 passed 是干净通过。
- 本报告写于 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/`，未改 GATES.json / SELF_AUDIT.json（其并发修改非本任务）。

## 设计偏差 / 说明

- 旧 ContextPage 没有持久字段（Manifest 等均为 Render 局部变量）；typed VM 以等价节奏保存上次成功展示的 manifest/list/verify 与当前 issues，`ClearOutputs` 时一并清空，不改变 UI 行为。
- `ShowIssues` 从旧 `JsonNode? issues` 入参改为读取 VM 当前 typed issues；verify parser 的 `ObjectItems` 过滤非对象项，等价旧 `foreach ... if (node is not JsonObject) continue; n++` 计数与 0 条占位。
- 页面与 Domain 均不出现节点类型；`ContextText.Root` 是唯一把 `CoreResponse.Result` 转 `JsonElement` 的入口（`JsonSerializer.SerializeToElement`），parser/text 只用 `JsonElement`，未复制 core schema/digest/token/裁剪逻辑。
- 旧 `(items as 数组)?.Count ?? 0` / `(skipped as 数组)?.Count ?? 0` / `(invalid as 数组)?.Count ?? 0` 含非对象项，保留为 `ItemCount` / `SkippedCount` / `InvalidCount`；仅对象项的展示列表由 `ObjectItems` 产出，与旧 foreach 跳过非对象一致。
- 未跑 WinUI 交互式 UI smoke / 读屏器实机（本环境仅静态契约 + x64 构建 + Core 单测）；未改 XAML/resw；未改 baseline/threshold；未 commit。

## 剩余 / 遗留

- 本任务范围内无遗留。
- 未另跑全仓 pytest / 全量 check12；仅跑上述受影响面、相关静态/V6 门与 Core 单测。
