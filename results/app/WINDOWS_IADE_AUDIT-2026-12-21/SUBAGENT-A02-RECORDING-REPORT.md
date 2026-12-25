# SUBAGENT-A02-RECORDING-REPORT — A-02「JsonObject 退场」：RecordingPage typed view / parser / VM

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-25
- 范围：仅 `app/windows/src/NFStudio.App/Pages/RecordingPage.xaml.cs`；新增 `app/windows/src/NFStudio.App.Core/Domain/Recording/**`（4 文件）；新增 `app/windows/tests/NFStudio.App.Core.Tests/RecordingViewTests.cs` + `Program.cs` 追加 `RecordingViewTests.Run(Check)` 一行；新增 `app/tests/test_windows_recording_typed_view.py`；本报告。未改 XAML、RecordingService、baseline/threshold、GATES/SELF_AUDIT/conftest/测试列表；未 git reset/stash/checkout；未 commit。`Program.cs` 同处另有并发 PackageSource 的接线，非本任务改动，未触碰。
- 结论：RecordingPage 的 JSON 读面全部切到 typed view/parser/VM；页面 JSON token 清零（JsonObject 37→0、JsonNode 4→0、JsonArray 8→0、JsonValue 3→0、GetValue< 0→0、System.Text.Json 1→0；JsonElement/JsonDocument/ToJsonString 亦 0）；Domain 解析只用 JsonElement/JsonSerializer。

## 做了什么

### 1) typed 领域（`app/windows/src/NFStudio.App.Core/Domain/Recording/`，新增 553 行）

- `RecordingViews.cs`（121 行）：全部 typed 读面 —— `RecordingStepView`、`RecordingFailureView`、`RecordingReplayStepView`、`RecordingReplayView`、`RecordingRedactionView`、`RecordingDraftView`、`RecordingCheckIssueView`、`RecordingCheckDependencyView`、`RecordingCheckView`、`RecordingReplayResultView`、`RecordingSaveResultView`。字段保持旧 `S()`/`Raw()` 文本语义（缺失/null 为空串，数字/布尔/对象取紧凑 JSON）；`StepCount` 是 steps 原始数组长度；`StepSlots` 按原始数组下标保留空位（畸形非 object 项为 null，复刻旧 `SelectedStep` 原始下标读取）；`HasRecipe`/`Replay`/`HasRedactions` 保留旧对象存在性判断。
- `RecordingText.cs`（162 行）：`Root`/`NodeText`/`Raw`/`Property`/`Object`/`Read`/`RawValue`/`Truth`/`ObjectItems`/`ArrayCount`；`Truth` 复刻旧 `PageUi.Truth`（JSON true 或大小写不敏感字符串 true）；旧展示文案格式化全部收在此：`StepLine/Banner/StepStatus/StepDetail/ReplayStatus/ReplayStepLine/ReplayFailure/CheckStatus/CheckIssues/RedactionsSuffix/SaveStatus`。
- `RecordingViewParser.cs`（178 行）：`CoreResponse → typed` 唯一边界，入口 `Draft/Replay/Check/Save`；覆盖 draft 根字段、steps/original.diff/input.value、replay（ok/fresh_root/final_digest/expected_final_digest/replay_digest/steps/failure message/fix/expected/actual）、redactions、check（verdict/ok/chain_ok/dependencies_ok/digest_ok/base_ok/issues/dependencies）、save（recipe.version/digest、spec.id、graph.id、already_saved、draft）。根/嵌套形状不符时按旧 `as JsonObject` 语义返回 null 或全默认 view。
- `RecordingPageViewModel.cs`（92 行）：`RecordingCall<T>`（typed `Value` + 原 `CoreResponse` 信封）与 `RecordingPageViewModel`。包装 `Active/Start/Step/Stop/Cancel/Edit/Decide/Recompile/Check/Replay/Save`，请求参数与旧调用一致：`Start(title, orderId, null, slots, null)`、`Step(id, action, StepInput(...), label)`、`Edit → Decide(id, seq, "edit", label, EditValue(...), null)`、`Replay(id, true)`、`Save(id, true)`。`StepInput`/`EditValue` 内部复刻旧 `ParseOrString` 语义（slot.set/slot.edit 原文、param.set JSON 解析失败回退字符串、字面 null 在 step 回退空串 / 在 edit 省略 value、export format、assemble 空对象）。

### 2) 页面接入（只改 `RecordingPage.xaml.cs`；333 → 256 行）

- 删除 `using System.Text.Json.Nodes;` 与旧 `Raw/ParseOrString/StepLine/S` 等本地 JSON 边；字段 `_draft` 改 `RecordingDraftView?`；引入 `NFStudio.App.Core.Domain.Recording`。
- `SetDraft`、`SelectedStep`、`OnStepSelected`、`TrySeq` 及全部 handler 改走 typed view/VM；旧分支逐项保留（服务未就绪、`!Response.Ok` 的 Err 文案、先开始/先停止/先选一步/确认闸、`res.Ok` 后才 SetDraft、replay 无 report、check issues/依赖为空时的成功/空文本、redactions 追加、保存字段拼接）。
- 所有 XAML 控件名/事件处理器名/签名未改；`OnBack` 仍在 `PageBack.g.cs`。控件使能/禁用规则、SlotsBox 解析与 `OnPageKeyDown`（F5 / Ctrl+S）保持原样。
- 旧文案零丢失：以 `git show HEAD:app/windows/src/NFStudio.App/Pages/RecordingPage.xaml.cs` 提取全部非空字符串字面量（172 条），在新 page + Domain/Recording 中逐条存在，missing 0。

### 3) 测试与静态门

- `RecordingViewTests.cs`（新增，`RecordingViewTests.Run(Check)`）：覆盖文本语义、Draft（含 junk steps/redactions/replay/failure、StepSlots）、Replay（成功/失败/缺 report/非 object）、Check、Save、全部旧文案格式化、`StepInput`/`EditValue` 的 5 种 action 与 JSON 解析边界；隔离运行 PASS 100 / FAIL 0。
- `app/tests/test_windows_recording_typed_view.py`（新增 7 条静态门）：Domain 4 文件/typed view 清单；页面零 JSON token 与旧解析边；Domain 无 XAML 且节点类型名只允许出现在 VM 别名 using 行；parser/text/VM 的 API 与 9 个 RecordingService 调用形状；页面接线；XAML 15 个事件/36 个控件名；约 70 条 V6-13 旧文案/契约锚点；Core 测试接线。

## 验证证据（本机实跑，2026-12-25）

```
# Core 单测（Program.cs 已接 RecordingViewTests.Run）
dotnet run --project app\windows\tests\NFStudio.App.Core.Tests\NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library
# RecordingViewTests 隔离运行：PASS 100 FAIL 0

# 全量应用构建 Release x64（VS2022 MSBuild.exe，NFStudio.App.csproj）
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# exit 0：已成功生成 NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误（00:00:08.67）

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)

# 新静态门 + 相关 V6 契约 + 其余 Windows 静态面
python -X utf8 -m pytest app/tests/test_windows_recording_typed_view.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_v6_recording_contract.py -q --tb=short -p no:cacheprovider
# 54 passed in 8.93s

# 窄集复核（新门 + 录制 v6 契约 + Windows V6 页面/行为）
python -X utf8 -m pytest app/tests/test_windows_recording_typed_view.py app/tests/test_v6_recording_contract.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py -q --tb=short -p no:cacheprovider
# 27 passed in 1.57s
```

页面 token 实测：JsonObject 37→0、JsonNode 4→0、JsonArray 8→0、JsonValue 3→0、GetValue< 0→0、System.Text.Json 1→0、JsonElement/JsonDocument/ToJsonString 0；总行数 333→256。Domain/Recording 内 JsonObject/JsonNode/JsonValue 只出现在 `RecordingPageViewModel.cs` 的 3 条 `using J.. = ...` 别名行（JsonArray 0），其余解析文件 0。

## 剩余 / 遗留

- 本任务范围内无剩余阻塞项。
- 未跑 WinUI 交互式 UI smoke（本环境仅做静态契约 + x64 构建 + Core 单测）；XAML 与 resw 未改。
- `test_recording_cli.py` 全量录制 CLI 套件不是本次必需验证清单（相关 v6 契约 `test_v6_recording_contract.py` 已过）；后台启动的该套件在报告收尾时仍未跑完，未计入上述证据。
- 收尾重试 MSBuild 时曾遇其他并发 MSBuild 进程锁住 `obj/.../intermediatexaml/NFStudio.App.dll`（CS2012），待其释放后重跑成功（0 warning / 0 error）；非本任务代码错误。
- 未 commit；未改 baseline/threshold、GATES/SELF_AUDIT、conftest、tests list，未 git reset。

## 设计偏差 / 说明

- 依赖面：`RecordingService` 未改，`Step(string, string, JsonObject, string?)` 与 `Decide(..., JsonNode?, ...)` 仍收节点类型；因此只在 Domain 内的 `RecordingPageViewModel.cs` 用 3 条类型别名 using 构造请求（页面 0 token）。ratchet 全局 json_object/json_node 净下降，已 `--check` 通过。
- 旧页面 `SelectedStep` 以原始 steps 数组下标读对象；为在畸形数组（含非 object 杂项）下也等价，`RecordingDraftView` 额外保留 `StepSlots`（与 `Steps` 并列；正常 schema 数据二者一致）。
- 非 object 结果：`Draft` 返回 null（页面 `SetDraft(null)` 仅设 `_draft` 返回，与旧 `as JsonObject` 后直接 SetDraft 相同）；`Check/Replay/Save` 返回全默认/section-null view，复刻旧 `rep?[...]`/`r?[...]` 读法。
- `RecordingText` 格式化的换行、空格、中文标点、`→`、`🔒`、`●/○` 与旧页面逐字一致（172 条旧字面量核对缺失 0）。
- 未改 `RecordingService`、`AppServices`、XAML、resw，也未改其他页面/并发任务产物。