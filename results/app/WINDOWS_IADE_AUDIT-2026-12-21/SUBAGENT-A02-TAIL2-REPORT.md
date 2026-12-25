# SUBAGENT-A02-TAIL2-REPORT — A-02「JsonObject 退场」：EvidenceGapPage + LocalModelPage typed view / parser / VM

- Timeline：tree=tree-8e24d54d8f5d9ac3 · task=a-02
- 日期：2026-12-26
- 范围：修改 app/windows/src/NFStudio.App/Pages/EvidenceGapPage.xaml.cs（201→195 行）与 app/windows/src/NFStudio.App/Pages/LocalModelPage.xaml.cs（289→269 行）；新增 app/windows/src/NFStudio.App.Core/Domain/EvidenceGap/**（4 文件、417 行）与 Domain/LocalModel/**（4 文件、469 行）；新增 app/windows/tests/NFStudio.App.Core.Tests/EvidenceGapViewTests.cs（335 行）与 LocalModelViewTests.cs（442 行）并在 Program.cs 追加 2 条接线；新增 app/tests/test_windows_evidencegap_typed_view.py（308 行、6 条静态门）与 app/tests/test_windows_localmodel_typed_view.py（378 行、6 条静态门）；本报告。未改 XAML / EvidenceGapService.cs / LocalModelService.cs / AppServices.cs / MainWindow / baseline / threshold / GATES / SELF_AUDIT / conftest / .github 测试列表；未 git reset/stash/checkout；未 commit。
- 结论：两页的 JsonObject / JsonNode / JsonArray / JsonValue / JsonElement / GetValue< / System.Text.Json / ToJsonString / JsonSerializer 全部为 0，旧 S/Arr/_lastReport/_providers/_runs 边已退场；两页分别经 Domain/EvidenceGap、Domain/LocalModel 的 typed view + parser + page ViewModel 读取。XAML 未改，所有服务调用与入参次序原样保留；旧页唯一字符串字面量 133/133、115/115 在 page+Domain 可找到。**不含**页面可见文案外迁。

## 做了什么

### Domain/EvidenceGap（4 文件、417 行）

- EvidenceGapText.cs（77 行）：CoreResponse → JsonElement 的唯一读边界（JsonSerializer.SerializeToElement；只用 JsonElement / JsonValueKind）。Text 复刻旧 PageUi.S（字符串原文；数字/布尔/对象/数组紧凑文本；缺键/null 空串）；Object 复刻 as 对象；ArrayItems 保留全部元素（含非对象/null）；ArrayCount 取原始数组长度；JsonLiteral 复刻旧 Arr（缺失/JSON null → "[]"，其余 ToJsonString 语义——字符串带引号）。Root 只接对象，Result 非对象/null/不可序列化返回 null。
- EvidenceGapViews.cs（148 行）：13 个 typed record — EvidenceGapReportView（id/status/ok/report_digest/subject/summary/assertions/gaps）、SubjectView（kind/id/path）、SummaryView（total/supported/needs_evidence/invalid_evidence/gaps）、AssertionView（state/id/kind/line/span{start,end}/citations 紧凑文本/text）、SpanView、GapView（id/reason/line/offset/end_offset/text/fix/fix_target）、FixTargetView（line/span/text_path/record_path/target_path/claim_ledgers_dir/evidence_dir/link_cmd/recheck_cmd）、LinkResultView（link_id/link_digest/gap_id/assertion_id/already/changed/claim_ref/status/gap_count/report_id/receipt_digest/report）、ClaimRefView（claim_id/ledger_id/evidence_sha256）、ReportListItemView（report_id/status/gap_count/subject/path）、LinkListItemView（link_id/link_count/subject/path）、InvalidView（path/code/message/fix）、ListView（count/invalid_count/list_digest/reports/links/invalid）。Subject/Summary/Span/FixTarget/ClaimRef/Report 在非对象时为 null；列表保留全部数组元素。
- EvidenceGapViewParser.cs（158 行）：3 个入口 — Report(audit/show) / Link(link) / Listing(list)；字段读取复刻旧页下标 + S/as 对象/AsArray/Count/Arr 语义，不调用服务、不做 IO、不重算 digest。
- EvidenceGapPageViewModel.cs（34 行）：替换旧 `_lastReport` 字段：CurrentReport / Listing / LinkResult + AcceptReport（接受 null，与旧赋值一致）/ AcceptListing / AcceptLink / GapAt(index)（越界或无报告返回 null）/ Clear。

### Domain/LocalModel（4 文件、469 行）

- LocalModelText.cs（96 行）：Root/Property/Text 复刻旧 PageUi.S；ArrayText 复刻旧 LocalModelPage.Arr（非数组 → "[]"；数组逐项 S 语义后 ", " 连接并包 []，字符串不加引号、null 元素为空）；JsonOr 复刻 `?.ToJsonString() ?? fallback`；ArrayItems / ObjectItems（只保留对象元素）/ ArrayCountOrNull（非数组为 null）/ StrictTrue（只有 JSON bool true 为真）。
- LocalModelViews.cs（138 行）：10 个 typed record — LocalModelProviderView（id/name/mode/model/timeout_ms/env_allowlist 文本/network_policy/provider_card_id/config_digest）、ProviderInvalidView（provider_id/code/message/fix）、ListView（count/invalid_count int?/list_digest/providers/invalid）、CheckView（ok/status/provider_id/mode/model/transport/version/detail/latency_ms/checked_at/config_digest/provider_card_digest/check_digest）、RunView（run_id/status/provider_id/mode/model/task_id/task_digest/context_call_id/context_digest/context_chars/output_digest/duration_ms/run_digest/usage/network/output + show 的 at/by/reason）、RunSummaryView（run_id/provider_id/model/status/run_digest）、RunInvalidView（run_id/code/message/fix）、RunListView（count/invalid_count int?/list_digest/runs/invalid）、IssueView（code/path/message/fix）、VerifyView（ok 文本/OkStrict/source/run_id/run_digest/recomputed_run_digest/verify_digest/issues）。Usage 默认 "{}"、Network 默认 "{}"、Output 默认 "null"、EnvAllowlist 默认 "[]"。
- LocalModelViewParser.cs（174 行）：7 个入口 — Provider(save/show) / Listing(provider-list) / Check / Run / RunRecord(show-run) / RunListing(list-runs) / Verify。字段读取复刻旧页 S/Arr/as 对象/is JsonArray/Count/ToJsonString 语义；Providers/Runs/Issues/Invalid 只保留对象元素，InvalidCount 保留原始数组长度（int?）。
- LocalModelPageViewModel.cs（61 行）：替换旧 `_providers` / `_runs` 两个 List：ProviderIds / RunIds + ProviderIdAt / RunIdAt（越界空串）；Listing / RunListing / CurrentProvider / CurrentCheck / CurrentRun / CurrentVerify；AcceptProviderList / AcceptRunList（接受 null 时清空 ids，与旧 Clear 行为一致）/ AcceptProvider / AcceptCheck / AcceptRun / AcceptVerify / Clear。

### 页面改动（XAML 未改）

- EvidenceGapPage：删除 using System.Text.Json.Nodes / System.Linq 与 Arr / S 读取；新增 using Domain.EvidenceGap + `_vm`。RenderReport(EvidenceGapReportView?) 用 `report ?? new EvidenceGapReportView()` 保持旧 null 展示（空字段、空列表、gaps=0 的「全部 supported…」文案）；audit/show → Parser.Report，link → Parser.Link（含 claim_ref/report），list → Parser.Listing；OnGapSelected 改 `_vm.GapAt(idx)` 取 typed gap + FixTarget。所有旧行格式/前缀/无障碍文案/失败分支逐字保留。
- LocalModelPage：删除 using System.Text.Json.Nodes / System.Linq 与 Arr；新增 using Domain.LocalModel + `_vm`。Save→Parser.Provider（null→"" 保持旧 c is null 分支）；List→Parser.Listing；Show→Parser.Provider ?? new View（null 时 env_allowlist 仍为 "[]"，与旧 Arr(null) 一致）；Check/Run/Verify→各自 parser ?? new View；Run→Parser.Run；ListRuns→Parser.RunListing；RunShow→Parser.RunRecord；选中行用 `_vm.ProviderIds.Count / ProviderIdAt(i)`、`_vm.RunIds.Count / RunIdAt(i)`（越界/无效行不覆盖输入框，保持旧行为）；ClearOutputs→`_vm.Clear()`。所有旧行格式/前缀/失败文案/AutomationProperties 逐字保留。
- 服务调用与参数：EvidenceGap 的 AuditCandidate/AuditSubmission/AuditText/LinkCandidate/Show/List，LocalModel 的 SaveConfig/List/Show/Check/Run/ListRuns/ShowRun/Verify 及 confirm/reason 计算（LocalModel OnRun 的 ReasonBox→ConfirmReasonBox 回退）全部同旧页。校验未改。

### 关键语义保持

- 文本：缺失/JSON null → ""；字符串原文；数字/布尔/对象/数组 → 紧凑 JSON 文本（与 PageUi.S 逐类对照测试）。
- EvidenceGap citations：旧 Arr 用 ToJsonString（字符串带引号）且 null/缺失 → "[]"；新 JsonLiteral 同语义（unicode/对象/数组逐类对 LegacyArr 对照）。
- EvidenceGap Span/FixTarget/ClaimRef/Report/Subject/Summary 仅当对象时存在，否则 null；数组元素（含非对象/null）保留为「空字段 view」，与旧页对 null 元素的 S 语义一致（旧页对非空标量元素本会异常，新实现更宽容，仅畸形响应差异）。
- EvidenceGap list.invalid：InvalidCount 取原始数组长度（含非对象项），行遍历保留全部元素（S(null) → 空字段）。
- LocalModel env_allowlist：ArrayText 对 ["PATH","HOME"] → "[PATH, HOME]"；[1,true,null,"x"] → "[1, true, , x]"（与旧 Arr 的 S 语义一致）。非数组/缺失/null → "[]"。
- LocalModel list invalid 计数：旧 `(invalid as JsonArray)?.Count` 非数组为 null → 拼接为空串（不是 0）；新 int? 保留同一显示：空数组 "0"、缺失/非数组 ""。
- LocalModel providers/runs/invalid 列表遍历跳过非对象元素（旧 `if (x is not JsonObject o) continue`），InvalidCount 仍按原始数组长度。
- LocalModel usage/network/output：缺失或 JSON null → "{}"/"{}"/"null"；对象/数组/字符串取紧凑 JSON 文本。run 与 show-run 共用一个 LocalModelRunView（并集字段；show 路径只显示其字段，run 路径只显示其字段）。
- LocalModel verify：Ok 文本按旧 S 展示；OkStrict 复刻旧 `ok?.GetValue<bool>() == true`——只有 JSON bool true 清空 FailureReasonText，字符串 "TRUE"/数字 1/false/缺失都不清空。issues 仅保留对象元素。
- 保留 Err(r)（PageUi.Err）仅用于错误信封格式化（无 JSON 节点接触）。

## 验证证据（本机实跑，2026-12-26）

```
# Core 单测（含 EvidenceGapViewTests.Run + LocalModelViewTests.Run；同批已有并发 agent 的测试）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成 NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误（exit 0）

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# 当前快照：json_object 1052（baseline 1080）、json_node 136（<=142）、get_value_generic 62（<=99）、ensure_calls 102（=102）、
# async_void 0、null_forgiving 0、empty_catch 0、max_member_block_lines 123（=123）、member_blocks_ge_60 14（=14）、member_blocks_ge_100 1（=1）

# 新静态门 + 相关 v6 gate + 通用 Windows 静态门
python -X utf8 -m pytest app/tests/test_windows_evidencegap_typed_view.py app/tests/test_windows_localmodel_typed_view.py app/tests/test_v6_55_e2e.py app/tests/test_v6_51_e2e.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_states.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_i18n_lint.py -q --tb=short -p no:cacheprovider
# 90 passed in 23.74s（含新静态门 12 条）

git diff --check
# exit 0

# 自检（page token 旧→新）
# EvidenceGapPage: JsonObject 8→0, JsonNode 2→0, JsonArray 5→0, JsonValue 0→0, JsonElement 0→0, GetValue< 0→0, System.Text.Json 1→0, ToJsonString 1→0
# LocalModelPage: JsonObject 7→0, JsonNode 1→0, JsonArray 8→0, JsonValue 0→0, JsonElement 0→0, GetValue< 1→0, System.Text.Json 1→0, ToJsonString 4→0
# 旧页唯一字符串字面量：EvidenceGap 133/133、LocalModel 115/115 可在 page+Domain 找到；缺失 0
# Domain 全文件 0 旧节点类型 / 0 GetValue< / 0 服务调用 / 0 Microsoft.UI.Xaml
```

新 Core 测试覆盖（EvidenceGapViewTests 335 行 / LocalModelViewTests 442 行）：Text 与 LegacyS 逐值对照（null/字符串/数字/布尔/对象/数组/unicode）；EvidenceGap JsonLiteral 对 LegacyArr 逐值对照；LocalModel ArrayText 对 LegacyArr 逐值对照（含 null/混合元素）；JsonOr 对 ToJsonString；Object/ArrayItems/ObjectItems/ArrayCount/ArrayCountOrNull/StrictTrue/Root；EvidenceGap report 全字段/缺省/非对象/非数组/混合数组/citations 字符串与数字/span 非对象/fix_target 子对象；link 全字段/claim_ref/report/非对象；listing reports/links/invalid 全字段 + 原始 InvalidCount；LocalModel provider/check/run/run record/run listing/verify 全字段 + 缺省/非对象/非数组/混合数组/usage/network/output 缺省；Verify ok 文本与 strict bool 分离（bool true / "TRUE" / 1 / 缺失）；两页 ViewModel 初始/接受/越界/清空/接受 null；全部 parser 的 Error envelope / null result / 非对象 result 边界。

新静态门（各 6 条）：页面 0 JSON 类型/旧 S·Arr·Truth/旧状态字段/节点下标；typed parser 调用点计数 + ViewModel 接受点计数 + 未就绪分支计数（EvidenceGap 4、LocalModel 8）+ 服务调用精确锚点；Domain UI-free/旧节点 0/文本助手与 Views/Parser/VM 关键锚点；XAML 事件集合/控件全量集合/旧文案/a11y/键盘锚点；Core 测试接线与 100+ 条测试标签覆盖锚点。

## 剩余 / 遗留

- 未做 WinUI 真机 UI smoke / 屏幕读屏器实测（本环境只做编译 + Core 单测 + 静态/e2e 门；XAML 未改，旧「未跑」注记仍在）。
- 未 commit；未改 baseline/threshold、GATES / SELF_AUDIT / conftest、.github 测试列表；未 git reset。新静态门未登记进 .github 显式 pytest 列表（按约束不动该列表，留给 lead 收口）。
- 工作区中其他页面/Domain/tests 的改动（AssemblyView / CommandPalette / HumanConfirm / ReadingSet / OfflineTaskPackage / Iade 等）与 app/results/GATES.json / SELF_AUDIT.json 修改及根目录临时物是并发会话或既有状态，不属于本任务改动；本报告数字为并发改动回稳后的最终复跑结果。
- 两页真机点击行为（EvidenceGap audit/link/show/list 与 gap 选中跳转；LocalModel save/list/show/check/run/list-runs/show-run/verify）仍依赖 lead 的端到端/实机阶段；A-02 其他页面不在本任务范围。

## 设计偏差

- 与 ContextPage / TaskCenterPage 同型：展示文案与行格式保留在页面，Domain 仅做 typed 读取语义（S/Arr/as 对象/is 数组/Count/JsonLiteral 等），不是文案拼装器。旧页 133/115 条唯一字符串字面量仍全部可在 page+Domain 找到；页面可见文案零外迁。
- 对畸形响应更宽容：旧页对「非空标量数组元素」取下标会抛异常，本次 typed view 读成空字段；旧页对非数组 `gaps`/`reports` 调 AsArray 会抛异常，本次读成空列表。正常核心响应完全一致。
- LocalModel local-model-run 与 local-model-show 共用一个 LocalModelRunView（字段并集）：run 路径只显示 run 字段（usage/network/output/…），show 路径只显示 show 字段（at/by/reason/output）；缺省默认值保持旧 ToJsonString 回退。
- LocalModel OnShow 在解析为 null 时使用 `new LocalModelProviderView()` 让 env_allowlist 保持 "[]"，复刻旧 Arr(null)；OnConfig 仍保留旧 `c is null ? ""` 特判（parse 为 null 时整行空串）。
- ViewModel 除页面实际用到的 id 列表外，额外保存最近一次 typed 视图（CurrentReport/Listing/LinkResult、Listing/RunListing/CurrentProvider/CurrentCheck/CurrentRun/CurrentVerify）供测试与后续扩展；页面显示仍按旧控制流重画，不依赖这些附加状态改变 UI 行为。
- Domain 注释中曾出现旧类型名/GetValue< 字样，为保证「Domain 0 旧节点 token」静态门严格成立，已改写为中文语义描述（代码未变）。
