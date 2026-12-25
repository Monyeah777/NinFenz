# SUBAGENT-A02-PROTECTIONLOCK-REPORT — A-02「JsonObject 退场」：ProtectionLockPage typed view / parser / payload / VM

- Timeline：`tree=tree-8e24d54d8f5d9ac3` · `task=a-02`
- 日期：2026-12-25
- 范围：仅 `app/windows/src/NFStudio.App/Pages/ProtectionLockPage.xaml.cs`；新增 `app/windows/src/NFStudio.App.Core/Domain/ProtectionLock/**`（6 文件）；新增 `app/windows/tests/NFStudio.App.Core.Tests/ProtectionLockViewTests.cs` + `Program.cs` 追加 3 行 ProtectionLock 接线；新增 `app/tests/test_windows_protectionlock_typed_view.py`；本报告。未改 XAML / ProtectionLockService.cs / AppServices.cs；未改 baseline/threshold、GATES/SELF_AUDIT/conftest、.github 测试列表；未 git reset/stash/checkout；未 commit。`Program.cs` 同一 diff 里另有并发 agent 的 ProjectionViewTests 接线，非本任务改动，未触碰。
- 结论：ProtectionLockPage 的读/展示/请求构造路径已全部切到 typed view model；页面旧 JSON 节点 token 清零（JsonObject 16→0、JsonNode 0→0、JsonArray 4→0、JsonValue 0→0、GetValue< 2→0、System.Text.Json 1→0、ToJsonString 2→0、PageUi.S 0→0；_svc.Ensure() 5→5 保留）。XAML 未改，五个 ProtectionLockService 调用（List/Show/Create/Release/CheckChange）原样留在页面；旧页 104 条唯一字符串字面量在 page+Domain 中 104/104 可找到。

## 做了什么

新增 `app/windows/src/NFStudio.App.Core/Domain/ProtectionLock/`（6 文件、约 542 行）：

- `ProtectionLockViews.cs`（109 行）：typed view — ProtectionLockTargetView、ProtectionLockPrincipalView、ProtectionLockRecordView、ProtectionLockRowView、ProtectionLockInvalidView、ProtectionLockListView、ProtectionLockShowView、ProtectionLockCreateView、ProtectionLockReleaseView、ProtectionLockViolationView、ProtectionLockCheckView。文本字段保持旧 PageUi.S 语义（缺失/null 空串、字符串原文、其它值紧凑 JSON 文本）。
- `ProtectionLockJson.cs`（83 行）：CoreResponse → JsonElement 的唯一读边界（JsonSerializer.SerializeToElement；只读 JsonElement/JsonValueKind，不使用旧节点类型）。NodeText/Text 复刻旧 S；IsTrue 复刻旧页对 stale/blocked 的严格布尔（仅 JSON true）；CompactJson 复刻旧 S(prop?.ToJsonString())；ObjectItems 只收对象条目，ArrayItems 按旧数组遍历保留全部条目。
- `ProtectionLockViewParser.cs`（162 行）：Listing / Show / Created / Released / Checked 五个入口。覆盖 list 的 total/count/active_count/released_count/invalid_count、locks 记录（id/target{kind,path,pointer,line_start,line_end,selector{collection,id}}/digest/reason/locked_by{id,kind,name}/locked_at/status/released_by/released_at/release_reason/previous_lock_digests/lock_digest/stale/current_digest/record_path）与 invalid{path,code,message}；show 的 lock/stale/current_digest；create 的 lock_id/already/changed/record_path/lock_digest/record；release 的 lock_id/already/changed/record_path/record；check-change 的 blocked/decision/changes_checked/active_locks/violations{code,lock_id,reason,path,fix}。result 非对象或不可解析返回 null，由页面沿用旧 ShowError 分支。
- `ProtectionLockText.cs`（80 行，ProtectionLockPageText）：旧展示/状态文案逐字搬运（TargetLocation / LockItem / ListStatus / Show / CreateStatus / ReleaseStatus / CheckStatus），字段顺序、分隔符、全角标点、空值空格与旧页一致。
- `ProtectionLockPayloads.cs`（84 行）：请求构造 / write-back 的唯一节点边界。ProtectionLockPayloads.Target 按旧 BuildTarget 组 kind/path、field pointer Trim 后非空才写、block int.TryParse 起止行、slot 恒有 selector 且 collection/id 各自 Trim 后非空才写；Changes 按旧 OnCheck 组单条 {path,before,after}（path 由页面 Trim，before/after 原文）。ProtectionTargetPayload / ProtectionChangesPayload 各提供到 JsonObject / JsonArray 的隐式转换，页面直接透传，不写节点类型名。
- `ProtectionLockPageViewModel.cs`（25 行）：LockIds（旧 _ids 的 typed 形态，按 list 结果对象条目顺序对齐 LocksList 行）；Clear 对应旧 _ids.Clear()；AcceptList(view) 从 typed rows 复制 id；IdAt(index) 对应旧 OnLockSelected 的 `i >= 0 && i < _ids.Count` 边界。VM 不发服务调用、不碰 UI、不保留 JSON 节点。

修改 `ProtectionLockPage.xaml.cs`（197 → 140 行）：

- 删除 `using System.Text.Json.Nodes;`、`using System.Collections.Generic;`、_ids 字段、BuildTarget 与全部 JSON 节点读取/拼接；改 `_vm`、ProtectionLockViewParser.*、ProtectionLockPageText.*、ProtectionLockPayloads.*。
- OnList → Listing；OnShow → Show；OnCreate → Created；OnRelease → Released；OnCheck → Checked；OnLockSelected → _vm.IdAt(LocksList.SelectedIndex)。
- 保留 `_svc.Ensure()` 的 5 个服务未就绪分支、ShowError/Err 包装、旧方法名、空/错误路径、AutomationProperties.SetName 文案与全部旧页面字面量；XAML 控件名、事件与 v6_61 静态锚点未动。
- 页面仍保留五个既有调用：`_svc.ProtectionLocks.Require().List/Show/Create/Release/CheckChange`，Create/Release 的入参顺序与 ConfirmCheck.IsChecked == true 语义不变。

### 关键语义保持

- 旧 S：缺失/JSON null → ""，字符串原文，数字/布尔/对象/数组 → 紧凑 JSON 文本；list 的 total/count 等字段混合字符串/数字也按此呈现。
- stale（list 行）与 blocked（check-change）走旧页严格布尔：仅 JSON true 为 true；字符串 "true"、数字、对象等为 false（旧页 GetValue<bool>() 对非布尔会抛 InvalidOperationException，新 parser 将其视作 false，属有意容错）。
- check-change verdict 前缀仍由 blocked 布尔决定（blocked ? "blocked" : "allow"），decision 字段只作展示；violations 每条都按旧格式 `[BLOCKED code] 锁 lock_id · 原因:reason · 路径:path · 修复:fix` 加换行 拼，空表只输出 verdict。
- list：locks 只收对象条目（旧的 is JsonObject 过滤），invalid 按旧数组遍历保留所有条目（null/杂项字段退为空串）。LockItem 在 status == "released" 时追加 ` · 已释放 by <released_by.name> 原因:<release_reason>`；stale true 追加 ` · STALE(锁外已改)`。
- show/release 的 previous_lock_digests 走 CompactJson（等价旧 S(prop?.ToJsonString())：数组输出紧凑 JSON 原文，字符串保留引号，null/缺失为空串）。
- Create 成功且 record.id 非空白才回填 IdBox（对应旧 rec is not null && !IsNullOrWhiteSpace(S(rec["id"]))）。
- VM 的 LockIds 与 LocksList 行索引一一对应；AcceptList 复制 id 列表，Clear 清空；IdAt 越界返回 null。

### 测试与静态门

- `app/windows/tests/NFStudio.App.Core.Tests/ProtectionLockViewTests.cs`（402 行）：typed view/parser 全字段（list/show/create/release/check-change 含嵌套 target/selector/principal/record/violation）、S 文本语义与旧 LegacyS 对照（number/string/bool/object/array/中文/转义）、严格布尔（JSON true vs 字符串 "true"/数字/null/缺失）、CompactJson（数组/字符串/ null/缺失）、非对象/非数组形状容错、全部旧文案逐字期望（lock item field/block/slot/released/odd、list status 含 INVALID 空位、show、create、release、check blocked/allow/string-true/junk-verdict）、BuildTarget 各 kind 的 payload 精确 JSON 与隐式转换（含 fresh value）、changes payload 三键与中文换行原文、ViewModel 状态切换/边界/accept null；Program.cs 仅追加 `ProtectionLockViewTests.Run(Check)` 3 行（同 diff 另有并发 Projection 接线）。
- `app/tests/test_windows_protectionlock_typed_view.py`（243 行、7 条静态门）：页面禁止 token/旧边；页面走 typed VM/parser/text/payload 与五个 `_svc.ProtectionLocks.Require().*` 调用；Domain UI-free 且旧节点类型只允许出现在 ProtectionLockPayloads.cs；旧文案/旧 BuildTarget 逻辑迁移/ XAML 控件与事件/无障碍锚点；Core 测试接线与覆盖锚点。
- 旧页 104 条唯一字符串字面量在 page+Domain 中 0 缺失（额外用 git show HEAD:ProtectionLockPage.xaml.cs 提取比对）。

## 验证证据（本机实跑，2026-12-25）

```
# Core 单测（含 ProtectionLockViewTests.Run）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成：NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误（exit 0）

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)

# 新静态门
python -X utf8 -m pytest app/tests/test_windows_protectionlock_typed_view.py -q --tb=short -p no:cacheprovider
# 7 passed in 0.31s

# 相关 V6 gate（V6-61 protection lock e2e，含 Studio 静态接线）
python -X utf8 -m pytest app/tests/test_v6_61_e2e.py -q --tb=short -p no:cacheprovider
# 14 passed in 8.96s

# 其余 Windows 静态门（v6 页面/行为、UX states、XAML、质量棘轮、coverage、i18n lint）
python -X utf8 -m pytest app/tests/test_windows_protectionlock_typed_view.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_states.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_i18n_lint.py -q --tb=short -p no:cacheprovider
# 57 passed in 6.11s

# 历史字面量比对（自检）
# 旧 ProtectionLockPage.xaml.cs 104 条唯一字符串字面量 → 新 page+Domain 0 缺失

git diff --check -- app/windows/src/NFStudio.App/Pages/ProtectionLockPage.xaml.cs app/windows/tests/NFStudio.App.Core.Tests/Program.cs
# exit 0
```

棘轮当前快照（含并发 agent 改动）：json_object 1156（baseline 1181）、json_node 151（<=151）、get_value_generic 228（<=234）、ensure_calls 102、max_member_block_lines 123、member_blocks_ge_60 15、member_blocks_ge_100 1。本轮贡献：页面 JsonObject −16、payload 边界 +5（净 −11）；页面 GetValue< −2；JsonNode 净 0（未新增）；未产生 >=60 行成员块。

## 剩余 / 遗留

- 未做 WinUI 真机 UI smoke / 屏幕读屏器实测（本环境只做编译 + Core 单测 + 静态/e2e 门；XAML 未改，旧 `未跑` 注记仍在）。
- 未 commit；未改 baseline/threshold、GATES/SELF_AUDIT/conftest、.github 测试列表；未 git reset。
- 工作区中 GATES/SELF_AUDIT、Projection 相关页面/Domain/测试/报告、根目录既有未跟踪临时物不是本任务所做；新静态门未加入 .github 的显式 pytest 列表（按约束不动该列表），需 lead 统一收口时决定是否登记。
- A-02 其余页面不在本任务范围。

## 设计偏差

- `ProtectionLockService.Create(JsonObject target, ...)` / `CheckChange(JsonArray changes)` 既有签名接收节点对象且 ProtectionLockService.cs 不在可改面，因此新增 `ProtectionLockPayloads.cs` 作为 Domain 内唯一请求节点边界（TargetPayload/ChangesPayload + 到 JsonObject/JsonArray 的隐式转换）。页面与其它 5 个 Domain 文件 0 旧节点类型 token；JsonNode 在整个 Domain/ProtectionLock 中 0，未用 GetValue<。
- 旧页 stale/blocked 使用 GetValue<bool>() == true，遇字符串/数字/对象会抛异常；新 parser 视作 false（只认 JSON true），属有意放宽的形状容错，对核心返回的标准布尔响应输出与旧页逐字一致（单测固定文案断言）。
- 旧页 invalid / violations 对非对象数组条目做字符串索引会抛异常（null 条目除外）；新 parser 对这类条目给空字段文本（不抛），正常对象条目输出与旧页一致。旧页 locks 的非对象条目本来就被跳过，保持不变。
- 旧页在 r.Ok 但 Result 非对象时会在索引处抛异常/null result 时显示空态；新 parser 对非对象 result 返回 null，页面走既有 ShowError(r) 分支（Err 给通用错误文案）。核心正常响应不经过此分支。
- BuildTarget 从页面私有方法迁到 Domain payload 工厂（ProtectionLockPayloads.Target），组值顺序/Trim/int.TryParse/selector 恒存在语义完全保留；页面不再声明目标对象类型。
