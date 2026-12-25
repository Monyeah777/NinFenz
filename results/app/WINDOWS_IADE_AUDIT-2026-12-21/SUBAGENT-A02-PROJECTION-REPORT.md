# SUBAGENT-A02-PROJECTION-REPORT — A-02「JsonObject 退场」：ProjectionPage typed view / parser / VM

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-25
- 范围：仅改 `app/windows/src/NFStudio.App/Pages/ProjectionPage.xaml.cs`；新增 `app/windows/src/NFStudio.App.Core/Domain/Projection/**`（7 文件、532 行）；新增 `app/windows/tests/NFStudio.App.Core.Tests/ProjectionViewTests.cs` + `Program.cs` 追加 3 行 Projection 接线；新增 `app/tests/test_windows_projection_typed_view.py`（7 条静态门）；本报告。未改 XAML、ProjectionService.cs、baseline/threshold、GATES/SELF_AUDIT/conftest/.github 测试列表；未 git reset/stash/checkout；未 commit。
- 结论：ProjectionPage 的读/展示/写回路径全部切到 typed view model；页面 JSON token 清零（旧页 JsonObject 16→0、JsonArray 14→0、JsonNode 0→0、JsonValue 0→0、GetValue< 4→0、System.Text.Json 1→0）。XAML 控件/事件未动；全部 ProjectionService 调用仍在页面；旧页 133 条唯一字符串字面量在 page+Domain+XAML+Service 中 0 缺失。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/Projection/`，7 文件 532 行）

- `ProjectionViews.cs`（123 行）：全部读面 typed record —— `ProjectionListView`/`ProjectionListItemView`、`ProjectionSourceView`、`ProjectionPlacementView`、`ProjectionIssueView`、`ProjectionDetailView`、`ProjectionImpactSummaryView`、`ProjectionImpactAffectedView`、`ProjectionChangedSourceView`、`ProjectionImpactView`、`ProjectionWriteView`。文本字段保留旧 `PageUi.S` 语义（缺失/null 为空串，字符串取原文，其它 JSON 值取紧凑文本）；`Historical`/`Tweaked`/`Already` 只认 JSON true，`IsIncomplete` 只认 JSON false（复刻旧 `GetValue<bool>()` 严格语义）；`HasTweak`/`TweakText` 复刻旧 `tweak is JsonObject ? t.ToJsonString() : "null"`；`ChangedCount` 是旧 `changed as JsonArray` 的原始长度（含非对象杂项）。
- `ProjectionJson.cs`（84 行）：`CoreResponse → JsonElement` 的唯一读边界（`JsonSerializer.SerializeToElement`，只读 JsonElement，不出现旧节点类型）。`NodeText` 复刻旧 S；`ObjectItems` 只收对象条目（projections/sources/placements/affected）；`AnyItems` 保留数组全部条目（issues/changed_sources，旧页逐项 `Select` 语义）；`ArrayCount` 保留原始长度；`IsTrue`/`IsFalse` 复刻旧 `GetValue<bool>()` 的 JSON true/false；`Compact` 复刻 `ToJsonString()` 紧凑文本。
- `ProjectionViewParser.cs`（162 行）：唯一 `CoreResponse → typed view` 边界，入口 `Listing / Detail / Impact / Write`。顶层 result 不是 JSON 对象（含空/null/数组/标量）返回 null，由页面沿用旧 `Err(res)` 分支；字段级沿用旧缺失/非对象回退与数组过滤。只读 core 返回值，不重算 digest/状态/影响面。
- `ProjectionText.cs`（79 行，`ProjectionPageText`）：旧展示/状态文案逐字搬运（`Short`、`ListLine`、`ListStatus`、`SourceLine`、`PlacementLine`、`DetailSummary`、`IssueLines`、`LoadedStatus`、`ImpactLine`、`ChangedSources`、`ImpactStatus`、`PlacementDetail`、`WriteStatus`），行格式、空值空格、全角标点与旧页一致。
- `ProjectionPageViewModel.cs`（36 行）：保存旧 `_graphId/_currentDigest/_placementIds/_selectedPlacement` 的 typed 等价状态：`GraphId`、`CurrentDigest`、`SelectedPlacement`、`PlacementIds`，以及 `AcceptDetail(id, detail)`、`SelectPlacement`、`PlacementIndex`（旧 `IndexOf`）、`PlacementIdAt`。只保存上次成功加载的状态；失败加载不改状态（与旧页相同）；不重置 SelectedPlacement（旧 LoadProjection 也不重置）；不发服务调用、不碰 UI、不保留 JSON 节点。
- `ProjectionTweakDraft.cs`（28 行）：旧 `BuildTweak` 的 typed 输入；`FromInputs(prefix,suffix,label,emphasisIndex)` 原值不 Trim、emphasis 由 SelectedIndex 映射（1→strong、2→em、其它→空串）；`IsEmpty` 等价旧 `t.Count == 0`。
- `ProjectionRequestJson.cs`（20 行）：`ProjectionService.Tweak(…, JsonObject tweak, …)` 既有签名的请求对象唯一边界（`public static JsonObject Tweak(ProjectionTweakDraft)` + `new JsonObject`，共 2 个 JsonObject token，0 JsonNode）。只在字段非空白时按旧顺序写入 prefix/suffix/label/emphasis。

### 2) 页面接入（只改 `ProjectionPage.xaml.cs`；287 → 227 行）

- 删除 `using System.Text.Json.Nodes;`、`_graphId/_currentDigest/_placementIds/_selectedPlacement` 字段、`Short`、全部 JSON 读取/拼接；改 `private readonly ProjectionPageViewModel _vm = new();` 与 `using NFStudio.App.Core.Domain.Projection;`。
- `RefreshList` → `ProjectionViewParser.Listing` + `ProjectionPageText.ListLine/ListStatus`；`LoadProjection` → `Detail` + `AcceptDetail` + `SourceLine/PlacementLine/DetailSummary/IssueLines/LoadedStatus`；`LoadImpact` → `Impact` + `ImpactLine/ImpactStatus/IssueLines`；`ShowSelectedPlacement` → `Detail` + `PlacementDetail`；`HandleWrite` → `Write` + `WriteStatus`。
- `BuildTweak` 改为返回 `ProjectionTweakDraft`；`OnTweak` 用 `ProjectionRequestJson.Tweak(t)` 传入既有 Tweak 调用；`OnReset`/`OnReproject`/`OnTweak` 的 id/digest/placement、confirm=true、顺序均保持；`EnsureWritable` 的未就绪/未加载/未勾选确认/未选 placement 文案与判断顺序不变。
- 保留全部旧行为与旧文案：服务未就绪、空 id、加载失败、写失败、空 tweak、跳转提示、状态行、`_selectedPlacement` 在 Load 后不重置、LoadImpact 只有 issues 非空才改 ErrorText、HandleWrite 成功后 RefreshList + LoadProjection。
- 全部 ProjectionService 调用原样留在页面：`_svc.Projections.List()`、`Show(id)`、`Impact(id)`、`Show(_vm.GraphId)`、`Require().Tweak(...ProjectionRequestJson.Tweak(t)...)`、`Require().Reset(...)`、`Reproject(...)`。XAML 未改；22 个控件、13 个事件处理器与旧方法名保留（OnBack 仍在 PageBack.g.cs）。
- v6_30 静态锚点保留：页面注释含 `projection-show` / `projection-impact`，源码含 `affected`；XAML 的 AutomationProperties.Name/AccessKey/reproject 未动。

### 3) 测试与静态门

- 新增 `ProjectionViewTests.cs`（`Run(Check)`）：Listing/Detail/Impact/Write 全字段、对象数组过滤、原始奇数数组语义、非对象/非数组/null/缺键回退、S 文本语义（number/string/bool/object/null/中文引号）、旧 `GetValue<bool>()` 严格 true/false 语义（"true" 字符串、1、0、null 均不算）、ViewModel 状态与越界、WriteStatus/tweak 对象文本；`ProjectionTweakDraft` 空白排除/原值保留/emphasis 映射，`ProjectionRequestJson.Tweak` 与旧 BuildTweak 构造的 JsonObject `DeepEquals`；`TweakText` 与同一响应旧 `JsonNode.ToJsonString()` 逐字比对；文案逐字期望（列表/来源/placement/详情/影响面/issue/写回）。
- 新增 `app/tests/test_windows_projection_typed_view.py`（7 条静态门）：页面 JSON token/旧边 0；typed parser/text/VM/tweak 请求边界接线 + 全部服务调用；Domain UI-free 且旧节点类型只允许出现在 ProjectionRequestJson.cs；旧文案锚点；XAML 控件/事件/旧方法名/v6_30 锚点；Core 测试接线与覆盖锚点。
- Core 单测接线：`Program.cs` 在 RebuildViewTests 后追加 3 行 `// ... ProjectionPage ...` + `ProjectionViewTests.Run(Check);`（同一处只加这 3 行）。

## 验证证据（本机实跑，2026-12-25）

```
# Core 单测（含 ProjectionViewTests.Run）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# exit 0：已成功生成。 0 个警告 0 个错误（NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App）

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# 本轮后快照：json_object 1181→1167（页面 -16、ProjectionRequestJson +2，净 -14）；
# get_value_generic 234→230（页面 -4）；json_node 151 不变；max_member_block_lines 123 / member_blocks_ge_60 15 / member_blocks_ge_100 1 均不变。

# 新静态门
python -X utf8 -m pytest app/tests/test_windows_projection_typed_view.py -q --tb=short -p no:cacheprovider
# 7 passed in 0.28s

# 相关 V6 gate（V6-30 projection 全量 e2e + Studio 静态）
python -X utf8 -m pytest app/tests/test_v6_30_e2e.py -q --tb=short -p no:cacheprovider
# 12 passed in 10.44s

# 相关 Windows 静态 / UX / 构建契约门
python -X utf8 -m pytest app/tests/test_windows_projection_typed_view.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_states.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_q0_encoding.py app/tests/test_windows_ux_a11y.py app/tests/test_windows_ux_terms.py app/tests/test_windows_ux_design_gates.py app/tests/test_windows_ux_responsive.py app/tests/test_windows_i18n_resources.py app/tests/test_windows_a05_cancellation.py -q --tb=short -p no:cacheprovider
# 98 passed in 88.40s

# 旧文案回归比对（git show HEAD:ProjectionPage.xaml.cs 的字符串字面量）
# old unique literals: 133 missing: 0（对照 page+Domain+XAML+Service）
```

## 剩余 / 遗留

- 未做 WinUI 真机 UI smoke / 屏幕阅读器实测（本环境只做编译 + Core 单测 + 静态/e2e 门；XAML 未改，旧“未实跑”注记仍在）。
- 未 commit；未改 baseline/threshold、GATES/SELF_AUDIT/conftest/.github 测试列表；未 git reset。工作区中 GATES/SELF_AUDIT、其它 SUBAGENT 文件与并发改动不属于本任务。新静态门文件未加入 .github 的显式 pytest 列表（约束禁止改动，由 lead 统一收口决定是否登记）。
- A-02 其余页面不在本任务范围。

## 设计偏差 / 说明

- `ProjectionService.Tweak` 既有签名要求 JsonObject，服务不在可改面；因此新增 `ProjectionRequestJson` 作为 Domain 内唯一 tweak 请求节点边界（2 个 JsonObject token），页面本身 0 token。Domain 其余 6 文件 0 旧节点类型（0 JsonNode/JsonArray/JsonValue）。未额外引入 CoreResponse 包装：页面仍直接接收 CoreResponse 并交给 parser（允许保留 CoreResponse）。
- 旧页 `S` 由 `PageUi.S(JsonNode)` 改为 `ProjectionJson.NodeText(JsonElement?)`：缺失/null→空串，字符串原值，其它值 `JsonSerializer.Serialize` 紧凑文本；单测覆盖 number/bool/object/null/中文引号。旧页 `GetValue<bool>()` 由 `IsTrue`/`IsFalse` 替代，仅 JSON true/false 生效；对字符串/数字布尔旧代码会抛异常，新 parser 容错为 false，属有意放宽的形状容错（核心正常返回 JSON bool 时输出逐字一致）。
- 旧页 issues/changed_sources 的 `Select` 对数组内非对象项访问索引器可能抛异常；新 parser 保留全部数组条目并把非对象项读为空字段（issues 仍输出对应文本行），仅影响异常形状。展示列表（projections/sources/placements/affected）仍只收对象条目，与旧 `foreach ... is not JsonObject continue` 一致。
- 旧 `Short` 移到 `ProjectionPageText.Short`；`BuildTweak` 返回类型由 JsonObject 改为 ProjectionTweakDraft；`_placementIds` 由 List 改为 IReadOnlyList 快照；状态由页面字段移入 VM。页面可观察行为不变；单测锁定旧状态语义（失败不改状态、Load 不重置 SelectedPlacement）。
- Tweak 对象文本 `TweakText` 用 `JsonSerializer.Serialize(JsonElement)`；单测在同一 Detail 响应上与旧 `JsonNode.ToJsonString()` 比对相等。
- 未跑全仓 pytest / 全量 check12；仅跑上述受影响面、Core 单测、Release x64 构建、棘轮与新/相关 V6/Windows 静态门。
