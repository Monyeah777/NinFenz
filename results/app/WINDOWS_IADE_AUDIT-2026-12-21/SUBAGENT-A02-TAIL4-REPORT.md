# SUBAGENT-A02-TAIL4-REPORT — A-02「JsonObject 退场」：HumanConfirmPage / ReadingSetPage typed view / parser / VM

- Timeline：tree=tree-8e24d54d8f5d9ac3 · task=a-02
- 日期：2026-12-26
- 范围：修改 app/windows/src/NFStudio.App/Pages/HumanConfirmPage.xaml.cs（261→259 行）与 app/windows/src/NFStudio.App/Pages/ReadingSetPage.xaml.cs（237→239 行）；新增 app/windows/src/NFStudio.App.Core/Domain/HumanConfirm/**（5 文件、558 行）与 Domain/ReadingSet/**（4 文件、603 行）；新增 app/windows/tests/NFStudio.App.Core.Tests/HumanConfirmViewTests.cs（436 行）、ReadingSetViewTests.cs（411 行）并在 Program.cs 追加 6 行接线；新增 app/tests/test_windows_humanconfirm_typed_view.py（371 行、6 条静态门）、test_windows_readingset_typed_view.py（364 行、6 条静态门）；本报告。未改 XAML / HumanConfirmationService.cs / ReadingSetService.cs / AppServices.cs / MainWindow；未改 baseline/threshold、GATES / SELF_AUDIT / conftest、.github 测试列表；未 git reset/stash/checkout；未 commit。Program.cs 中其余并发 agent 的接线未触碰。
- 结论：两页的 JSON 节点读取全部退场（各自 JsonObject / JsonNode / JsonArray / JsonValue / GetValue< / System.Text.Json 均为 0），全部走 Domain/<Page> 的 typed view + parser + ViewModel；HumanConfirm 的 subjects 请求对象经 Domain/HumanConfirm/HumanConfirmPayloads 薄边界交给既有服务签名。XAML 未改；两页所有既有服务调用、入参次序、分支文案、AutomationProperties、键盘处理与 v6_54 / v6_56 静态锚点保留；旧页所有唯一字符串字面量在 page+Domain 中可找到（Human 147/147、ReadingSet 153/153）。

## 做了什么

### Domain/HumanConfirm（5 文件、558 行）

- HumanConfirmText.cs（89 行）：CoreResponse → JsonElement 的唯一读边界（JsonSerializer.SerializeToElement；只用 JsonElement / JsonValueKind，不使用旧节点类型）。Root 只接对象；Text 复刻旧 PageUi.S；Truth 复刻旧 PageUi.Truth（bool true 或字符串 "true" 大小写不敏感）；Object / ArrayItems（保留全部元素，含非对象项）/ ArrayCount（原始长度）/ FirstText（旧 confirmation_ids[0] 后 S 的语义）逐项等价。
- HumanConfirmViews.cs（164 行）：typed view — HumanConfirmPrincipalView、HumanConfirmSubjectView、HumanConfirmOperationView、HumanConfirmConfirmationView、HumanConfirmBatchView、HumanConfirmInvalidView、HumanConfirmVerifyIssueView、HumanConfirmVerifyView、HumanConfirmListView、HumanConfirmGateConfirmationView、HumanConfirmGateSubjectView、HumanConfirmGateSummaryView、HumanConfirmGateView、HumanConfirmGateApplyView。文本字段一次读定为 S 语义字符串；Gate.AllowedValue / Verify.OkValue / List.OkValue 保留旧 Truth 分支布尔；Gate.Summary 非对象为 null；Operation.FirstConfirmationId 复刻 confirmation_ids[0] 的 S 文本。
- HumanConfirmViewParser.cs（190 行）：6 个入口 — Operation(confirm·batch) / Confirmation(show) / Verify / Listing(list) / Gate / GateApply。Result 非对象/不可序列化/Error envelope/parse 异常 → null（页面沿用旧失败分支/空视图）。Operation.Subjects 用 ParseWrappedSubject 复刻旧页 `s["subject"] ?? s`（subject 存在且非 null 用包裹对象，否则读自身）；数组全部逐项转 view（非对象/null 读空字段）；Gate.Reasons 取旧 S() 文本（reasons 数组的紧凑 JSON）。
- HumanConfirmPageViewModel.cs（66 行）：记录最近成功回调的 LastOperation / LastConfirmation / LastVerify / LastList / LastGate / LastGateApply；Accept* 替换节奏保存，null 参数抛 ArgumentNullException，Clear 清空。不接触 JSON / XAML / 服务，不保留原始响应。
- HumanConfirmPayloads.cs（49 行）：typed 草稿 HumanConfirmSubjectDraft + 唯一 JSON 节点请求边界（既有 HumanConfirmationService.Batch/Gate/GateApply 签名要 JsonObject/JsonArray）。Subject(kind,id,digest) 复刻旧 SingleSubject（kind/id Trim 后必填、digest Trim 后即使为空也进对象、由核心拒 NF-HC-004）；Subjects 复刻 `new JsonArray { sub }`；ParseSubjects 复刻 OnBatch 的 `JsonNode.Parse(text) as JsonArray`（语法错误/非数组/空文本 → null）；Digests 复刻按 \n \r , 空格 RemoveEmptyEntries 后 Trim、非空才收。

### Domain/ReadingSet（4 文件、603 行）

- ReadingSetText.cs（94 行）：同型 CoreResponse → JsonElement 读边界；Text/Truth/Object/ArrayItems/ArrayCount 同旧 PageUi.S / Truth / as 对象 / is 数组 / Count；新增 Compact 复刻旧页 Arr(JsonNode?)（缺失或 JSON null → "[]"，其它 → ToJsonString 等价的紧凑 JSON）。
- ReadingSetViews.cs（214 行）：typed view — ReadingSetItemView、ReadingSetSkippedView、ReadingSetTokenEstimateView、ReadingSetRouteIndexView、ReadingSetView、ReadingSetIssueView、ReadingSetVerifyView、ReadingSetSetSummaryView、ReadingSetInvalidView、ReadingSetListView、ReadingSetGateCountsView、ReadingSetGateMissingView、ReadingSetGateView、ReadingSetCitationView、ReadingSetCitesView、ReadingSetOperationView。MatchedRoutes / Cited / Unused / Counts 保留旧 Arr 文本；TokenEstimate / RouteIndex / Counts 非对象为 null；InvalidCount 保留旧原始数组长度；OkValue / AllowedValue 保留旧 Truth 分支。
- ReadingSetViewParser.cs（229 行）：6 个入口 — Set(build·show) / Verify / Listing(list) / Gate / Cites / Operation(save·attach)。字段读取复刻旧页下标 + S/Truth/Arr/as 对象/数组遍历语义；不重算任何 digest/状态，不调用服务、不碰 UI。
- ReadingSetPageViewModel.cs（66 行）：记录 LastSet / LastVerify / LastList / LastGate / LastCites / LastOperation；Accept* 替换保存，null 参数抛 ArgumentNullException，Clear 清空。不接触 JSON / XAML / 服务。

### 修改的两页

- HumanConfirmPage.xaml.cs：删除 using System.Text.Json.Nodes 与全部 JSON 节点助手；新增 using Domain.HumanConfirm 与 `private readonly HumanConfirmPageViewModel _vm = new();`。SingleSubject() 改为 HumanConfirmSubjectDraft?（经 HumanConfirmPayloads.Subject）；OnBatch 的 subjects 解析与 digest 切分迁入 HumanConfirmPayloads；Gate/GateApply 的 subjects 数组改经 HumanConfirmPayloads.Subjects(sub)。Confirm / Batch / Gate / GateApply / Show / Verify / List 全部改吃 typed view + parser 结果，并写入 _vm。旧 Output 拼装逐字保留（仅 S(c?[..]) 替换为 typed 字段 / 空值回退），失败分支、7 个「服务未就绪」分支、确认/批量/门判定/放行/复核/列表文案与 AutomationProperties.SetName 未改。
- ReadingSetPage.xaml.cs：删除 using System.Text.Json.Nodes、using System.Linq 与 Arr(JsonNode?) 助手；新增 using Domain.ReadingSet 与 ViewModel 字段。OnBuild / OnShow / OnVerify / OnList / OnGate / OnCites / OnSave / OnAttach 全部改吃 typed view + parser 结果。AddItemLine 改吃 ReadingSetItemView；token_estimate / route_index / counts 改空值回退（null → ""，等价旧 S(null)）；matched_routes / cited / unused / counts 改吃 parser 已算好的 Compact 文本；allowed / ok 用 AllowedValue / OkValue 复刻旧 Truth 分支，展示仍用 c.Allowed / c.Ok 的 S 文本。8 个「核心服务未就绪」分支、所有服务调用入参、失败文案、按钮与列表文案、Help 切换、AutomationProperties 未改。

### 关键语义保持

- S 语义：缺失/JSON null → ""；字符串原文；数字/布尔/对象/数组 → 紧凑 JSON 文本。Text 与旧 PageUi.S 对 9 类 JSON 值逐一对照；Truth 与旧 PageUi.Truth 对 13 类 JSON 值逐一对照（含 "TRUE"/"True"、数字 1、空串）。
- Arr 语义：ReadingSetText.Compact 与旧页 Arr 对 null / JSON null / 数组 / 对象 / 字符串 / 数字 / 布尔逐一对照（null → "[]"，对象保留属性顺序）。
- Human OnConfirm：`confirmation_ids[0]` → FirstConfirmationId（缺失/非数组/空数组为空串，非字符串项按 S 文本，如 7 → "7"）；principal 缺失/非对象 → Principal 全空字段（展示与旧 S 一致）。
- Human OnBatch：subjects 回执项同时兼容裸 subject 与带 subject 包裹；batch 的 subject_digests 计数取数组长度（含非对象项）。
- Human OnVerify：展示 ok 用 S 文本，分支仍按旧 `ok == "true"` 字符串比较（未改成 Truth），issues 数取原始数组长度（全部转 view，含非对象项）。
- Human OnList：批次计数用 Batches.Count（旧 `batches as 数组 .Count`）；invalid 行 / 文案 / !OkValue 的 tamper fail 分支与旧页一致；Confirmations 的 id/principal/at/reason/method/subject 读取同旧。
- Human OnGate：reasons 仍为 S 文本（数组 → 紧凑 JSON）；summary 缺失/非对象 → 三个字段空串；state 四分支标签与旧一致；confirmations 行与 ai_origin/reason 文本一致。
- ReadingSet OnBuild：token_estimate 仅在是对象时非 null（旧 `as JsonObject`）；required_tokens/optional_tokens/total 缺失回退空串；items/optional/skipped 计数与行序一致；skipped 行字段一致。
- ReadingSet OnGate：allowed 展示用 S 文本、分支用 Truth；counts 非对象 → 全空串；missing + issues 行序与 fallback 文案一致；allowed=false 仍 ShowError(r)；cites 的 ok 同理。
- ReadingSet OnCites：isArr 判读仍看 raw.StartsWith("[")；空串/入参次序未改；cited/unused/counts 为旧 Arr 文本；citations 四字段 + issues 行同旧。
- ReadingSet OnSave / OnAttach：与旧页相同字段读取、相同回填 SetIdInputBox（Save）与 BuildSummaryText/GateStatusText 文案；null 字段（如 previous_reading_set_id）经 S 语义为空串。

## 验证证据（本机实跑，2026-12-26）

```
# Core 单测（含新增 HumanConfirmViewTests / ReadingSetViewTests）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成 NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误（exit 0）

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# 最终快照（含并发 agent 改动）：json_object 1052、json_node 136、get_value_generic 56、ensure_calls 102、
# async_void 0、null_forgiving 0、empty_catch 0、max_member_block_lines 123、member_blocks_ge_60 14、member_blocks_ge_100 1

# 新静态门 + 相关 v6 / Windows 静态门
python -X utf8 -m pytest app/tests/test_windows_humanconfirm_typed_view.py app/tests/test_windows_readingset_typed_view.py app/tests/test_v6_54_e2e.py app/tests/test_v6_56_e2e.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_states.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_i18n_lint.py -q --tb=short -p no:cacheprovider
# 88 passed in 20.92s（含新静态门 12 条；test_v6_54_e2e / test_v6_56_e2e 各 12 条）

# 新静态门单独复跑
python -X utf8 -m pytest app/tests/test_windows_humanconfirm_typed_view.py app/tests/test_windows_readingset_typed_view.py -q --tb=short -p no:cacheprovider
# 12 passed in 0.43s

# git diff --check（两页 + Program.cs）exit 0；新文件无尾随空白
git diff --check -- app/windows/src/NFStudio.App/Pages/HumanConfirmPage.xaml.cs app/windows/src/NFStudio.App/Pages/ReadingSetPage.xaml.cs app/windows/tests/NFStudio.App.Core.Tests/Program.cs

# 自检：旧页唯一字符串字面量 → page+Domain 缺失 0（Human 147/147，ReadingSet 153/153）
# 自检：page JSON token：Human JsonObject 2→0 / JsonNode 1→0 / JsonArray 12→0 / JsonValue 0→0 / GetValue< 0→0 / System.Text.Json 1→0；
#                  ReadingSet JsonObject 1→0 / JsonNode 2→0 / JsonArray 12→0 / JsonValue 0→0 / GetValue< 0→0 / System.Text.Json 1→0
```

新 Core 测试覆盖：Human — Text/Truth/Object/ArrayItems/ArrayCount/FirstText/Root；Operation（confirm/batch、包裹/裸 subject、缺失默认、非对象/非数组容错、confirmation_ids 文本）；Confirmation；Verify（ok 文本/Truth 分离、issues 非对象项保留、字符串 TRUE、数字 1）；Listing（confirmations/batches/invalid、非对象项保留）；Gate（summary 解析/非对象 null、reasons 数组文本、subjects/confirmations、字符串 allowed 的 Truth）；GateApply；ViewModel 接受/拒绝 null/清空；Payloads（Subject Trim/必填/空 digest 保留、ToJson 形状、Subjects 包装、ParseSubjects 合法/非数组/非法/空、Digests 切分/空白/null/tab/comma）；6 个 parser 的 Error/非对象/空 Result 边界。ReadingSet — Text/Truth/Compact 对照、Object/ArrayItems/ArrayCount/Root；Set（route_index/token_estimate 对象或 null、matched_routes Compact、items/optional/skipped 全字段 + 非对象项保留）；Verify；Listing（invalid 原始计数含非对象项）；Gate（allowed 文本/Truth、counts、missing、issues、非对象 counts）；Cites（cited/unused/counts 文本、citations、issues、空报告默认）；Operation（save/attach、null previous、默认空）；ViewModel 接受/拒绝 null/清空；6 个 parser 的边界。

新静态门（每页 6 条）：Domain 文件存在；页面 0 JSON 类型/0 旧 S·Truth·Arr 边/0 StructuredContent；页面接 typed parser / payload（仅 Human）/ ViewModel 且服务调用与失败分支原样；Domain UI-free、只用 JsonElement（Human 的旧节点类型只允许在 Payloads 边界）；XAML 事件集合 / 控件清单 / 旧文案 / a11y / 键盘锚点；Core 测试接线与覆盖标签。

## 剩余 / 遗留

- 未做 WinUI 真机 UI smoke / 屏幕读屏器实测（本环境只做编译 + Core 单测 + 静态/e2e 门；XAML 未改，旧「未跑」注记仍在）。
- 未 commit；未改 baseline/threshold、GATES / SELF_AUDIT / conftest、.github 测试列表；未 git reset。新静态门未登记进 .github 显式 pytest 列表（按约束不动该列表，留给 lead 收口）。
- 工作区中的其他页面 typed 迁移、Domain 新增、GATES.json / SELF_AUDIT.json 修改及根目录临时物/报告是并发会话或既有状态，不属于本任务改动；本报告数字为并发改动回稳后的最终复跑结果（Core PASS 在全量并发测试回稳后取得）。
- 两页真机行为验证（点击 confirm/batch/gate/gate-apply/show/verify/list、build/show/verify/list/gate/cites/save/attach）仍依赖 lead 的端到端/实机阶段；A-02 其他页面不在本任务范围。

## 设计偏差

- 与 ContextPage / TaskCenter 同型：展示文案/行格式保留在页面（旧页唯一字符串字面量 100% 保留在 page+Domain），Domain 侧 Text 是 JSON 读取语义助手（S/Truth/Arr/as 对象/is 数组/Count/FirstText），不是文案拼装器。这样最小化行为/文案漂移，且页面只读 typed 字段。
- 旧两页都没有跨回调的 JSON 状态字段；新增的两只 ViewModel 保存最近一次成功回执的 typed view（Last*），供测试与后续扩展。页面把每次成功解析的 view 交给 _vm.Accept*；显示仍按旧控制流逐行重画，不改变 UI 行为。
- Human 的 SingleSubject 旧返回 JsonObject，本任务由 typed 草稿 HumanConfirmSubjectDraft 替代，JsonObject 只在 HumanConfirmPayloads 内构造（服务签名需要）。草稿字段已 Trim，与旧对象完全同形。
- 旧页对畸形响应的非对象数组项/非对象嵌套字段多数会抛异常或靠 `as` 判空；新 parser 把二者读成空字段 view / null，正常核心响应完全一致，对畸形响应更宽容（与 TaskCenter 等已迁移页面同型）。
- 旧 `Arr` 用 try/catch 包住 ToJsonString；新 Compact 直接 JsonSerializer.Serialize(JsonElement)（已解析元素不会失败）。仅异常路径的 fallback 行为不可达，正常响应等价。
- 旧 ReadingSet OnBuild 中 `token_estimate as JsonObject` 的「非对象为 null」语义由 typed nullable 表达；页面用 `te?.X ?? ""` 回退，展示与旧 S 相同。
- 保留 Err(r)（PageUi.Err）仅用于错误信封格式化（无 JSON 节点接触；页面其它 S/Truth/Arr 助手已清零）。
