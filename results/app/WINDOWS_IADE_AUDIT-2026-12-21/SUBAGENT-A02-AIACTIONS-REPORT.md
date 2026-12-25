# SUBAGENT-A02-AIACTIONS-REPORT — A-02「JsonObject 退场」：AiActionsPage typed view model/parser

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-25
- 范围：仅 `app/windows/src/NFStudio.App/Pages/AiActionsPage.xaml.cs`、新增 `NFStudio.App.Core/Domain/AiActions/**`（4 文件）、新增 `NFStudio.App.Core.Tests/AiActionsViewTests.cs` + `Program.cs` 接线 3 行、新增 `app/tests/test_windows_aiactions_typed_view.py`、本报告。未改 XAML、AiActionsService、baseline/threshold、GATES/SELF_AUDIT/conftest/测试列表；未 git reset/stash/checkout；未 commit。
- 结论：AiActionsPage 读/展示路径全部切到 typed view/parser/state VM；页面 JSON token 清零。undo/redo/session-undo/reject 写门与 action-journal 通知保留。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/AiActions/`）

- `AiActionsViews.cs`：全部读面的 typed record —— `AiActionIssue / AiActionTarget / AiActionActor / AiActionDiffStats / AiActionDiffLine / AiActionDiffHunk / AiActionDiff / AiActionAffected / AiActionEvent / AiActionQueryHit / AiActionResult / AiActionPreview / AiActionView / AiActionKind / AiActionKindsView / AiActionSessionInvalid / AiActionSessionSummary / AiActionSessionsView / AiActionJournalEntry / AiActionJournalView / AiActionReplayStep / AiActionReplayState / AiActionReplayView / AiActionVerifyView / AiActionRestoredState / AiActionSessionUndoView`。展示字段保留旧 `PageUi.S` 的字符串形态（缺键/null 为空、非字符串值取紧凑 JSON 文本）；结构性字段（可空 Preview/Result/Diff/Stats/Target/Actor、对象条目过滤后的列表、HasActionId/HasSessionId、ReadOnly/Mutating）供控制流使用。
- `AiActionsText.cs`：`NodeText / Str` 等价旧 `S`；`Truth / Bool` 等价旧 `Truth`（仅 JSON true 或字符串 true，大小写不敏感）；`RawOr` 等价 `obj[name]?.ToJsonString() ?? fallback`；`AiActionsRead.Object / Array / ArrayCount / Present` 复刻 `as JsonObject / is JsonArray / is not null` 语义。
- `AiActionsViewParser.cs`：`Kinds / Action / Sessions / Journal / Replay / Verify / SessionUndo` 的 `CoreResponse` → typed 唯一边界；`result` 不是 JSON 对象或不可解析返回 null，页面继续走旧 `Err(res)`。非对象条目过滤、`invalid`/`entries` 的原始数组 Count（含非对象项）、`required_args`/`optional_args`/`summary`/`undone_action_ids` 的原始 JSON 文本全部按旧语义保留。
- `AiActionsPageViewModel.cs`：`CurrentAction` typed 状态 + `ApplyAction / Reset`；preview 自动回填规则 `ShouldFillSession / ShouldFillActionId / SessionFillText / ActionIdFillText` 复刻旧 `r[key] is not null && S(...)` + 输入框 trim 为空的判定（含 action_id 存在且为空串仍回填、JSON null 不回填的边界）。
- 4 个 Domain 文件均不依赖 XAML，且零 `JsonObject / JsonNode / JsonArray / JsonValue / GetValue<` token（只用 `JsonElement / JsonDocument / JsonSerializer`）。

### 2) 页面接入（只改 `AiActionsPage.xaml.cs`；303 → 304 行；XAML 未改）

- 页面 token 实测（git HEAD 旧页 → 新页）：`System.Text.Json` 1→0、`JsonObject` 38→0、`JsonNode` 1→0、`JsonArray` 15→0、`JsonValue` 0、`GetValue<` 0、`.ToJsonString(` 4→0、`Truth(` 2→0。
- 12 个真实服务调用全部保留原参数与顺序：`_svc.AiActions.Kinds / Preview / Show / Sessions / Journal / Replay / Verify / Apply / Undo / Redo / Reject / SessionUndo`；`_svc = e.Parameter as ServiceGraph ?? _svc;` 保留。
- 全部 XAML 控件名（34 个 `x:Name`）与事件处理器（15 个，含 `OnPageKeyDown`、`OnActionIdKeyDown` 与 `PageBack.g.cs` 的 `OnBack`）未变；`ShowIssues / RenderAction / RenderDiff` 方法名保留（V6-47 静态门）。
- 旧文案/错误码/状态文案全部逐字保留在页面（`RenderAction / RenderDiff / ShowIssues / 各 On* `）；仅 JSON 属性键名搬到 Domain parser。实测旧页正则提取的全部字符串字面量在新页面 + Domain 中 0 缺失；展示类字面量在页面内 0 缺失。
- 写门未回退：`ConfirmCheckBox.IsChecked != true` 仍 4 处（apply/undo/redo/session-undo）、reject 仍要求 `!string.IsNullOrWhiteSpace(ReasonBox.Text)`；`ShellActivity.NotifyActionJournalChanged();` 仍在 apply/undo/redo/session-undo 成功路径各调用一次（共 4 处）。`SessionUndo` 的 `toSeq = IntOrNull(ToSeqBox.Text) ?? 0`、`Apply` 的 true、`Undo/Redo` 的 true 均保留。
- 展示行为逐项复刻：Kinds 列表与 mutating 标记、Query hits、Validate summary issues、Sessions INVALID、Journal entry 行、Replay steps/states/issues、Verify issues、SessionUndo restored_states 与 undone_action_ids、RenderDiff 的算法/stats/hunks/lines、RenderAction 的 events/affected/预览 diff/result 分支与赋值顺序均与旧页一致。

### 3) 测试与静态门

- 新增 `app/windows/tests/NFStudio.App.Core.Tests/AiActionsViewTests.cs`（`AiActionsViewTests.Run(Check)`，`Program.cs` 追加 1 条调用）：覆盖 Kinds（mutating bool/string/number 边界、required/optional_args 原始文本/缺省）、完整 Action（target/actor/preview diff/stats/hunks/lines/affected/events/result query+validate/issues）、`S`/`Truth`/`RawOr` 标量语义、非对象/非数组形状、sessions invalid 原始 Count、journal entries 原始 Count、replay/verify、session-undo、错误信封/非对象根返回 null、VM 回填规则（含空串/空白串/null/缺键/JSON null）。
- 新增 `app/tests/test_windows_aiactions_typed_view.py`（7 条静态门）：Domain 文件与 API 形状；页面零 JSON token 且不依赖 `Truth(`/`ToJsonString`；页面全部走 typed parser/VM；Domain 零 JSON 节点 token/XAML 依赖；12 个服务调用、写门确认与 4 处 journal 通知锚点；XAML 事件/控件集合与约 100 条旧文案锚点；Core 测试接线。

## 验证证据（本机实跑，2026-12-25）

```
# Core 单测（含新增 AiActionsViewTests.Run）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal -clp:Summary
# 已成功生成 NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误 · exit 0

# 质量棘轮
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# 当次快照：json_object 1707（baseline 1784）、json_node 168（171）、get_value_generic 248（251）、
# max_member_block_lines 123、member_blocks_ge_60 20（21）；empty_catch 0、null_forgiving 0。
# 注：该快照含并发其他 A-02 子任务的删减（如 Recipe），不作为本任务独占增量；本任务自身增量见上文页面旧→新 token 数。

# 新静态门
python -X utf8 -m pytest app/tests/test_windows_aiactions_typed_view.py -q --tb=short -p no:cacheprovider
# 7 passed

# 相关 v6 gate + undo 静态门
python -X utf8 -m pytest app/tests/test_v6_47_e2e.py app/tests/test_windows_ux_undo.py -q --tb=short -p no:cacheprovider
# 24 passed（V6-47 全 14 条含 core 实跑 + 10 条 undo 静态）

# 相关 Windows 静态门批次
python -X utf8 -m pytest app/tests/test_windows_aiactions_typed_view.py app/tests/test_windows_diff_typed_view.py app/tests/test_windows_dataset_typed_view.py app/tests/test_windows_object_modeler_typed_view.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_perf_slo.py app/tests/test_windows_ux_undo.py app/tests/test_windows_ux_states.py -q --tb=short -p no:cacheprovider
# 82 passed
```

## 剩余 / 遗留

1. 未做真实 WinUI/UIA 运行时 smoke / 手工点击验证：已做 Release x64 编译 + 纯 Core typed parser/VM 单测 + 新静态门 + V6-47 全量 + 相关 Windows 静态门。页面 XAML 与交互行为未改，建议 lead 的 UI smoke 再确认。
2. 一次性跑全部 `app/tests/test_windows_*.py` 的命令在 run_code 120s 工具时限内未收口（已超时，不记为通过）；已用上面的相关 Windows 静态门批次（82 passed）覆盖受影响面。未改测试列表/conftest。
3. 未 commit（按限制）；工作区存在其他并发子任务的改动（如 RecipePage/Recipe domain/RecipeViewTests、GATES/SELF_AUDIT 等），不属本任务；本任务仅新增/修改本报告第 1 节与「做了什么」列出的文件。
4. A-02 其余页面不在本任务范围，由 lead 汇总。

## 设计偏差/取舍（需 lead 知晓）

- **页面仍直接调 `_svc.AiActions.*` 并把 `CoreResponse` 交给 typed parser**，而不是把 12 个调用藏进 VM：保留真实调用才能让 V6-47 的 Studio 静态契约（以及 `test_windows_ux_undo.py` 的 ShellActivity 通知、写门锚点）继续以本意通过。`AiActionsService` 与 `CoreResponse` 信封未改。
- **展示字段为 `string`（旧 S 文本）而非 bool/int**：旧页面多数直接字符串拼接，缺失时为空串而非 false/0；保留字符串可使畸形/缺失输入与旧展示逐字一致。只有结构性/控制流字段（`ReadOnly`、`Mutating`、可空对象、列表、`HasActionId/HasSessionId`）为 typed 非字符串形态。
- **原始 JSON 字段存为文本（`RequiredArgsRaw / OptionalArgsRaw / SummaryRaw / UndoneActionIdsRaw`）**：旧页面直接 `ToJsonString()` 展示/拼接，无需再回传 JSON 节点；因此 Domain 与页面都零 `JsonObject/JsonNode` token。未保留 `RawJson` 回传（本页无向核心回写 JSON 节点的路径；`AiActionsService` 参数均为字符串/标量）。
- **VM 是 typed 状态 + 回填规则**：旧页此前没有持久状态（只有 UI 控件）；新增 `AiActionsPageViewModel` 承载 `CurrentAction` 与 preview 回填判定，`ClearOutputs` 调 `Reset()` 不改变可观察输出（输入框不清空、旧行为不变）。
- **文案留在页面、JSON 键名进 Domain**：满足「保留旧文案」并可被既有静态门直接锚定；新 gate 对页面 + Domain 联合核对旧字面量。
