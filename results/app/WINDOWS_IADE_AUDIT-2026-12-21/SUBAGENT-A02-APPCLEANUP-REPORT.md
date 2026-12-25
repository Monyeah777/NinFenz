# SUBAGENT-A02-APPCLEANUP-REPORT — A-02「JsonObject 退场」：App 层 4 文件 JSON 清零 + WorkspaceBundle typed Domain

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-26
- 范围：改 `app/windows/src/NFStudio.App/App.xaml.cs`、`MainWindow.ActionHistory.cs`、`Pages/PageUi.cs`、`Pages/WorkspaceBundlePage.xaml.cs`；`NFStudio.App.Core` 新增 `WindowPlacementStore.cs`、`ActionUndoInput.cs`、`Domain/WorkspaceBundle/{WorkspaceBundleViews,WorkspaceBundleJson,WorkspaceBundleViewParser,WorkspaceBundleText}.cs`；`ActionUndo.cs` 追加 typed 重载（旧 JsonElement 签名/行为保留）；`app/windows/tests/NFStudio.App.Core.Tests` 新增 3 个测试类 + `Program.cs` 追加 3 条接线（7 行）；新增 `app/tests/test_windows_workspacebundle_typed_view.py`；本报告。XAML / WorkspaceBundleService.cs / AppServices.cs 未改；未改 baseline/threshold、GATES/SELF_AUDIT/conftest、.github 测试列表；未 git reset/stash/checkout；未 commit。
- 结论：App 项目 124 个 .cs（排除 bin/obj）里 `System.Text.Json / JsonNode / JsonArray / JsonValue / JsonObject / JsonElement / JsonDocument / JsonSerializer / GetValue< / StructuredContent` 全部 0；4 个目标文件逐文件全部 0。Core 单测 PASS；MSBuild Release x64 0 error 0 warning；ratchet --check ok；相关 v6-59 / WindowPlacement / ActionUndo / WorkspaceBundle 测试全绿。

## 做了什么

### 1. App.xaml.cs → Core `WindowPlacementStore`（typed 窗口放置）

- 新增 `NFStudio.App.Core/WindowPlacementStore.cs`：`Load(path)`（缺失/读失败/坏 JSON → null）、`Parse(json)`（复刻旧 `GetProperty(x/y/w/h).GetInt32()` + `TryGetProperty(maximized) && GetBoolean()` 语义：字段类型不符/根非对象 → null，额外字段忽略，schema 不校验）、`Serialize(WindowBounds)`（与旧 `Dictionary<string,object?>` 序列化逐字一致：schema/x/y/w/h/maximized 顺序）、`Save(path,bounds)`（建目录 + AtomicFile 原子写）。
- `App.xaml.cs`：删 `using System.Text.Json;`；`LoadPlacement() => WindowPlacementStore.Load(PlacementPath)`；`SavePlacement` 改为 `WindowPlacementStore.Save(PlacementPath, new WindowBounds(pos.X, pos.Y, size.Width, size.Height, max))`。`ApplyPlacement` 的 Default/Clamp/Maximize、StartupDiag 标记、HookPlacement 500ms 防抖、两层 try/catch 与 `StartupDiag.WriteCrash(..., "swallowed")` 全部原样。`PlacementPath` 仍是 `<DataHome>/state/window.json`。

### 2. MainWindow.ActionHistory.cs → Core `ActionUndoInputFactory`（typed 输入工厂）

- 新增 `NFStudio.App.Core/ActionUndoInput.cs`：`ActionSessionRowView(session_id, updated_at, applied, undone)`、`ActionSessionListView`、`ActionUndoInputFactory.Sessions(CoreResponse)`（Result null → null，保持旧 `sessions.Result is null → Empty return true` 分支；否则 typed 会话表）、`Sessions(JsonElement)`、`Journal(sid, CoreResponse)`（仅 Ok && Result 非 null 才入列，与旧 `if (journal.Ok && journal.Result is not null)` 等价）。读取语义复刻旧 Str/Num：非字符串给空串、非数字给 0、double 截断 long。
- `ActionUndo.cs`：`CandidateSessionIds(JsonElement, int = DefaultMaxSessions)` 签名原样保留并委托 typed 解析；新增 `CandidateSessionIds(ActionSessionListView? sessions, int maxSessions)`（排序/过滤/Take 规则不变）。typed 重载的 `maxSessions` 故意不给默认值：旧测试 `CandidateSessionIds(default)` 在双默认值重载下 CS0121 二义，此形参让旧调用只命中 JsonElement 重载。`FromJournals(IEnumerable<ActionJournalInput>?)` 与整个 `ApplyEntry` 投影逻辑未动。
- `MainWindow.ActionHistory.cs`：删 `using System.Text.Json;`；`ReloadActionUndoState` 改走 `ActionUndoInputFactory.Sessions(sessions)` → `ActionUndoPlanner.CandidateSessionIds(sessionList, ActionUndoPlanner.DefaultMaxSessions)` → `svc.Journal(sid)` → `ActionUndoInputFactory.Journal(sid, journal)` → `ActionUndoPlanner.FromJournals(inputs)`。旧测试锚点 `ActionUndoPlanner.CandidateSessionIds(` / `ActionUndoPlanner.FromJournals(` / `svc.Sessions()` / `svc.Journal(sid)` / Undo/Redo(confirm=true) 全部仍在；不再出现 `sessions.Result` / `journal.Result`。

### 3. Pages/PageUi.cs → 无 JSON 的保留 API

- 删 `using System.Text.Json.Nodes;` 与 `S(JsonNode?)`、`Truth(JsonNode?)`（全 App 生产代码已无调用者：`grep \bS\(|\bTruth\(` 只剩 `xxxText.Truth(` 等 typed 调用）。文件未删除、未 git rm；保留 `Err(CoreResponse)` 与 `Back(Frame)` 共享实现（`GlobalUsings.cs` 的 `global using static` 与 `PageBack.g.cs` 48 处 `PageUi.Back(Frame)` 继续工作）。A-02 起旧 JSON 取值助手退场，各页走 Domain/* typed 文本边界。

### 4. WorkspaceBundlePage → Domain/WorkspaceBundle typed 读面 + 文案边界

新增 `app/windows/src/NFStudio.App.Core/Domain/WorkspaceBundle/`：

- `WorkspaceBundleViews.cs`：13 个 typed view — Missing（kind/ref/slot/reason/needed_by）、MissingSet（Present + RawCount + Items，用于复刻旧 `FillMissing(x as JsonArray?)` 的 null 时不设读屏名 / 空数组设名的差异与原始数组 Count）、File（role/root_path/path/bytes/digest）、Dependency（kind/ref/status/digest/needed_by）、Manifest（manifest_digest/project.id/name/order.id/files/dependencies/missing）、Export（全部摘要字段 + CompleteText 与 CompleteTruth 双语义）、Verify（OkText 与 OkTruth 双语义 + 各计数文本 + issues/missing）、VerifyIssue（code/path/message/fix）、Show（bundle_id/source/import_status/manifest）、ListEntry、Invalid、List（CountText/ListDigest/Bundles/Invalid/InvalidCount 原始数组长度）、Import（摘要字段 + Missing + NextSteps 文本列表）。
- `WorkspaceBundleJson.cs`：CoreResponse → JsonElement 唯一读边界（`Root` 只认对象；`NodeText/Text` 复刻旧 PageUi.S：null/缺失为空、字符串原文、其它紧凑 JSON；`Compact` 复刻 `included_roles?.ToJsonString() ?? ""`（字符串带引号）；`Truth` 复刻 PageUi.Truth：JSON true 或大小写不敏感字符串 true；`ArrayItems` 保留全部元素；`ArrayCount` 原始长度）。不使用旧节点类型。
- `WorkspaceBundleViewParser.cs`：`Export/Show/Verify/List/Import(CoreResponse)` 五个 parser，result 非对象 → null（页面用 `?? new XxxView()` 走旧空值展示分支，不改变旧行为）。字段级容错：缺键/非对象 → 空串；manifest 非对象/缺失 → 空 manifest；数组元素含 null/非对象 → 空字段 view（old null 元素行为一致，非 null 标量由旧崩溃改为容错）；`next_steps` 仅数组才逐项取文本。
- `WorkspaceBundleText.cs`：旧页全部展示文案逐字搬运 — MissingLine、MissingListLabel、ExportSummary、ExportContinue（complete→Truth 分支）、Show（旧 StringBuilder.AppendLine 文本：换行与末尾换行一致）、ShowLabel、Verify、VerifyFailureNote、VerifyLabel、ListBundleLine、ListInvalidLine、ListSummary、ListLabel、ImportSummary、ImportContinue（status=="ready" 才拼 next_steps，incomplete 明确未就绪/不可续跑）。
- `WorkspaceBundlePage.xaml.cs`：删 `using System.Text.Json.Nodes;`、`using System.Linq;`、`StructuredContent` 与全部节点读写；`FillMissing(WorkspaceBundleMissingSet)`；5 个操作入口改为 `WorkspaceBundleViewParser.X(r) ?? new XxxView()` + `WorkspaceBundleText.*`。`WorkspaceBundleService` 调用（Export/Import/ShowZip/ShowImported/VerifyZip/VerifyImported/List）与入参形态原样；5 个服务未就绪分支、5 个 `!r.Ok` 失败分支、show/verify 空 zip+bid 分支、`OnPageKeyDown`/`OnZipKeyDown`、`OnClear`/`OnHelp`/`ShowError`/`ClearErrors`、全部控件名与 AutomationProperties 锚点保留。XAML 未改。

### 5. 测试

- `app/windows/tests/NFStudio.App.Core.Tests/WorkspaceBundleViewTests.cs`：Json 文本语义对照旧 `LegacyS/LegacyTruth`（11 种 JSON + 13 种 truth 输入）、Export/Show/Verify/List/Import 解析与旧页文案逐字对照（含 included_roles 顺序、AppendLine 末尾换行、外部依赖过滤、raw Count 含非对象条目、next_steps 非字符串/缺失/非数组）、空 typed view 对照 c=null 旧输出、非对象/空 result → null。
- `WindowPlacementStoreTests.cs`：与旧 Dictionary 序列化逐字对照、Save/Load roundtrip（maximized true/false）、无临时文件残留、缺失文件→null、9 种旧 GetProperty/GetInt32/GetBoolean 会拒绝的坏 JSON→null、额外字段忽略、schema 不校验、null maximized→null、Parse 后 WindowPlacement.Clamp 组合。
- `ActionUndoInputTests.cs`：typed 候选 id 与旧 JsonElement 调用逐 cap（0..5）相等、排序/截断、null result→null、非对象/缺 sessions/非数组→空、Str/Num 边界（string id、负值、double 截断、字符串数字、null、非对象项）、Journal Ok/Result 语义与 SerializeToElement 逐字对照、端到端 sessions→保选→journal→FromJournals 选最新 applied 会话。
- `Program.cs` 仅追加 3 条 `.Run(Check)` 接线（+注释）。
- `app/tests/test_windows_workspacebundle_typed_view.py`（9 条静态门）：全 App 124 个 .cs 的 forbidden token 全 0；PageUi 只留 Err/Back；WindowPlacementStore / ActionUndoInputFactory 在 Core 且有旧语义锚点；WorkspaceBundlePage 无 JSON 且走 parser/text、服务调用/错误分支/控件/事件/无障碍/v6_59 锚点保留；Domain UI-free 且旧节点类型 0；文案锚点；Core 测试接线与覆盖标签。

## 验证证据（本机实跑，2026-12-26）

```
# 目标 token 前后（git HEAD → 工作区，逐文件计数）
App.xaml.cs:                System.Text.Json 1→0, JsonDocument 1→0, JsonSerializer 1→0
MainWindow.ActionHistory.cs: System.Text.Json 1→0, JsonElement 1→0, JsonSerializer 2→0
PageUi.cs:                  System.Text.Json 1→0, JsonNode 2→0, JsonValue 1→0, GetValue< 3→0
WorkspaceBundlePage.xaml.cs: System.Text.Json 1→0, JsonArray 18→0, StructuredContent 5→0
# App 项目合计（124 个 .cs，排除 bin/obj）：System.Text.Json 4→0, JsonNode 2→0, JsonArray 18→0, JsonValue 1→0,
#   JsonObject 0→0, JsonElement 1→0, JsonDocument 1→0, JsonSerializer 3→0, GetValue< 3→0, StructuredContent 5→0

# Core 单测（含 WorkspaceBundleViewTests / WindowPlacementStoreTests / ActionUndoInputTests）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# MSBuild Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成 NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App；0 个警告，0 个错误（exit 0）

# 新静态门
python -X utf8 -m pytest app/tests/test_windows_workspacebundle_typed_view.py -q --tb=short -p no:cacheprovider
# 9 passed

# 相关 v6 / WindowPlacement / ActionUndo / WorkspaceBundle 测试（含新静态门 + v6-59 + undo + ratchet + csharp coverage ...）
python -X utf8 -m pytest app/tests/test_windows_workspacebundle_typed_view.py app/tests/test_windows_ux_undo.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_ux_p2_help.py app/tests/test_windows_ux_p2_screenshot.py app/tests/test_windows_a05_cancellation.py app/tests/test_v6_59_e2e.py -q --tb=short -p no:cacheprovider
# 90 passed in 24.69s

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# 当前快照：json_object 1052(=baseline 1052), json_node 134(136→134), get_value_generic 53(56→53),
#   max_member_block_lines 123(=), member_blocks_ge_60 14(=), member_blocks_ge_100 1(=),
#   async_void 0, null_forgiving 0, empty_catch 0, cancellation_token 26
# 新增的 Core 文件没有 >=60 行 member block，没有新增 JsonObject/JsonNode/GetValue< 计数（json_node/get_value_generic 仅下降）。

# 全 Windows 静态 pytest 复核
python -X utf8 -m pytest app/tests -k windows -q --tb=short -p no:cacheprovider
# 631 passed, 1 failed — 唯一失败 test_windows_gates_freshness.py：stale GATES.head / SELF_AUDIT.head
#   （都是 b0244911f6b2177caddd0f6b78ab73ebb842e0f6 != git HEAD 61229272d6a7f76f93c5a9b0c9aae50cecb6dc0f）；
#   这两个文件在开工前就已被其他会话修改（git status 初始即 M），本任务未触碰，失败与本次改动无关。
```

## 剩余 / 遗留（如实）

- App 项目**任务要求的 token 集**全 0；但 App 其他页面仍有 4 处 `.ToJsonString()`/`Result?.ToJsonString()` 调用（`AgentPage.xaml.cs:22`、`IncrementalPage.xaml.cs:18`、`MigrationPage.xaml.cs:19/28`），以及 `ModelJson`/`SpecJson` 等 typed 结果上的告示文本属性名。这些不在本次 4 文件与指定 token 集内，未改；若下一轮要求 App 内 `.ToJsonString()` 归零，需要另行把这几页纳入 typed 化。
- `ActionUndo.cs` 是既有 App.Core 文件，本轮为满足既有静态锚点（`MainWindow.ActionHistory.cs` 必须出现 `ActionUndoPlanner.CandidateSessionIds(`）加了 typed 重载并把 JsonElement 重载委托给它（16 行 diff）；未新增 JSON 节点类型引用。不属于“新文件”，特此列明。
- 未做 WinUI 真机 UI smoke / 屏幕读屏器实测（本环境只做 MSBuild + Core 单测 + 静态/e2e 门；XAML 未改）。
- 新静态门未登记进 .github 的显式 pytest 列表（按约束不动测试列表），需 lead 统一收口时决定。
- `app/tests/test_windows_gates_freshness.py` 仍红（GATES/SELF_AUDIT head 过期，开工前既有改动）；未触碰 GATES/SELF_AUDIT。
- 未 commit；工作区根目录其它未跟踪临时物与 `app/results/GATES.json` / `SELF_AUDIT.json` 的既有修改不归本任务。

## 设计偏差

- 旧页数组遍历（`foreach (var x in arr)` + `x?["field"]`）对 null 元素会输出空字段行、对非 null 标量会抛异常；typed 解析统一保留全部元素并为非对象条目产出空字段 view（与旧 null 行为一致，比旧标量行为更容错），同时用 `RawCount`/`InvalidCount` 保留旧 `as JsonArray)?.Count` 的原始长度（含非对象条目）。
- `PageUi.S/Truth` 不是改成新签名的“保留 API”，而是直接退场（全 App 无生产调用者）；`Err/Back` 保留。若后续有外部调用方需另行加 deprecated 转发。
- `ActionUndoPlanner.CandidateSessionIds(ActionSessionListView?, int)` 的 `maxSessions` 无默认值（避免旧 `CandidateSessionIds(default)` 二义性 CS0121），壳层显式传 `ActionUndoPlanner.DefaultMaxSessions`。
- `WindowPlacementStore.Serialize` 仍在 Core 内部用 `Dictionary<string, object?>` + `JsonSerializer` 生成与旧 SavePlacement 逐字一致的 JSON（不是 DTO attribute 序列化），以避免字段顺序/转义漂移；System.Text.Json 依赖只在 Core。
- `ActionUndoInputFactory.Sessions(CoreResponse)` 用 `response.Result is null → null表` 区分“无 result”（旧空态分支）与“有 result 但无可用会话”（空列表）；非对象/缺 sessions/非数组→空列表，与旧 `CandidateSessionIds` 等价。
