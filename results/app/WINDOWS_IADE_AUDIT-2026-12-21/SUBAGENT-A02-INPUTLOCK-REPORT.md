# SUBAGENT-A02-INPUTLOCK-REPORT — A-02「JsonObject 退场」：InputLockPage typed view / parser / document / VM

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-25
- 范围：仅 `app/windows/src/NFStudio.App/Pages/InputLockPage.xaml.cs`；新增 `app/windows/src/NFStudio.App.Core/Domain/InputLock/**`（6 文件）；新增 `app/windows/tests/NFStudio.App.Core.Tests/InputLockViewTests.cs` + `Program.cs` 追加 3 行 InputLock 接线；新增 `app/tests/test_windows_inputlock_typed_view.py`；本报告。未改 XAML / InputLockPage.States.cs / InputLockService.cs / AppServices.cs；未改 baseline/threshold、GATES/SELF_AUDIT/conftest、.github 测试列表；未 git reset/stash/checkout；未 commit。`Program.cs` 同一 diff 里另有并发 agent 的 ContextViewTests 接线，非本任务改动，未触碰。
- 结论：InputLockPage 的构建/显示/保存/复核/文件比较路径已全部切到 typed view model；页面旧 JSON 节点 token 清零（JsonObject 15→0、JsonNode 2→0、JsonArray 4→0、JsonValue 1→0、GetValue< 1→0、ToJsonString 1→0、System.Text.Json 1→0、PageUi.S 0→0、旧 `_lock` 字段 1→0）。XAML 未改，五个 InputLockService 调用（Build/Show/Save/Verify/Diff）原样留在页面；旧页 123 条唯一字符串字面量在 page+Domain 中 123/123 可找到。

## 做了什么

新增 `app/windows/src/NFStudio.App.Core/Domain/InputLock/`（6 文件、441 行）：

- `InputLockViews.cs`（108 行）：typed view — InputLockSummaryView（inputs/with_digest/bytes_total）、InputLockEntryView（kind/slot/uri/digest/bytes/source/dataset_digest）、InputLockView（id/lock_digest/order_ref/order_revision/summary/entries）、InputLockIssueView（severity/code/path/message/fix）、InputLockVerifyView（ok 严格布尔 + ok_text 原文 + verdict/schema_ok/normalized/digest_match/id_match/content_checked/entries_checked/lock_digest/computed_digest/issues）、InputLockSavedView（lock_path/head_path/already/by/reason）、InputLockDiffSummaryView（total/added/removed/changed/equal）、InputLockDiffChangeView（state/slot/old_digest/old_bytes/new_digest/new_bytes/changed_fields）、InputLockDiffView（summary/diff_digest/changes）。另含 `InputLockSnapshot`（View + Document），承载旧 `_lock` 的 typed 形态。文本字段保持旧 PageUi.S 语义（缺失/null 空串、字符串原文、其它值紧凑 JSON 文本）。
- `InputLockJson.cs`（72 行）：CoreResponse → JsonElement 的唯一读边界（JsonSerializer.SerializeToElement；只读 JsonElement/JsonValueKind，不使用旧节点类型）。NodeText/Text 复刻旧 S；IsTrue 复刻旧页 B(...) 的严格布尔（仅 JSON true）；ObjectItems 只收对象条目（旧 `if (node is not JsonObject) continue` 的 entries/issues/changes 过滤）；CompactArray 复刻旧 `c["changed_fields"] is JsonArray cf ? cf.ToJsonString() : ""`：仅数组输出紧凑 JSON，否则空串。
- `InputLockViewParser.cs`（138 行）：Lock / Verified / Saved / Diff 四个入口。Lock：id/lock_digest/order_ref/order_revision/summary{inputs,with_digest,bytes_total}/entries[{kind,slot,uri,digest,bytes,source,dataset_digest}]，并返回带原始文档句柄的 InputLockSnapshot；Verified：ok/verdict/schema_ok/normalized/digest_match/id_match/content_checked/entries_checked/lock_digest/computed_digest + issues[{severity,code,path,message,fix}]；Saved：lock_path/head_path/already/by/reason；Diff：summary/diff_digest + changes[{state,slot,old_digest,old_bytes,new_digest,new_bytes,changed_fields}]。result 非对象返回 null，由页面沿用旧 Err/失败分支。
- `InputLockText.cs`（70 行，InputLockPageText）：旧展示/状态文案逐字搬运 — LockHeader（输入指纹锁 id · lock_digest=… · order=…@r… · inputs=… with_digest=… bytes_total=…）、EntryLine/EntryLines（[kind] slot=… uri=… digest=… bytes=… source=…，dataset_digest 非空才追加）、SaveStatus、VerifyReport（两行头 + "\n" + issues "[severity] code path · message · 修复：fix"）、DiffSummary、DiffChangeLine/DiffChangeLines（state 经 ToUpperInvariant 生成 [ADDED]/[REMOVED]/[CHANGED]/[EQUAL]，仅 CHANGED 追加 changed_fields）。字段顺序、分隔符、全角标点、空值空格与旧页一致。
- `InputLockDocuments.cs`（32 行）：唯一旧节点类型边界。`InputLockDocument` 包旧 `JsonObject` 文档句柄：`From(CoreResponse)` 等价旧 `res.Result is JsonObject o`（只接对象、引用同一对象，服务内部自行 DeepClone）；`LoadFile(path)` 等价旧 LoadLockFile（Trim → 空返回 null → Directory.Exists 拼 input-lock.json → !File.Exists 返回 null → JsonNode.Parse(File.ReadAllText(p)) as JsonObject，解析异常原样外抛供页面旧消息）；`implicit operator JsonObject` 把句柄原样交回既有 InputLockService.Save/Verify/Diff 的 JsonObject 参数。边界不构造/改写业务 JSON。
- `InputLockPageViewModel.cs`（21 行）：Current（InputLockSnapshot?，替代旧 `_lock` 字段）、HasLock、AcceptLock（旧 `_lock = o`）、Clear（旧 ClearDisplay 的 `_lock = null`）。VM 不发服务调用、不碰 UI、不保留 JSON 节点类型。

修改 `InputLockPage.xaml.cs`（244 → 188 行）：

- 删除 `using System.Text.Json.Nodes;`、`using System.IO;`、旧 `_lock`、B 助手、LoadLockFile 与全部 JSON 节点读取/拼接；改 `_vm` / InputLockViewParser.* / InputLockPageText.* / InputLockDocument.LoadFile。
- OnBuild/OnShow → `InputLockViewParser.Lock(res)` 返回 InputLockSnapshot，失败走旧 ShowInputLockFailure(Err(res)) + 旧 StatusText；成功 ShowLock(snapshot) 写 `_vm` + typed 文案/条目行。
- OnSave/OnVerify → 从 `_vm.Current` 取快照（null 时保留旧 `[NF-FPR-016]` 文案/状态）；`_svc.InputLocks.Save(snapshot.Document, confirm, reason)`、`Verify(snapshot.Document)` 经隐式转换回既有 JsonObject 契约；成功/失败分支、错误码、状态文案不变。
- OnDiff → `InputLockDocument.LoadFile(FromPathBox.Text ?? "")` / `LoadFile(ToPathBox.Text ?? "")`，旧 try/catch 文案不变（ex.Message 原样）；null 检查、Diff 调用、DiffSummary/DiffChangeLines、空态与状态文案不变。
- 保留 `_svc.InputLocks is null` 的 5 个服务未就绪分支、全部旧方法名/事件处理器、`AutomationProperties.Name/LiveSetting`、AccessKey/TabIndex、旧字面量与 NF-FPR-030 注释锚点；XAML 控件名、事件、旧文案未动。

### 关键语义保持

- 旧 S：缺失/JSON null → ""，字符串原文，数字/布尔/对象/数组 → 紧凑 JSON 文本；ok 的展示值用 OkText（S 原文），分支用严格 Ok（仅 JSON true，字符串 "true"/数字 1 都算 false，与旧 `TryGetValue<bool>` 一致）。
- entries/issues/changes 只遍历数组中的对象条目（旧 `is not JsonObject → continue`）；非数组/缺失 → 空集合；issus 缺失字段 → 空串。
- dataset_digest 仅当旧 S 非空才追加 ` dataset_digest=...`；非字符串值（如数字 7）按 S 展示。
- changed_fields：仅当字段是 JSON 数组时取紧凑 JSON（测试与旧 `JsonArray.ToJsonString()` 对照含中文数组）；仅当大写后的 state == "CHANGED" 才追加 ` changed_fields=`（equal 即使带 changed_fields 也不追加；非数组时后缀为空串）；state 大小写经 ToUpperInvariant 归一。
- LoadLockFile：Trim/空路径 null/目录拼 input-lock.json/不存在 null/非对象（数组、标量、null）null；坏 JSON 的 JsonException Message 与旧实现逐字一致（同一 JsonNode.Parse 调用，单测对照 legacyMessage）。
- 保存/复核/比较仍走同一 InputLockService 方法、同一入参次序：Build(oid)、Show(oid)、Save(lockDoc, confirm, reason)（confirm = SaveConfirmCheck.IsChecked == true、reason Trim）、Verify(lockDoc)、Diff(fromLock, toLock)；Save 仍只由显式确认 + 原因触发。
- Diff/保存/复核使用的文档内容与原 `_lock` 引用同一 JsonObject（From 直接从 response.Result 取对象，测试断言 ReferenceEquals），无摘要重算/改写。

### 测试与静态门

- `app/windows/tests/NFStudio.App.Core.Tests/InputLockViewTests.cs`（389 行）：输入锁 / verify / save / diff 四类核心结果的 typed 解析与旧文案逐字期望；S 文本语义与 LegacyS 对照（number/string/bool/object/array/中文）；严格布尔（JSON true vs 字符串 "true"/"TRUE"/数字/null/缺失）；CompactArray 仅数组 + 与旧 ToJsonString 对照；非对象/非数组形状容错；ok 的 OkText 与 Ok 分支分离；entry/issue/change 的 is JsonObject 过滤；SaveStatus/VerifyReport/DiffSummary/DiffChangeLines 精确字符串（含 → 与全角冒号）；InputLockDocument.From 只接对象且保持同一引用、隐式转换用于 JsonObject 参数；LoadFile 全分支（Trim/空/缺文件/目录拼 input-lock.json/无 input-lock.json 目录/非对象 JSON/坏 JSON 同旧异常消息）；ViewModel 初始/接受/清除/空拒绝。Program.cs 仅追加 `InputLockViewTests.Run(Check)` 3 行（同 diff 另有并发 Context 接线）。
- `app/tests/test_windows_inputlock_typed_view.py`（270 行、7 条静态门）：页面禁止 token/旧边（含 JsonElement/JsonDocument/JsonSerializer/ToJsonString/File IO/_lock）；页面走 typed parser/text/VM/document 与 5 个 `_svc.InputLocks.*` 旧调用形态；Domain UI-free 且旧节点类型只允许出现在 InputLockDocuments.cs（其余 5 文件 JsonObject/JsonNode/JsonArray/JsonValue 0）；边界 From/LoadFile/implicit 语义锚点；旧文案/方法/控件/事件/无障碍与 v6_38 op 锚点；Core 测试接线与覆盖锚点。
- 旧页 123 条唯一字符串字面量在 page+Domain 中 0 缺失（用 git show HEAD 版本比对）。

## 验证证据（本机实跑，2026-12-25）

```
# Core 单测（含 InputLockViewTests.Run；同批并发 Context 测试）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成 NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误（exit 0）

# 新静态门 + 相关 v6_38 全量
python -X utf8 -m pytest app/tests/test_windows_inputlock_typed_view.py app/tests/test_v6_38_e2e.py -q --tb=short -p no:cacheprovider
# 19 passed in 9.89s（7 新静态门 + 12 v6_38）

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)

# 其余 Windows 静态门（v6 页面/行为、UX states、XAML、质量棘轮、coverage、i18n lint）
python -X utf8 -m pytest app/tests/test_windows_inputlock_typed_view.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_states.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_i18n_lint.py -q --tb=short -p no:cacheprovider
# 57 passed in 6.28s

# 历史字面量比对（自检）
# 旧 InputLockPage.xaml.cs 123 条唯一字符串字面量 → 新 page+Domain 0 缺失

git diff --check -- app/windows/src/NFStudio.App/Pages/InputLockPage.xaml.cs app/windows/tests/NFStudio.App.Core.Tests/Program.cs
# exit 0
```

棘轮最终快照（含并发 agent 改动）：json_object 1118（baseline 1156）、json_node 143（<=151）、get_value_generic 105（<=228）、ensure_calls 102（=102）、max_member_block_lines 123（=123）、member_blocks_ge_60 14（<=15）、member_blocks_ge_100 1（<=1）。本轮贡献：页面 JsonObject −15、Document 边界 +5（净 −10）；页面 JsonNode −2、边界 +1（净 −1）；页面 JsonArray −4；JsonValue −1；GetValue< −1；ToJsonString −1；System.Text.Json −1；ensure_calls 不变；新成员块均 <60 行。

验证期间的并发波折（已回稳后复跑）：a02-workbench 半成品曾使 ratchet 一度报 json_object/json_node 回退、MSBuild 报 WorkbenchPage.xaml.cs 的 34 个错误；未改其任何文件，等待其回稳后重新执行上述 Core / MSBuild / 静态门 / ratchet 全绿（本报告数字即回稳后的复跑结果）。

## 剩余 / 遗留

- 未做 WinUI 真机 UI smoke / 屏幕读屏器实测（本环境只做编译 + Core 单测 + 静态/e2e 门；XAML 未改，旧 `未跑` 注记仍在）。
- 未 commit；未改 baseline/threshold、GATES/SELF_AUDIT/conftest、.github 测试列表；未 git reset。
- 新静态门未加入 .github 的显式 pytest 列表（按约束不动该列表），需 lead 统一收口时决定是否登记。
- A-02 其余页面不在本任务范围；工作区中 Context/Workbench 等并发改动与根目录既有未跟踪临时物不是本任务所做。

## 设计偏差

- `InputLockService.Save/Verify/Diff` 既有签名接收 `JsonObject` 且服务文件不在可改面，因此新增 `InputLockDocuments.cs` 作为 Domain 内唯一请求/文档节点边界：`InputLockDocument` 持有旧 `JsonObject` 并通过 `implicit operator JsonObject` 传回服务；页面与其它 5 个 Domain 文件 0 旧节点类型 token（JsonNode 仅该边界 1 处 Parse）。
- 旧 `_lock` 是单个 JsonObject，现由 `InputLockPageViewModel.Current`（`InputLockSnapshot` = typed View + Document）替代；快照仍引用 Build/Show 的同一核心结果对象，Save/Verify 入参经隐式转换原样回传，语义与旧页一致。
- 旧页 ok 显示用 `S(rep["ok"])` 而分支用 `B(rep["ok"])`，新 view 同时保留 OkText（S 原文）与 Ok（仅 JSON true），避免非布尔 ok 的展示/分支语义偏移；对标准布尔响应输出与旧页逐字一致。
- 旧页 `entries/issues/changes` 对非对象条目原本会跳过（null 亦跳过），新 `ObjectItems` 保持一致；对缺失/非数组字段返回空集合而不抛异常（核心正常响应不受影响）。
- 旧页 LoadLockFile 的解析异常文案通过继续在边界调用同一 `JsonNode.Parse(File.ReadAllText(p))` 保留（单测对照 Message）；未改用 JsonDocument 以减少行为差。
