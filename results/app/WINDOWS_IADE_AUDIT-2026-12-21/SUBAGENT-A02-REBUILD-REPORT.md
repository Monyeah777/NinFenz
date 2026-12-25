# SUBAGENT-A02-REBUILD-REPORT — A-02「JsonObject 退场」：RebuildPage typed view / parser / VM

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-25
- 范围：仅 `app/windows/src/NFStudio.App/Pages/RebuildPage.xaml.cs`；新增 `app/windows/src/NFStudio.App.Core/Domain/Rebuild/**`（6 文件）；新增 `app/windows/tests/NFStudio.App.Core.Tests/RebuildViewTests.cs` + `Program.cs` 追加 3 行 Rebuild 接线；新增 `app/tests/test_windows_rebuild_typed_view.py`；本报告。未改 XAML / RebuildPage.States.cs / RebuildService.cs；未改 baseline/threshold、GATES/SELF_AUDIT/conftest、.github 测试列表；未 git reset/stash/checkout；未 commit。`Program.cs` 同一 diff 里另有并发 agent 的 ConstraintViewTests 接线，非本任务改动，未触碰。
- 结论：RebuildPage 的读/展示/保存写回路径已全部切到 typed view model；页面 JSON token 清零（JsonObject 18→0、JsonNode 1→0、JsonArray 5→0、JsonValue 0→0、GetValue< 0→0、System.Text.Json 1→0、Truth( 0→0、ToJsonString( 0→0、PageUi.S( 0→0）。XAML 未改，五个服务调用仍原样留在页面（`_svc.Rebuild.Verify/Show/VerifyReport/List/Save`）；旧文案逐字保留。

## 做了什么

新增 `app/windows/src/NFStudio.App.Core/Domain/Rebuild/`（6 文件、561 行）：

- `RebuildViews.cs`（150 行）：typed view —— RebuildPairView、RebuildFirstDiffView、RebuildEntryView、RebuildBlockerView、RebuildReportSummaryView、RebuildIsolationView、RebuildRunRefView、RebuildReportView、RebuildReportRowView、RebuildInvalidReportRowView、RebuildReportListView、RebuildVerifyIssueView、RebuildVerifyView、RebuildSaveView。文本字段保持旧 PageUi.S 语义（缺失/null 空串、字符串原文、其它值紧凑 JSON 文本）。
- `RebuildJson.cs`（60 行）：CoreResponse → JsonElement 的唯一读边界（JsonSerializer.SerializeToElement；只读 JsonElement/JsonValueKind，不用旧节点类型）。NodeText/Text 复刻旧 S；Truth 仅 JSON true 或字符串 "true"（OrdinalIgnoreCase）为真；ObjectItems 只收数组里的对象条目。
- `RebuildViewParser.cs`（196 行）：`Report / Listing / Verification / Saved` 四个入口。覆盖 report 的 id/verdict/report_digest/order_id/baseline_manifest_digest/rebuild_manifest_digest、summary(total/equal/different/missing/extra/by_kind slot/file/output)、isolation(temp/temp_root_cleaned/original_unchanged)、run_ref(run_id/revision/run_dir)、entries(state/kind/key/slot/path/relative_path/old/new digest+bytes/first_diff offset+line+encoding+truncated+old+new)、blockers(code/path/slot/message/fix)；list 的 count/root/reports/id/verdict/valid/issues_count/order_id/run_id/report_digest/path/invalid(id/code/message)；verify 的 ok/valid/report_*/*_match/*_ok/checked/digests/issues；save 的 path/already/report_digest。result 非对象或不可解析返回 null，由页面沿用旧 Err。`ReportView.Payload` 保留原核心响应对象原文（写回边界）。
- `RebuildText.cs`（110 行，`RebuildPageText`）：旧展示/状态文案逐字搬运（StateTag / Pair / ReportVerdict / ReportDigest / EntryLine / Blockers / EntryDetail / Listing / Verification / VerifyStatus / SavedStatus），所有行格式、空值空格、全角标点与旧页一致。
- `RebuildReportPayload.cs`（20 行）：write-back 的唯一节点边界。`FromRaw(rawJson)` 持有核心响应原文，`Value` 用 `JsonSerializer.Deserialize<JsonObject>` 还原节点（不读/不改字段），并提供到 `JsonObject` 的隐式转换，让页面保持 `_svc.Rebuild.Save(_vm.Report.Payload, confirm, reason)` 这一既有 Save 签名调用。`JsonObject` 只在 `Value` 与隐式转换的签名/表达式中出现（4 个 token）；无 `JsonNode`。
- `RebuildPageViewModel.cs`（25 行）：`Report`（旧 _report）+ `EntryRows`（旧 _entryRows 的对象条目副本，按 entries 对象顺序对齐 EntriesList 行）；`Clear()` 对应旧 ClearDisplay 的 _report=null/_entryRows.Clear()，`AcceptReport(view)` 对应 ShowReport 的赋值与收集。VM 不发服务调用、不碰 UI、不保留 JSON 节点。

修改 `RebuildPage.xaml.cs`（256 → 164 行）：

- 删除 `using System.Text.Json.Nodes;`、_report 字段、_entryRows、Pair、StateTag 与全部 Json 节点读取/拼接；改 `_vm`、`RebuildViewParser.*`、`RebuildPageText.*`。
- OnVerify / OnShow → `RebuildViewParser.Report`；OnList → `Listing`；OnVerifyReport → `Verification`；OnSave → `Saved`（Save 入参为 `_vm.Report.Payload`）。
- ShowReport / ClearDisplay / OnEntryClick / 全部验证/确认/原因/错误码分支、服务未就绪分支、空 id 文案、_vm 状态变化、旧方法名、VirtualKey.Escape/Enter、NF-RB-* 错误文案全部保留。XAML 控件名、事件与旧锚点未动；RebuildPage.States.cs 未动。

### 关键语义保持

- Pair：old/new 仅对象才渲染 `digest (bytes B)`；非对象渲染 ∅（缺失 digest/bytes 的对象仍为 " (B)"）。
- StateTag：equal/different/missing/extra 四标记，其它值 `[` + ToUpperInvariant + `]`（空串 → "[]"）。
- Verdict 三态文案（identical/different/其它→阻断文案）、summary/by_kind、DigestText、entries 行、blocker 行、entry 点击详情（first_diff 分支 / state=="equal" 后缀 / 其它无后缀）、list 行、verify 行与 issues 行逐字保持。
- verify 的 ok 分支沿用旧 Truth：JSON true 或字符串 "true"（大小写不敏感）才成功；数字 null 缺失 false。
- 顺序与清空时机保持：OnVerify 先 ClearDisplay 再校验空 id；OnShow 空 id 早退不清、成功后 ClearDisplay+ShowReport；OnList 先 ClearDisplay；OnSave 的 confirm/reason 校验与状态文案同旧。
- entries 只收对象条目，_vm.EntryRows 与 EntriesList 行索引一一对应；blockers/reports/invalid/issues 同样只收对象条目。

### 测试与静态门

- `app/windows/tests/NFStudio.App.Core.Tests/RebuildViewTests.cs`（340 行）：typed view/parser 全字段（含嵌套 old/new/first_diff/blockers/listing/verify/save）、S 文本语义（number/string/object/中文引号）、Truth 布尔语义（JSON true、字符串 TrUe、false、数字、缺失、null）、非对象/非数组形状容错、文案逐字期望（verdict 三态、digest、entry 行/详情、blockers、listing、verification、verify/save 状态）、Payload JsonNode.DeepEquals 原文往返且保留页面不展示的字段、ViewModel 状态切换；Program.cs 仅追加 `RebuildViewTests.Run(Check)` 3 行（同 diff 另有并发 Constraint 接线）。
- `app/tests/test_windows_rebuild_typed_view.py`（258 行、7 条静态门）：页面禁止 token/旧边；页面走 typed VM/parser/text 与五个 `_svc.Rebuild.*` 调用；Domain UI-free 且旧节点类型只允许出现在 RebuildReportPayload.cs；旧文案/XAML 控件/事件/旧方法/States 接线；Core 测试接线与覆盖锚点。
- 用 `git show HEAD:...RebuildPage.xaml.cs` 与新版 page+Domain 逐条比旧字符串字面量：170 条唯一字面量在 page+Domain 中 0 缺失（含 States/XAML/Service 亦 0 缺失）。

## 验证证据（本机实跑，2026-12-25）

```
# Core 单测（含 RebuildViewTests.Run）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成：NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# 当前快照含并发 agent 改动：json_object 1181（baseline 1211）、json_node 151（baseline 152）、
# get_value_generic 234（<=234）、max_member_block_lines 123、member_blocks_ge_60 15、member_blocks_ge_100 1。
# 本轮贡献：页面 JsonObject -18，payload +4（净 -14）；页面 JsonNode -1，domain 未加 JsonNode（净 -1）。

# 新静态门
python -X utf8 -m pytest app/tests/test_windows_rebuild_typed_view.py -q --tb=short -p no:cacheprovider
# 7 passed in 0.25s

# 相关 V6 gate（V6-39 rebuild e2e）
python -X utf8 -m pytest app/tests/test_v6_39_e2e.py -q --tb=short -p no:cacheprovider
# 13 passed in 17.99s

# 其余 Windows 静态门（含 v6 页面/行为、UX states、XAML、i18n lint、质量棘轮、coverage）
python -X utf8 -m pytest app/tests/test_windows_rebuild_typed_view.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_states.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_i18n_lint.py -q --tb=short -p no:cacheprovider
# 57 passed in 7.52s
```

## 剩余 / 遗留

- 未做 WinUI 真机 UI smoke / 屏幕阅读器实测（本环境只做编译 + Core 单测 + 静态/e2e 门；XAML 未改，旧 `未跑` 注记仍在）。
- 未 commit；未改 baseline/threshold、GATES/SELF_AUDIT/conftest、.github 测试列表；未 git reset。
- 工作区中 GATES/SELF_AUDIT、其它 SUBAGENT 文件及并发页面改动不是本任务所做。新静态门文件未加入 .github 的显式 pytest 列表（该列表按约束不能动），需 lead 统一收口时决定是否登记。
- A-02 其余页面不在本任务范围。

## 设计偏差

- `RebuildService.Save(JsonObject report, ...)` 既有签名要求节点对象，而 RebuildService.cs 不在可改面；因此新增 `RebuildReportPayload` 作为 Domain 内唯一 write-back 节点边界（仿 MyActions 的 payload 边界）：parser 把核心响应原文存入 Payload，页面只透传 `_vm.Report.Payload`，由隐式转换还原 JsonObject。页面与其它 5 个 Domain 文件 0 旧节点 token；JsonNode 在整个 Domain/Rebuild 中 0。
- 旧代码在 summary/by_kind/isolation/run_ref 为「非 null 非对象」时会因 JsonNode 字符串索引抛 InvalidOperationException；新 parser 将这类形状视作缺失（空字段），属有意放宽的形状容错；核心正常返回对象时输出与旧页逐字一致（单测按固定文案断言）。
- 旧 `_entryRows` 是 ShowReport 时逐条收集的独立 List；新 `AcceptReport` 复制 report.Entries 到 EntryRows 以保持同样的列表隔离与索引语义；`_report` 字段由 `_vm.Report` 持有，Save 使用其 Payload 原文。
