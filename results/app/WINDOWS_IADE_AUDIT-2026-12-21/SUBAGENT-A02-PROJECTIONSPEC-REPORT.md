# SUBAGENT-A02-PROJECTIONSPEC-REPORT — A-02「JsonObject 退场」：ProjectionSpecPage typed view / parser / 输入边界

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-26
- 范围：仅改 `app/windows/src/NFStudio.App/Pages/ProjectionSpecPage.xaml.cs`；新增 `app/windows/src/NFStudio.App.Core/Domain/ProjectionSpec/**`（6 文件、523 行）；新增 `app/windows/tests/NFStudio.App.Core.Tests/ProjectionSpecViewTests.cs`（517 行）+ `Program.cs` 追加本任务 3 行接线；新增 `app/tests/test_windows_projectionspec_typed_view.py`（305 行、6 条静态门）；本报告。未改 XAML、`ProjectionSpecService.cs`、baseline/threshold、GATES/SELF_AUDIT/conftest/测试列表；未 git reset/stash/checkout；未 commit。
- 结论：ProjectionSpecPage 的声明文本/来源输入解析、读面解析、展示/状态文案与列表状态全部切到 `Domain/ProjectionSpec` 的 typed view model/parser/text/request boundary；页面 JSON token 清零（旧页 `JsonObject` 15→0、`JsonNode` 2→0、`JsonArray` 17→0、`JsonValue` 0→0、`GetValue<` 5→0、`System.Text.Json` 2→0；`JsonElement`/`JsonSerializer`/`ToJsonString(` 也均为 0）。XAML 控件名、事件、旧文案与全部 `ProjectionSpecService` 服务调用保留。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/ProjectionSpec/`，6 文件 523 行）

- `ProjectionSpecViews.cs`（114 行）：全部读面 typed record —— `ProjectionSpecIssueView`、`ProjectionSpecSourceView`、`ProjectionSpecItemView`、`ProjectionSpecInvalidView`、`ProjectionSpecListView`、`ProjectionSpecPlacementView`、`ProjectionSpecDetailView`、`ProjectionSpecValidationView`、`ProjectionSpecPreviewView`、`ProjectionSpecApplyView`。文本字段保留旧 `PageUi.S` 语义（缺失/null 为空串，字符串取原文，其它值取紧凑 JSON 文本）；`Valid`/`Already` 只认 JSON true，复刻旧 `GetValue<bool>()` 的严格布尔语义；`Detail.SpecText` 是旧 `spec.ToJsonString()` 的紧凑文本；`Apply.Placements` 只来自 `graph.placements` 的对象条目。
- `ProjectionSpecJson.cs`（63 行）：`CoreResponse → JsonElement` 的唯一读边界（`JsonSerializer.SerializeToElement`）；`NodeText` 复刻旧 S；`ObjectItems` 只收对象条目（specs/invalid/issues/placements，与旧 `foreach` + `is not JsonObject continue` 一致）；`IsTrue` 只认 JSON true；`Compact` 复刻 `ToJsonString()`。只读 JsonElement，不使用旧节点类型。
- `ProjectionSpecViewParser.cs`（158 行）：唯一 `CoreResponse → typed view` 边界，入口 `Listing / Detail / Validation / Preview / Apply`。顶层 result 不是 JSON 对象返回 null（页面沿用旧 `Err(res)`）；`Detail` 额外要求 `spec` 是对象（旧复合 guard）；字段级沿用旧缺失/非对象回退、数组只收对象项；不重算 schema/digest/规则/模板渲染。
- `ProjectionSpecText.cs`（65 行，`ProjectionSpecPageText`）：旧展示/状态文案逐字搬运 —— `Short`、`IssueLine`、`PlacementLine`、`SpecLine`、`InvalidLine`、`ListStatus`、`DetailDigest`、`LoadedStatus`、`ValidationDigest`、`ValidationStatus`、`PreviewDigest`、`PreviewStatus`、`ApplyDigest`、`ApplyStatus`。行格式、空值空格、全角标点、` → 修：`、`INVALID `、`@`、`render_digest=`、` · rule=`、` · template=`、` · index_base=`、` · writes=` 与旧页一致。
- `ProjectionSpecPageViewModel.cs`（29 行）：旧 `_ids/_loading` 的 typed 等价状态 —— `Ids`、`Count`、`Loading`、`BeginRefresh()`（置 loading 并清空 id）、`AddId()`（缺失 id 记空串、保序）、`EndRefresh()`、`IdAt()`（越界空串）。不接触服务/UI/JSON 节点。
- `ProjectionSpecRequestJson.cs`（94 行）：旧 `ReadSpec` / `ReadSources` 的文本解析与既有服务签名请求对象的唯一边界。`TryReadSpec(text, out ProjectionSpecDraft?, out error)`：`JsonNode.Parse(text ?? "")` 是对象才算成功，旧 NF-E-002 文案逐字保留（含 `ex.Message` 动态拼接）；`TryReadSources(text, out ProjectionSpecSourcesDraft?, out error)`：空白为 null（无错误），数组 / `{sources:[...]}` / `{kind,ref}` 三种形状，旧 NF-E-003 与 NF-E-002 文案逐字保留；`Spec(draft)` / `Sources(sourcesDraft?)` 把 typed 草稿交回 `ProjectionSpecService` 既有 `JsonObject`/`JsonArray?` 参数。Domain 其余 5 文件 0 旧节点类型（0 `JsonObject`/`JsonNode`/`JsonArray`/`JsonValue`）；旧节点 token 只在本文件：`JsonObject` 5、`JsonNode` 2、`JsonArray` 6。

### 2) 页面接入（只改 `ProjectionSpecPage.xaml.cs`；281 → 216 行）

- 删除 `using System.Text.Json`、`using System.Text.Json.Nodes`、`_loading`、`_ids`、`Short`、全部 JSON 读取/解析/拼接与展示文案；新增 `using NFStudio.App.Core.Domain.ProjectionSpec;` 与 `private readonly ProjectionSpecPageViewModel _vm = new();`。
- `RefreshAll`：`_vm.BeginRefresh()` / `_svc.ProjectionSpecs.SpecList()` / `ProjectionSpecViewParser.Listing` / `_vm.AddId` / `SpecLine` / `InvalidLine` / `ListStatus` / 两个出口 `_vm.EndRefresh()`；失败仍先 `Err(res)` 与旧 StatusText 文案。
- `LoadSpec`：`SpecShow(id)` / `Detail` / `SpecEditor.Text = shown.SpecText` / `DetailDigest` / `IssueLine` / `LoadedStatus`。`OnSpecSelected` 用 `_vm.Loading`、`_vm.Count`、`_vm.IdAt`；`OnShow` 保留无选择提示与索引边界。
- `ReadSpec` / `ReadSources` 保留同名方法：改为调用 `TryReadSpec` / `TryReadSources`，失败写旧 ErrorText 文案并返回 null；`ErrorText.Text.Length > 0` 的旧返回节奏保留。`SourceGraph()` 原样。
- `OnValidate` / `OnPreview` / `OnApply`：分别接 `Validation` / `Preview` / `Apply` 与 `ValidationDigest` / `ValidationStatus`、`PreviewDigest` / `PreviewStatus`、`ApplyDigest` / `ApplyStatus`；`ShowIssues` / `ShowPlacements` 接收 typed 列表；`OnApply` 仍先 `ClearErrors`、未勾选 `ConfirmCheck` 时旧提示并零写入、`ShowIssues(null)` 清空问题、只展示 `a.Placements`。
- 全部 `ProjectionSpecService` 调用仍留在页面且参数语义相同：`_svc.ProjectionSpecs.SpecList()`、`SpecShow(id)`、`SpecValidate(ProjectionSpecRequestJson.Spec(spec))`、`SpecPreview(ProjectionSpecRequestJson.Spec(spec), ProjectionSpecRequestJson.Sources(sources), SourceGraph())`、`SpecApply(ProjectionSpecRequestJson.Spec(spec), true, ProjectionSpecRequestJson.Sources(sources), SourceGraph())`；`_svc.ProjectionSpecs is null` guard、`_svc.ProjectionSpecs?.Root` 数据根说明保留。XAML 未改：17 个 `x:Name` 控件、7 个 XAML 事件、`OnBack`（仍在 `PageBack.g.cs`）与旧方法名保留。
- v6_35 静态锚点保留在 ProjectionSpec 静态面（page/XAML/service/AppServices/MainWindow）：projection-spec-list/show/validate/preview/apply、ProjectionSpecService、ProjectionSpecPage、OnProjectionSpec、AccessKey、AutomationProperties、LiveSetting、NF-PSPEC、template、ConfirmCheck、SpecEditor、SourcesEditor。

### 3) 测试与静态门

- 新增 `ProjectionSpecViewTests.cs`（517 行，`Run(Check)`）：Listing/Detail/Validation/Preview/Apply 全字段、对象数组过滤、非对象/非数组/null/缺键回退、非对象 Result 五 parser 均 null、`Detail` 的 spec guard、S 文本语义（number/string/bool/object/null/中文引号）、严格 bool（`"true"`/1/null 等不算 true）、`SpecText` 与旧 `JsonObject.ToJsonString()` 逐字比对、所有旧文案/摘要/状态逐字期望；输入边界覆盖 `TryReadSpec` 的对象/非对象/语法错误（与旧 `JsonNode.Parse` 的 `JsonException.Message` 逐字比对）、`TryReadSources` 的空白 null/数组/`sources` 包装/单对象 kind+ref 包装/错误形状/解析错误文案、请求对象与旧解析 `JsonNode.DeepEquals`（spec 保留顺序文本）；VM 初始/BeginRefresh/AddId 保序/EndRefresh/越界。
- 新增 `app/tests/test_windows_projectionspec_typed_view.py`（305 行、6 条静态门）：页面 JSON token/旧边 0；typed parser/text/VM/输入请求边界接线 + 全部 5 个服务调用；Domain UI-free 且旧节点类型只允许出现在 `ProjectionSpecRequestJson.cs`；旧文案/旧错误锚点；XAML 控件/事件/旧方法名/v6_35 静态锚点；Core 测试接线与覆盖锚点。
- Core 测试接线：`Program.cs` 仅追加本任务 3 行（注释 + `NFStudio.App.Core.Tests.ProjectionSpecViewTests.Run(Check);` + 空行）。当前 `Program.cs` 同域还有并发 DeliveryForm/TaskCenter 的接线，不是本任务修改。
- 旧文案回归：从 `git show HEAD:ProjectionSpecPage.xaml.cs` 提取 111 条唯一字符串字面量，逐条在 new page + Domain + XAML + Service 中比对：missing 0。

## 验证证据（本机实跑，2026-12-26）

```
# Core 单测（含 ProjectionSpecViewTests.Run，最终代码重跑）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# exit 0：已成功生成。0 个警告 0 个错误（NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App）

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)

# 新静态门
python -X utf8 -m pytest app/tests/test_windows_projectionspec_typed_view.py -q --tb=short -p no:cacheprovider
# 6 passed in 0.26s

# 相关 V6 gate（V6-35 形态投影声明全量 e2e + Studio 静态）
python -X utf8 -m pytest app/tests/test_v6_35_e2e.py -q --tb=short -p no:cacheprovider
# 15 passed in 9.59s

# 相关 Windows 静态 / UX / 构建契约门组合（含新静态门 + V6-35 + v6_pages/v6_page_behaviors + ux_states + xaml + ratchet×2 + csharp_coverage + i18n×3 + q0_encoding + ux_a11y/terms/design/responsive + a05_cancellation）
python -X utf8 -m pytest app/tests/test_windows_projectionspec_typed_view.py app/tests/test_v6_35_e2e.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_states.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_q0_encoding.py app/tests/test_windows_ux_a11y.py app/tests/test_windows_ux_terms.py app/tests/test_windows_ux_design_gates.py app/tests/test_windows_ux_responsive.py app/tests/test_windows_i18n_resources.py app/tests/test_windows_a05_cancellation.py -q --tb=short -p no:cacheprovider
# 112 passed in 113.45s
```

棘轮计数（baseline 文件未改；最终 collect 快照）：`json_object` baseline 1115 → 1080、`json_node` 143 → 142、`get_value_generic` 105 → 99；`max_member_block_lines` 123 / `member_blocks_ge_60` 14 / `member_blocks_ge_100` 1 不变。本任务文件自身净变化：页面 -15 `JsonObject`/-2 `JsonNode`/-5 `GetValue<`，`ProjectionSpecRequestJson` 边界 +5 `JsonObject`/+2 `JsonNode`，即本任务净 -10 `json_object`/0 `json_node`/-5 `get_value_generic`；全仓进一步下降中的其余部分来自验证期间并发的 DeliveryForm/TaskCenter 等改动，不归本任务。

## 剩余 / 遗留

- 未做 WinUI 真机 UI smoke / 屏幕阅读器实测（本环境只做 Release x64 编译 + Core 单测 + 静态/e2e 门；XAML 未改，旧“未实跑”注记仍在）。
- 未 commit；未改 baseline/threshold、GATES/SELF_AUDIT/conftest、`.github` 测试列表。新静态门未登记到 `.github` 显式 pytest 列表（约束禁止改动，由 lead 统一收口决定）。
- 工作区中 GATES/SELF_AUDIT、DeliveryFormPage/TaskCenterPage 及其 Domain/测试、其它 SUBAGENT 文件与并发改动不属于本任务；本任务未触碰。
- A-02 其余页面不在本任务范围。

## 设计偏差 / 说明

- 旧 `GetValue<bool>()` 对 JSON true/false 输出完全一致；对字符串 `"true"`、数字 1/0 等异常形状旧页会抛异常，新 `IsTrue` 容错为 false（与先前 A-02 typed 迁移的严格 JSON true 语义一致，属于有意的形状容错）。
- `ShowIssues` 从旧 `JsonArray?` 入参改为 `IReadOnlyList<ProjectionSpecIssueView>?`；旧 `ShowIssues(null)` 仍保留为传 null 清空问题列表。`ShowPlacements` 接收 typed placement 列表；`Apply.Placements` 已按旧 `graph?["placements"] as JsonArray` + 对象过滤语义由 parser 产出。
- `ReadSpec` / `ReadSources` 仍留在页面，但返回 typed `ProjectionSpecDraft?` / `ProjectionSpecSourcesDraft?`；解析与错误文案集中在 `ProjectionSpecRequestJson`。请求边界使用与旧页相同的 `JsonNode.Parse`，因此语法错误 `ex.Message` 与旧页一致（单测逐字验证）；`Spec`/`Sources` 不做额外序列化，仅把旧解析得到的节点交回服务既有签名（服务内部自行 DeepClone）。
- 旧 `_ids`/`_loading` 状态移到 `ProjectionSpecPageViewModel`，`BeginRefresh` 对应旧 `_loading=true; _ids.Clear()`，两个出口 `EndRefresh` 对应旧 `_loading=false`；行为不变。
- 未新增 CoreResponse 包装类型：页面仍直接接收 `CoreResponse` 并交给 parser（约束允许保留 CoreResponse）。
- 未跑全仓 pytest / 全量 check12；仅跑上述受影响面、Core 单测、Release x64 构建、棘轮与新/相关 V6/Windows 静态门。
