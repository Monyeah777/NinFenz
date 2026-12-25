# SUBAGENT-A02-CONSTRAINT-REPORT — A-02「JsonObject 退场」：ConstraintPage typed view / parser / VM

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-25
- 范围：仅 `app/windows/src/NFStudio.App/Pages/ConstraintPage.xaml.cs`；新增 `app/windows/src/NFStudio.App.Core/Domain/Constraint/**`（4 文件，共 479 行）；新增 `app/windows/tests/NFStudio.App.Core.Tests/ConstraintViewTests.cs` + `Program.cs` 追加 3 行接线；新增 `app/tests/test_windows_constraint_typed_view.py`；本报告。未改 XAML、ConstraintService、ConstraintPage.States.cs、baseline/threshold、GATES/SELF_AUDIT/conftest/测试列表；未改其他页面/Domain；未 git reset/stash/checkout；未 commit。
- 结论：ConstraintPage 的 JSON 读面全部移到 typed domain；页面 JSON token 清零（旧页 JsonObject 17→0、JsonArray 11→0、JsonNode 0→0、JsonValue 0→0、JsonElement 0→0、GetValue< 0→0、System.Text.Json 1→0、ToJsonString( 1→0）；旧行为 / 旧文案 / XAML 控件与事件 / 全部 ConstraintService 调用保持。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/Constraint/`，新增 4 文件 479 行）

- `ConstraintViews.cs`（159 行）：全部读面 typed record —— `ConstraintPackSummaryView`、`ConstraintInvalidView`、`ConstraintListView`、`ConstraintRuleView`、`ConstraintPackView`、`ConstraintReportCountsView`、`ConstraintReportPackView`、`ConstraintReportRuleView`、`ConstraintReportTargetView`、`ConstraintViolationView`、`ConstraintReportView`、`ConstraintAttachmentView`、`ConstraintAttachView`。文本字段保持旧 `PageUi.S` 语义（缺失/null 为空串，字符串取原值，其余取紧凑 JSON）；`Enabled`/`Passed` 由旧 `PageUi.Truth`（bool true 或字符串 true，大小写不敏感）落成 bool；`ParamsJson` 缺省 `{}`；`HasOffset` 复刻旧 `v["offset"] is null`。保留旧页 Count 语义：`ConstraintListView.InvalidCount`、`ConstraintPackView.RuleCount`、`ConstraintReportView.RawViolationCount` 是原始数组长度（含非对象杂项），列表字段只含对象项；`DisabledRules` 是数组逐项 `S()` 后的文本（含 null→空串）。
- `ConstraintText.cs`（107 行）：旧页面 `S` / `Truth` / `ToJsonString ??` / `as JsonObject` / `is JsonArray` / `Count` 的 typed 等价物，只用 `JsonElement` / `JsonSerializer`。`Root(CoreResponse)` 用 `JsonSerializer.SerializeToElement(response.Result)` 取对象根（null/非对象/异常返回 null）；`Text`、`Truth`、`RawOr`、`Object`、`ObjectItems`（只留对象项并 Clone）、`ArrayText`（逐项文本）、`ArrayCount`（原始长度）、`HasValue`（非 null）。
- `ConstraintViewParser.cs`（182 行）：唯一 `CoreResponse → typed view` 边界，入口 `List / Pack / Report / Attach`；顶层不是对象（或 Result 为 null / 不可序列化）返回 null，页面沿用旧 `Err(res)` 失败分支；字段级沿用旧页缺失/非对象回退，数组只保留对象项；不重算 digest/判定/定位，只读 core 输出。
- `ConstraintPageViewModel.cs`（31 行）：保存 typed 的 `Packs` / `Rules` 两个列表；`ApplyList` 只替换包列表，`ApplyPack` 只替换规则清单（保持旧页 OnList 不清 `_rules`、Show 不清 `_packs` 的行为）；`PackAt` / `RuleAt` 保留旧页越界判空；不接触 JSON 或 XAML。

### 2) 页面接入（只改 `ConstraintPage.xaml.cs`；277 → 255 行）

- 删除 `using System.Text.Json.Nodes;` 与全部 JSON 字段/读取；新增 `using NFStudio.App.Core.Domain.Constraint;`，字段改为 `private readonly ConstraintPageViewModel _vm = new();`。
- `OnList / OnShow / RunEval / OnAttach` 在 service 调用后分别用 `ConstraintViewParser.List/Pack/Report/Attach(res)` 转 typed，仍以 `res.Error is not null || view is null` 判失败并沿用旧 `ShowConstraintFailure(Err(res))` / 旧 VerdictText 文案；成功路径改读 typed 字段。
- `RenderPack(ConstraintPackView)` / `RenderReport(ConstraintReportView)` 用 typed 字段拼旧文本；`OnList` 的包行/invalid 行、`OnPackSelected`、`UpdateToggleState`、`OnToggleRule` 改读 `_vm.Packs` / `_vm.Rules` typed 项。
- 保留全部旧行为：`_svc.Constraints is null` 的服务未就绪分支、空包 id / 空 task_id 提示、挂接前 `ConfirmCheck.IsChecked == true, ReasonBox.Text` 原样传参、`OnPackIdKeyDown` Enter 触发 `OnShow`、Escape 返回、清空输出、禁用列表 Csv 切换/排序/回写、帮助口径。
- 全部 ConstraintService 调用原样保留：`_svc.Constraints.List()`、`Show(PackIdBox.Text, VersionBox.Text)`、`Require().Eval(PackIdBox.Text, VersionBox.Text, OutputBox.Text, DisabledRulesBox.Text)`、`Require().EvalOutput(...)`、`Attach(PackIdBox.Text, VersionBox.Text, TaskIdBox.Text, DisabledRulesBox.Text, ConfirmCheck.IsChecked == true, ReasonBox.Text)`。
- XAML 未改；30 个 `x:Name` 控件、15 个 XAML 事件接线全部保留（OnBack 在 PageBack.g.cs，OnViolationsEmptyAction/OnErrorAction 在 ConstraintPage.States.cs，未改）；旧页面全部 147 条唯一字符串字面量在新 page + Domain 中 0 缺失（脚本比对 `git show HEAD:...ConstraintPage.xaml.cs`）。

### 3) 测试与静态门

- 新增 `ConstraintViewTests.cs`（342 行，`Run(Check)`）：`ConstraintText` 文本/Truth/RawOr/HasValue 对同输入与旧 `JsonNode` 路径（本地 `LegacyS` / `LegacyTruth`）比对，ObjectItems/ArrayText/ArrayCount 语义；List / Pack / Report / Attach 全字段、对象数组过滤、非对象/非数组/null/缺键回退、Count 含杂项、string-true 布尔、`offset` null vs 0；ViewModel 两列表各自替换与越界判空；四入口非对象 Result / error envelope null 回退。
- 新增 `app/tests/test_windows_constraint_typed_view.py`（6 条静态门）：页面 JSON token/旧边 0；typed parser/VM 接线与全部 service 调用、输入/确认闸保留；Domain 文件存在、UI-free、无节点类型（词边界检查 `JsonObject/JsonNode/JsonArray/JsonValue`），文本/parser/view/VM 语义锚点；XAML 控件/事件/旧文案/读屏锚点；Core 测试接线与覆盖标签。
- Core 测试接线：`Program.cs` 追加 `NFStudio.App.Core.Tests.ConstraintViewTests.Run(Check);`（3 行，含注释）。

## 验证证据（本机实跑，2026-12-25）

```
# Core 单测（含 ConstraintViewTests.Run）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# exit 0：已成功生成。 0 个警告 0 个错误（NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App）

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)

# 新静态门
python -X utf8 -m pytest app/tests/test_windows_constraint_typed_view.py -q --tb=short -p no:cacheprovider
# 6 passed in 0.25s

# 相关 V6 gate（V6-49 约束包全量 e2e + Studio 静态）
python -X utf8 -m pytest app/tests/test_v6_49_e2e.py -q --tb=short -p no:cacheprovider
# 17 passed in 6.76s
python -X utf8 -m pytest app/tests/test_windows_constraint_typed_view.py app/tests/test_v6_49_e2e.py::test_15_studio_static_surface app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_states.py -q --tb=short -p no:cacheprovider
# 30 passed in 2.10s

# 相关 Windows 静态门（质量棘轮/覆盖/XAML/i18n/编码/UX/a11y/取消）
python -X utf8 -m pytest app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_q0_encoding.py app/tests/test_windows_ux_a11y.py app/tests/test_windows_ux_terms.py app/tests/test_windows_ux_design_gates.py app/tests/test_windows_ux_responsive.py app/tests/test_windows_i18n_resources.py app/tests/test_windows_a05_cancellation.py -q --tb=short -p no:cacheprovider
# 68 passed in 88.16s
```

## 并发 / 时序说明

- 验证期间一次 `dotnet run` 因并发 agent 正在编辑 `RebuildViewTests.cs` 出现 CS1525（非本任务文件），另一次 MSBuild 因另一 MSBuild 进程占用 `obj/.../intermediatexaml/NFStudio.App.dll` 出现 CS2012；待其结束后重跑，Core 单测与 Release x64 构建均 exit 0。
- 工作区并发改动（GATES/SELF_AUDIT、其他页面/Domain/测试与报告、Program.cs 中其他 agent 的接线）均未触碰；`Program.cs` 只追加本任务 3 行，并确认本任务接线在并发改动后仍存在（1 处）。

## 设计偏差 / 说明

- 页面与 Domain 均不出现节点类型；`ConstraintText.Root` 是唯一把 `CoreResponse.Result` 转 `JsonElement` 的入口（`JsonSerializer.SerializeToElement`），parser/text 只用 `JsonElement`，未复制 core schema/digest/判定逻辑。
- 旧页 `(r["x"] as JsonArray)?.Count` 含非对象项，保留为 `InvalidCount` / `RuleCount` / `RawViolationCount`；仅对象项的展示列表由 `ObjectItems` 产出，与旧 `foreach (var node in arr) if (node is not JsonObject) continue` 一致。
- 旧页 `params?.ToJsonString() ?? "{}"` 与 typed `RawOr` 都走 System.Text.Json 默认转义；单测用同一响应与旧 `JsonNode.ToJsonString()` 比对而不是手写期望串。
- `offset` 判空按旧 `v["offset"] is null`（缺失/JSON null 为无位置；0 算有位置），未改成 truthy。
- 未跑 WinUI 交互式 UI smoke / 读屏器实机（本环境仅静态契约 + x64 构建 + Core 单测）；未改 XAML/resw。

## 剩余 / 遗留

- 本任务范围内无遗留。
- 未另跑全仓 pytest / 全量 check12；仅跑上述受影响面与相关静态/V6 门。
