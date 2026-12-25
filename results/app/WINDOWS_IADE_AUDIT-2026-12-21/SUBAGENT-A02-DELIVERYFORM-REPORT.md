# SUBAGENT-A02-DELIVERYFORM-REPORT — A-02「JsonObject 退场」：DeliveryFormPage typed view / parser / draft / payload / VM

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-26
- 范围：仅 `app/windows/src/NFStudio.App/Pages/DeliveryFormPage.xaml.cs`；新增 `app/windows/src/NFStudio.App.Core/Domain/DeliveryForm/**`（7 文件）；新增 `app/windows/tests/NFStudio.App.Core.Tests/DeliveryFormViewTests.cs` + `Program.cs` 追加 3 行 DeliveryForm 接线；新增 `app/tests/test_windows_deliveryform_typed_view.py`；本报告。未改 XAML / DeliveryFormService.cs / AppServices.cs；未改 baseline/threshold、GATES/SELF_AUDIT/conftest、.github 测试列表；未 git reset/stash/checkout；未 commit。`Program.cs` 同一 diff 里另有并发 agent 的 ProjectionSpec/TaskCenter 接线，非本任务改动，未触碰。
- 结论：DeliveryFormPage 的注册表加载/列表/详情/选单/交付校验路径已全部切到 typed view model；页面旧 JSON 节点 token 清零（JsonObject 13→0、JsonArray 15→0、JsonValue 1→0、GetValue< 1→0、System.Text.Json 1→0、JsonElement/JsonDocument/JsonSerializer 0→0）。XAML 未改，三个 DeliveryFormService 调用（List/Show/Check）原样留在页面；旧页 85 条唯一字符串字面量在 page+Domain 中 85/85 可找到，0 缺失。

## 做了什么

新增 `app/windows/src/NFStudio.App.Core/Domain/DeliveryForm/`（7 文件，402 行）：

- `DeliveryFormViews.cs`（72 行）：typed view — DeliveryFormEntryView（id/version/title/source kind+pack+path/form_digest/required_units 文本+order+target_formats 文本与 pretty/checks/required 计数）、DeliveryFormConflictView（kind/id/message/fix）、DeliveryFormInvalidView（path/code/message/fix）、DeliveryFormRegistryView（registry_digest、counts 三个文本、FormsCount 原始数组长度、Forms/Conflicts/Invalids 对象条目）、DeliveryFormCheckIssueView（code/path/unit_id/message/fix）、DeliveryFormCheckView（Passed 严格布尔/check_digest/form_digest/form_id/form_version/IssueCount 原始数组长度/Issues 对象条目）。
- `DeliveryFormJson.cs`（80 行）：CoreResponse → JsonElement 的唯一读边界（JsonSerializer.SerializeToElement；只读 JsonElement，不使用旧节点类型）。NodeText/Text 复刻旧 PageUi.S（null/缺失为空，字符串原文，其它值紧凑 JSON 文本）；ObjectItems 只收对象条目（旧 is JsonObject 过滤）；ArrayCount 复刻旧 (as JsonArray)?.Count/arr.Count（含非对象条目）；IsTrue 复刻旧 passed 的 TryGetValue<bool>（仅 JSON true）；PrettyArray 复刻旧 `target_formats is JsonArray ? ToString() : null` 的缩进 JSON 文本（JsonSerializer.Serialize + WriteIndented=true 与 net8 JsonNode.ToString() 同输出，单测直接对照）。
- `DeliveryFormViewParser.cs`（110 行）：Registry（form-list → typed registry）、Form（form-show 的 result.form → typed entry）、Check（form-check → typed report）。result 非对象 / form 缺失或非对象返回 null，由页面沿用旧 Err/失败分支。
- `DeliveryFormText.cs`（60 行，DeliveryFormPageText）：旧展示/状态文案逐字搬运 — FormLabel（含 Short 截 16 字 + …、来源 pack 后缀、pretty formats）、ConflictLine、InvalidLine、RegistryDigest、Loaded、Detail（形态/source/path/form_digest/required_units/order/target_formats/checks 四行）、Selected、IssueLine、CheckStatus、CheckDigest、CheckIssuesSummary。字段顺序、分隔符、全角标点、空值空格与旧页一致。
- `DeliveryFormDraft.cs`（35 行）：typed 校验草稿 DeliveryFormCheckDraft.FromInputs + SplitCsv（换行与全角逗号→逗号、逐段 Trim、丢空段；formats Trim 后空→null；version Trim 后空→null），旧 SplitCsv 语义保持。
- `DeliveryFormPayload.cs`（18 行）：唯一旧节点类型边界。既有 DeliveryFormService.Check 签名接 JsonArray，这里只把 typed IReadOnlyList<string> 原样装成新 JsonArray（Array / OptionalArray）；不读 CoreResponse、不构造业务 JSON、不改写输入。
- `DeliveryFormPageViewModel.cs`（27 行）：替代旧 `_forms` 字段。Forms/FormsCount 暴露 typed 注册表；AcceptRegistry 只在 List 成功解析后调用（失败时保留上一份注册表，与旧页一致）；FindForm 按旧顺序取首个 id 相等的对象条目；VM 不发服务调用、不碰 UI、不保留 JSON 节点类型。

修改 `DeliveryFormPage.xaml.cs`（213 → 164 行）：

- 删除 `using System.Text.Json.Nodes;`、`Short`、`JsonArray _forms`、`FormById`、`SplitCsv` 与全部 JSON 节点读取/拼接；改 `_vm` / DeliveryFormViewParser.* / DeliveryFormPageText.* / DeliveryFormCheckDraft / DeliveryFormPayload。
- RefreshList → `DeliveryFormViewParser.Registry(_svc.DeliveryForms.List())`；失败走旧 Err + "读取交付形态注册表失败"；成功 `_vm.AcceptRegistry(registry)`，按旧顺序向 FormList/OrderFormBox 加 FormLabel，再追加冲突/非法行，摘要与 Loaded 原文案。
- ShowSelected → `DeliveryFormViewParser.Form(_svc.DeliveryForms.Show(id))`；空服务/失败仍走旧 "服务未就绪"/Err(res)；成功 Detail(form)。
- OnOrderFormChanged → `_vm.FindForm(id)`（旧 FormById）+ ShowSelected(id) + Selected(id, o)。
- OnCheck → `DeliveryFormCheckDraft.FromInputs(id, UnitsBox.Text, FormatsBox.Text, VersionBox.Text)`，再 `_svc.DeliveryForms.Check(draft.Id, DeliveryFormPayload.Array(draft.Units), DeliveryFormPayload.OptionalArray(draft.Formats), draft.Version)`（同一服务、同一入参次序/语义）；报告经 `DeliveryFormViewParser.Check(res)`，issues 逐条 IssueLine，状态/摘要/错误 gating（IssueCount > 0 && ErrorText.Text.Length == 0）原样。
- 保留全部旧控件名/事件处理器/方法名/AccessKey/TabIndex 无关的 XAML 原样、AutomationProperties、旧字面量与 NF-DF / V6-29 / "未实跑" 注释锚点。

### 关键语义保持

- 旧 PageUi.S：缺失/JSON null → ""，字符串原文，数字/布尔/对象/数组 → 紧凑 JSON 文本；required_units/order/target_formats（详情/已选）走紧凑文本，list 标签的 formats 走旧 `JsonArray.ToString()` 缩进文本——view 同时保留 TargetFormatsText 与 TargetFormatsPretty，单测用旧 JsonNode 逻辑逐字对照 3 个形态标签（含中文、非数组、null、数字/布尔等混合）。
- forms 原始数组长度与对象条目分离：FormsCount = forms 数组原始长度（含 "skip"/null/5 等非对象条目），Forms 只含对象条目；issues 同理 IssueCount 原始长度、Issues 只含对象。ratchet 语义下旧 `_forms.Count` / `arr.Count` 的计数不变。
- passed 严格布尔：仅 JSON true；字符串 "true"/"TRUE"、1、0、null、{}、[]、缺失都为 false（与旧 `TryGetValue<bool>` 一致）。
- List 失败时 `_vm` 不 AcceptRegistry，保留上一份注册表；成功才替换（旧 `_forms` 只在成功分支赋值）。
- `_loading` 启停、清空列表/摘要/错误的顺序、服务未就绪 3 个分支不变；RefreshList 的 _loading=false 计数 2（失败分支 + 成功末尾）。
- ShowSelected 仅在 res 为 null 时 "服务未就绪"，否则 Err(res)；成功但缺 form 对象同样走 Err(res)，不静默显示旧详情。

### 测试与静态门

- `app/windows/tests/NFStudio.App.Core.Tests/DeliveryFormViewTests.cs`（381 行，6 组）：Json 语义（NodeText 对照 LegacyS 11 种 JSON、Text/字段、IsTrue 严格、ObjectItems 只收对象、ArrayCount、PrettyArray 对照 legacy ToString、Root 非对象）；Registry（2 形态 + 非对象 entries 的原始计数、conflict/invalid 过滤、3 个 FormLabel 对照 legacy 构造、pretty/compact 文本、Short 截断、空/非数组容错、非对象 result null）；Form（Detail/Selected 对照 legacy、source/path、null/非对象 result）；Check（IssueLine 对照 legacy、IssueCount 原始计数、严格 passed、状态/摘要文案、digest、缺失 issue 字段）；Draft/Payload（SplitCsv 全角逗号/换行/Trim/空段、formats/version null、Payload 与 legacy JsonArray 对照、OptionalArray、Check 签名形态）；ViewModel（初态空、Accept 替换、FindForm 首个重复 id、null 拒绝）。Program.cs 仅追加 3 行 DeliveryFormViewTests.Run(Check) 接线。
- `app/tests/test_windows_deliveryform_typed_view.py`（285 行、7 条静态门）：页面禁止 token/旧边（含 JsonElement/JsonDocument/JsonSerializer/ToJsonString/Parse/_forms/FormById/SplitCsv）；页面走 typed parser/text/VM/draft/payload 与 List/Show/Check 三服务调用形态；Domain UI-free 且旧节点类型只允许出现在 DeliveryFormPayload.cs（其余 6 文件 JsonObject/JsonNode/JsonArray/JsonValue 0）；Json/Parser/Views/Draft/Text 锚点；旧控件/事件/无障碍/v6_29 静态面（form-list/delivery_form/AccessKey/AutomationProperties）；Core 测试接线与覆盖锚点。
- 历史字面量比对（自检）：git show HEAD 的旧 DeliveryFormPage.xaml.cs 85 条唯一字符串字面量 → 新 page+7 Domain 文件 0 缺失。

## 验证证据（本机实跑，2026-12-26）

```
# Core 单测（含 DeliveryFormViewTests.Run；同批含并发 ProjectionSpec/TaskCenter 测试）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成 NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误（exit 0）

# 新静态门 + 相关 v6_29 全量
python -X utf8 -m pytest app/tests/test_windows_deliveryform_typed_view.py app/tests/test_v6_29_e2e.py -q --tb=short -p no:cacheprovider
# 22 passed in 5.87s（7 新静态门 + 15 v6_29）

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# 最终快照（含并发 agent 改动）：json_object 1080（baseline 1115）、json_node 142（<=143）、get_value_generic 99（<=105）、ensure_calls 102（=102）、max_member_block_lines 123（=123）、member_blocks_ge_60 14（<=14）、member_blocks_ge_100 1（<=1）、cancellation_token 26（=26）。
# 本轮贡献：页面 JsonObject −13、JsonArray −15、JsonValue −1、GetValue< −1、System.Text.Json −1；新 Domain 文件不增加 json_object/json_node/get_value_generic 计数（唯一旧节点命名空间只在 DeliveryFormPayload.cs，且只构造 JsonArray 请求入参；JsonObject/JsonNode 0）。
# 其余差值来自并发 ProjectionSpec/TaskCenter agent，不归本任务。

# 其余 Windows 静态门
python -X utf8 -m pytest app/tests/test_windows_deliveryform_typed_view.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_states.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_i18n_lint.py -q --tb=short -p no:cacheprovider
# 57 passed in 8.01s

# i18n lint（无 baseline 改动）
python -X utf8 scripts/windows_i18n_lint.py --check
# {"ok": true, "xaml_untagged": 0, "cjk_code_literals": 2031, "baseline_cjk_code_literals": 2070}

git diff --check
# exit 0
```

页面 token 前后（对 HEAD 的 DeliveryFormPage.xaml.cs 用正则计数，自检）：JsonObject 13→0、JsonArray 15→0、JsonValue 1→0、GetValue< 1→0、System.Text.Json 1→0；JsonNode/JsonElement/JsonDocument/JsonSerializer 新页 0。

## 剩余 / 遗留

- 未做 WinUI 真机 UI smoke / 屏幕读屏器实测（本环境只做编译 + Core 单测 + 静态/e2e 门；XAML 未改，旧 "未实跑" 注记仍在）。
- 未 commit；未改 baseline/threshold、GATES/SELF_AUDIT/conftest、.github 测试列表；未 git reset。
- 新静态门未加入 .github 的显式 pytest 列表（按约束不动该列表），需 lead 统一收口时决定是否登记。
- A-02 其余页面不在本任务范围；工作区中 ProjectionSpec/TaskCenter 等并发改动、app/results/GATES.json 与 SELF_AUDIT.json 的既有修改、根目录既有未跟踪临时物不是本任务所做。

## 设计偏差

- `DeliveryFormService.Check` 既有签名接收 JsonArray（及 JsonArray? formats），服务文件不在可改面，因此新增 `DeliveryFormPayload.cs` 作为 Domain 内唯一请求载体边界：把 typed `DeliveryFormCheckDraft` 的字符串列表装成新的 JsonArray 传给服务，页面不出现旧节点类型 token。与 InputLock 的文档句柄不同，本页无跨调用保留的核心 JSON（List/Show/Check 结果解析后即弃），所以无需 JsonObject 包装类。
- 旧页 list 标签对 target_formats 用 `JsonArray.ToString()`（缩进 JSON），而详情/已选用 `PageUi.S`（紧凑 JSON）；新 view 分离 `TargetFormatsPretty` 与 `TargetFormatsText` 两个字段，以避免统一成 compact 造成显示文本漂移；tests 用 legacy JsonNode.ToString() 对照（net8 实测两者一致，单测已覆盖）。
- 旧页 `(as JsonArray)?.Count` / `arr.Count` 的原始计数与只遍历对象条目的显示集合不同（含非对象条目），新 view 保留 FormsCount/IssueCount 原始计数 + Forms/Issues 对象条目列表，单测覆盖。
- 旧页 `passed` 用 `JsonValue.TryGetValue<bool>`（仅 JSON true），与 PageUi.Truth 的字符串兼容语义不同；新 view 用 JsonValueKind.True 严格判读，与旧页一致。
