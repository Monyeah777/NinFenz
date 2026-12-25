# SUBAGENT-A02-CARD-REPORT — A-02「JsonObject 退场」：CardPage typed view / parser / VM

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-25
- 范围：仅 `app/windows/src/NFStudio.App/Pages/CardPage.xaml.cs`；新增 `app/windows/src/NFStudio.App.Core/Domain/Card/**`（7 文件，692 行）；新增 `app/windows/tests/NFStudio.App.Core.Tests/CardViewTests.cs` + `Program.cs` 追加 `CardViewTests.Run(Check)` 3 行；新增 `app/tests/test_windows_card_typed_view.py`；本报告。未改 CardPage.xaml、CardService.cs、baseline/threshold、GATES/SELF_AUDIT/conftest/测试列表；未 git reset/stash/checkout；未 commit。工作区另有并发 agent 的 StartPage/Domain/Start、GATES.json、SELF_AUDIT.json 等改动，未触碰；`Program.cs` 里并发 Start 的 3 行接线原样保留。
- 结论：CardPage 全部 JSON 读面切到 typed Domain/Card 的 view/parser/text/VM；页面 JSON token 清零（JsonObject 31→0、JsonArray 17→0、JsonNode 0→0、JsonValue 0→0、GetValue< 2→0、System.Text.Json 1→0、ToJsonString 0→0）；页面 328→241 行。Domain 自身除 `CardRequestJson.cs` 的 2 处 `JsonObject`（构造 card-tweak 请求对象，既有 `CardService.Tweak` 签名要求）外无 JSON 节点类型。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/Card/`，新增 692 行）

- `CardViews.cs`（173 行）：全部 typed view —— `CardListView/CardListDeckView/CardPendingCountsView`、`CardRuleView/CardRuleDetailView`、`CardDeckView`（含 `SourceGraphId`/`Historical`/`Cards`/`Issues`/`PendingSummary`/`Pending`）、`CardItemView`（rationale/tweak/source_refs/digests）、`CardRationaleView`、`CardTweakView`（字段 + `RawJson`）、`CardSourceRefView`、`CardIssueView`、`CardDiffView` 及 summary/added/removed/changed 子视图（changed 只保留旧代码读取的 `FirstSourceRef`＝`source_refs[0]` 为 object 时）、`CardWriteView`（PreviousDeckDigest、ChangedCount/AddedCount/RemovedCount、Untouched、DeckDigest、Already、Diff）。字段沿用旧 `PageUi.S(...)` 文本语义（缺失/JSON null 为空串、数字/布尔/对象/数组取紧凑 JSON 文本）。
- `CardJson.cs`（75 行）：旧 `S(...)` 的 typed 等价物 —— `Root(CoreResponse)`（`JsonSerializer.SerializeToElement`，非 object 返回 null → 页面沿用旧 `Err`）、`NodeText`、`Read`、`Property`、`Object`、`Truth`（严格 JSON true，复刻旧 `GetValue<bool>() == true`）、`ObjectItems`（跳过非 object，同旧 `if (x is not JsonObject) continue`）、`ArrayCount`（原始数组长度，复刻旧 `.Count`）、`Compact`（复刻旧 `ToJsonString()` 的紧凑 JSON）。仅用 `JsonElement`/`JsonSerializer`。
- `CardViewParser.cs`（226 行）：核心响应 → typed view 的唯一边界：`List / Rule / Show / Diff / Write` 五个入口；补全页面旧读取的所有嵌套字段：`decks[].pending.*`、`rule.{order,cover,body,source_footnote}`、`deck.source_graph.id`、`cards[].{rationale.*,tweak.*,source_refs[].*,source_digest,base_digest,render_digest,tweak_digest}`、`issues[]`、`pending_summary.*`、`pending.{summary,added,removed,changed,before,after,source_refs[0],before_digest,after_digest,diff_digest}`、写响应 `previous_deck_digest/changed/added/removed/untouched/deck_digest/already/diff`。根不是 object 返回 null（旧页面 Err 分支）；数组只取 object 条目。
- `CardPageText.cs`（104 行）：旧页面展示文案逐字搬运 —— `Short`、`DeckLine`、`ListStatus`、`RuleStatus`、`CardTag`（[OUTDATED]/[INVALID]/[REMOVED]/[fresh]）、`CardLine`（body 换行→" / "、48 字截断、tweaked 文字）、`DeckDigestLine`（含 historical snapshot）、`IssuesText`（→ 修复）、`LoadedStatus`（outdated 时 pending 摘要）、`CardDetail`（rationale/source_refs/tweak RawJson/digest 行）、`DiffLines`（[ADDED]/[REMOVED]/[CHANGED]/[UNCHANGED]，changed 的 before/after/before_digest/after_digest/source=path）、`DiffStatus`、`WriteStatus`（already 幂等后缀）。
- `CardTweakDraft.cs`（30 行）：旧 `BuildTweak` 的 typed 输入 —— `FromInputs(title, body, prefix, suffix, emphasisIndex)`（空白不入请求、原值不 Trim、SelectedIndex 1→strong / 2→em / 其余不传）、`IsEmpty` 等价旧 `t.Count == 0`。
- `CardRequestJson.cs`（20 行）：typed draft → card-tweak 请求对象的唯一边界（`new JsonObject()`，字段顺序/空白过滤与旧 `BuildTweak` 一致）。
- `CardPageViewModel.cs`（64 行）：`CardCall<T>`（typed `Value` + 原 `CoreResponse` 信封）与 `CardPageViewModel`：List / RuleShow(id) / Show(id) / Diff(fromId, fromDigest, toId, toDigest) / Reproject(id, confirm, expectDeckDigest) / Tweak(id, cardId, draft, confirm, expectDeckDigest) / Reset(id, cardId, confirm, expectDeckDigest)。参数与旧调用逐字一致，原样转发 CardService。

### 2) 页面接入（只改 `CardPage.xaml.cs`；328 → 241 行）

- 删除 `using System.Text.Json.Nodes;`、旧 `_cards` 的 `JsonObject` 列表、`_lastDiff` 的 `JsonObject?`、旧 `BuildTweak()`；改为 `using NFStudio.App.Core.Domain.Card;`、`CardPageViewModel? _vm`、`List<CardItemView> _cards`、`CardDiffView? _lastDiff`；OnNavigatedTo 构建 `_vm = new CardPageViewModel(_svc.Cards)`。
- 全部 XAML 事件处理器名称/签名、控件名与 XAML 未改：OnRefresh/OnLoad/OnRule/OnDeckSelected/OnDeckKeyDown/OnCardSelected/OnCardKeyDown/OnReproject/OnDiff/OnTweak/OnReset（OnBack 仍由生成的 PageBack.g.cs 提供）与 `IdFromSelection/EnsureWritable/LoadDeck/RefreshList/ShowSelectedCard/RenderDiff/HandleWrite`。
- 旧行为分支保留：服务未就绪文案（`_svc.Cards is null || _vm is null`）、`res.Value is not { } ...` → `Err(res.Response)`、列表空/非 object 根、加载失败、issues 显示、pending/outdated 摘要、tweak 空输入提示、确认勾选闸、reset/reproject 先加载闸、Diff history→当前 与 pending 差异文案、写后 RefreshList+LoadDeck+RenderDiff、already 幂等提示。
- 旧文案全部保留：脚本对比 `git show HEAD:CardPage.xaml.cs` 的全部唯一字符串字面量 181 条 → 新 page + Domain/Card 缺失 **0**。V6-31 静态 anchor（`Show(`/`Reproject(`/`Tweak(`/`Reset(`/`RenderDiff`/`rationale`/四种 [CHANGED]/[ADDED]/[REMOVED]/[OUTDATED] 等）与 V6-30/V6-26 数据根说明保留；读屏/键盘/AccessKey 文案在 XAML，未改。
- 服务调用保持：页面仍取 `_svc.Cards` 做可用性判断并构造 VM；7 个操作全部由 VM 原样转发 CardService（`_service.List()/RuleShow(id)/Show(id)/Diff(...)/Reproject(...)/Tweak(...)/Reset(...)`）。

### 3) 测试与静态门

- `CardViewTests.cs`（311 行，`CardViewTests.Run(Check)`）：`CardJson` 语义（字符串/数字/布尔/null/缺失/对象/数组、truth 严格、ObjectItems/ArrayCount 跳非数组）、List/Rule（pending 缺失、rule 缺失细节、旧文案）、Show（object-only cards/issues、rationale/tweak/source_refs、RawJson 紧凑、历史 snapshot、LoadedStatus outdated/fresh、CardTag 四态、48 字截断、CardDetail、Short）、Diff/Write（before/after、source_refs[0] 仅 object、before/after_digest、[ADDED]/[REMOVED]/[CHANGED]/[UNCHANGED]、DiffStatus、写计数原始数组长度、already 严格 true、WriteStatus、Diff 子视图）、TweakDraft/RequestJson（空白过滤、不 Trim、emphasis 映射、字段省略、空对象）、非 object/无 result 全解析器 null 与空对象默认回退。
- `test_windows_card_typed_view.py`（6 条静态门）：Domain 7 文件/API 形状；页面零 JSON token 且非请求边界 Domain 零节点类型（CardRequestJson 仅允许 JsonObject 请求构造）；页面走 typed VM/parser/text 与旧 handler 接线；旧文案/V6 锚点；XAML 事件集合 12 个/控件名；Core 测试接线。

## 验证证据（本机实跑，2026-12-25）

```
# Core 单测（含 CardViewTests.Run）
dotnet run --project app\windows\tests\NFStudio.App.Core.Tests\NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成：NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# 当前 collect（含其他并发页面迁移）：json_object 1488→1434、json_node 164→163、get_value_generic 244→241；max_lines 123→123、ge_60 18→18、ge_100 1→1；null_forgiving 0、async_void 0、cancellation_token 26 未降。
# 本任务自身：CardPage JsonObject 31→0、JsonArray 17→0、GetValue< 2→0、System.Text.Json 1→0；Domain/Card 仅 CardRequestJson.cs 2 处 JsonObject（请求构造）；字符串字面量 181/181 保留。

# 新静态门 + 相关 V6 gate（V6-31 studio static）
python -X utf8 -m pytest app/tests/test_windows_card_typed_view.py app/tests/test_v6_31_e2e.py -q --tb=short -p no:cacheprovider -k "test_windows_card_typed_view or studio_static"
# 7 passed, 10 deselected in 1.22s（新静态门 6 passed + V6-31 test_s4_registry_consent_and_studio_static 1 passed）

# V6-31 卡片全量 e2e（真实 core）
python -X utf8 -m pytest app/tests/test_v6_31_e2e.py -q --tb=short -p no:cacheprovider
# 11 passed in 10.31s

# Windows 全量静态门
python -X utf8 -m pytest app/tests/test_windows_card_typed_view.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_states.py app/tests/test_windows_ux_design_gates.py app/tests/test_windows_a05_cancellation.py -q --tb=short -p no:cacheprovider
# 71 passed in 8.54s
```

## 设计偏差 / 说明

- **Domain 唯一 JSON 节点边界**：既有 `CardService.Tweak(string id, string cardId, JsonObject tweak, ...)` 仍要求 `JsonObject`，服务文件不在本任务可改面（只可新增 Domain 文件）。因此新增 `CardRequestJson.Tweak(CardTweakDraft)` 作为 typed draft → 请求对象的唯一构造点（2 处 `JsonObject`），页面与其余 Domain 文件零节点类型。原页面的 31 处 `JsonObject` 仍全部退场；仓库整体 `json_object` 下降。
- 数组条目只取 object（复刻旧卡片/列表/deck/diff/changed 循环的 `is not JsonObject ? continue`）；`issues` 旧代码直接 `issues.Select(i => i?["code"]...)` 未过滤杂项，本实现仅对 object issues 展示，属畸形输入边界差异（正常响应不受影响，见单测）。
- `historical`/`already` 的旧读法是 `GetValue<bool>() == true`（非布尔会抛）；typed 实现统一用严格 JSON true（`CardJson.Truth`），仅畸形输入时由抛异常变为按 false 处理；与 Recipe 的 `Truth` 语义一致。
- `CardDiffChangedView.FirstSourceRef` 只保留旧代码真正读取的 `source_refs[0]`（且必须是 object）；其余 source_refs 不进入 changed 视图（旧代码未使用）。
- `_lastDiff`/`_cards` 由节点对象改为 typed `CardDiffView`/`CardItemView`；Diff/Show 的旧对象回退（`as JsonObject ?? new JsonArray()`）由 parser 的空集合默认值复刻。
- 未跑 WinUI 交互式 UI smoke（本环境仅做静态契约 + x64 构建 + Core 单测 + V6-31 e2e）；未改 XAML 与 resw。

## 剩余 / 遗留

- 本任务范围内无遗留。仓库既有 GATES/SELF_AUDIT 收口字段与并发其他页面（StartPage 等）的改动不在本任务范围，未触碰；未 commit。
