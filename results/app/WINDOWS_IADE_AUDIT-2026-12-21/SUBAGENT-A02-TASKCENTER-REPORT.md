# SUBAGENT-A02-TASKCENTER-REPORT — A-02「JsonObject 退场」：TaskCenterPage typed view / parser / VM

- Timeline：tree=tree-8e24d54d8f5d9ac3 · task=a-02
- 日期：2026-12-26
- 范围：修改 app/windows/src/NFStudio.App/Pages/TaskCenterPage.xaml.cs（360→336 行）；新增 app/windows/src/NFStudio.App.Core/Domain/TaskCenter/**（4 文件、502 行）；新增 app/windows/tests/NFStudio.App.Core.Tests/TaskCenterViewTests.cs（466 行）并在 Program.cs 追加 3 行 TaskCenter 接线；新增 app/tests/test_windows_taskcenter_typed_view.py（330 行、6 条静态门）；本报告。未改 XAML / TaskCenterService.cs / AppServices.cs / MainWindow；未改 baseline/threshold、GATES / SELF_AUDIT / conftest、.github 测试列表；未 git reset/stash/checkout；未 commit。Program.cs 同一文件里的 DeliveryForm / ProjectionSpec 接线属于并发 agent，未触碰。
- 结论：TaskCenterPage 的 submit / run / cancel / retry / show / list / logs / verify 全部改用 typed view + parser + TaskCenterPageViewModel；页面旧 JSON 节点 token 清零（JsonObject 12→0、JsonNode 1→0、JsonArray 8→0、JsonValue 0→0、GetValue< 0→0、System.Text.Json.Nodes 1→0，旧 S()/Truth() 边 0）。XAML 未改，8 个 TaskCenterService 调用与入参次序原样留在页面；旧页 160 条唯一字符串字面量在 page+Domain 中 160/160 可找到。**不含**页面可见文案外迁，旧文案全部仍在页面（沿用 ContextPage 的接受形态）。

## 做了什么

新增 app/windows/src/NFStudio.App.Core/Domain/TaskCenter/（4 文件、502 行）：

- TaskCenterViews.cs（173 行）：typed view — TaskCenterProgressView（current/total/percent/message）、TaskCenterStepView（index/name/status/message/started_at/finished_at）、TaskCenterErrorView（code/message/fix/step）、TaskCenterArtifactView（kind/path/digest/bytes/label/step）、TaskCenterLogView（seq/at/level/message/step；step 仅 logs 切片行显示）、TaskCenterTaskView（id/kind/submitted_via/status/title/attempt/retry_of + RetryOfIsNull/task_digest/created_at/updated_at/cancel_requested/progress/steps/error/artifacts/logs）、TaskCenterSummaryView（列表摘要同源字段）、TaskCenterIssueView（code/path/message/fix）、TaskCenterListView（total/count/invalid_count/list_digest/tasks/invalid）、TaskCenterOperationView（schema/action/ok + OkValue/changed/already/cancelled/refused/reason/receipt_digest/task）、TaskCenterLogsView（schema/task_id/status/level/total/count/truncated/task_digest/log_digest/logs）、TaskCenterVerifyArtifactView（path/digest/exists/actual_digest/ok）、TaskCenterVerifyView（schema/task_id/ok + OkValue/task_digest/recomputed_task_digest/events_checked/events_ok/verify_digest/artifacts/issues）。文本字段一次读定为 S 语义字符串（字符串原文；数字/布尔/对象/数组紧凑 JSON 文本；缺键/null 空串）。
- TaskCenterText.cs（88 行）：CoreResponse → JsonElement 的唯一读边界（JsonSerializer.SerializeToElement；只用 JsonElement / JsonValueKind，不使用旧节点类型）。Root 只接对象；Text 复刻旧 S；Truth 复刻旧 Truth（bool true 或字符串 "true" 大小写不敏感）；Object 复刻 as 对象；IsNull 区分缺键/JSON null 与空串（retry_of 的 "-" 分支）；ArrayItems 保留全部数组元素（非数组空）；ArrayCount 取原始数组长度（含非对象项）。
- TaskCenterViewParser.cs（187 行）：5 个入口 — Task(show) / Operation(submit·run·cancel·retry) / Listing(list) / Logs(logs) / Verify(verify)。Result 非对象/不可序列化/Error envelope/parse 异常 → null（页面沿用旧 Err/失败分支）；Task / Summary / Progress / Error / Artifact / Log / Issue / Operation / Logs / Verify 全部 typed；字段读取复刻旧页下标 + S/Truth/as 对象/数组遍历语义。不调用服务、不做文件 IO、不改写 digest。
- TaskCenterPageViewModel.cs（54 行）：替换旧页 _taskIds 字段：TaskIds / TaskIdAt（越界空串）/ CurrentTask / Listing / CurrentLogs / Verification；AcceptTask / AcceptList（清空并重建 id 列表）/ AcceptLogs / AcceptVerify / Clear；不接触 JSON/XAML、不发服务调用。Accept* 对 null 参数抛 ArgumentNullException（测试覆盖）。

修改 app/windows/src/NFStudio.App/Pages/TaskCenterPage.xaml.cs（360→336 行）：

- 删除 using System.Text.Json.Nodes 与全部 JSON 节点读取/助手调用；新增 using NFStudio.App.Core.Domain.TaskCenter; 与 private readonly TaskCenterPageViewModel _vm = new();
- RenderTask 改吃 TaskCenterTaskView?：若 null → 旧「prefix + ：结果为空」。status 行 / steps 行 / error 行 / artifact 行 / 内嵌 log 行 / StepsText 与 AutomationProperties 与旧页逐字同格式；Progress 逐字段空值回退（p?.X ?? ""）；RetryOfIsNull 决定 "-"；task.Artifacts 遍历（空列表即旧 artifacts null 行为）；task.Logs.Count>0 才刷新 LogsList / LogsSummaryText。
- OnSubmit / OnRun / OnCancel / OnRetry：成功经 TaskCenterViewParser.Operation(r)（失败路径经 Operation(r)?.Task）；旧 StatusText += " · receipt=..." 保留（res null 时空串）；提交/重试有 task 时回填 TaskIdBox；旧前缀文案与分支一字未改。
- OnList：Listing(r) ?? new TaskCenterListView()；TasksList 行格式与旧页一致；_vm.AcceptList(res) 替代旧 _taskIds.Clear + Add；invalid 用原始 InvalidCount（含非对象项）与旧「tamper fail-closed」后缀；TasksList.SelectionChanged 用 _vm.TaskIds / _vm.TaskIds[i]。
- OnLogs：Logs(r) ?? new TaskCenterLogsView()；清空 LogsList，遍历 res.Logs 的切片行（含 " · step="）；摘要行 level 空 → "(all)"；AutomationProperties 不变。
- OnVerify：Verify(r) ?? new TaskCenterVerifyView()；header + artifacts + issues 行序与旧页一致；Ok 文本用 res.Ok，分支用 res.OkValue（旧 Truth 兼容字符串 true）；复核结果状态/无障碍文案逐字保留。
- OnArtifactSelected / OnOpenArtifact / OnHelp / OnPageKeyDown / OnSubmit 前的输入助手等全部原样保留；仍保留旧「任务详情（已复核 task_digest）」「运行失败」「取消失败」「重试被拒绝」等分支文案；_svc.TaskCenter 未就绪 8 个分支不动；仅把 var svc = _svc.TaskCenter 的判空保留原样（原页同形态）。

### 关键语义保持

- 旧 PageUi.S：缺失/JSON null → ""，字符串原文，数字/布尔/对象/数组 → 紧凑 JSON 文本。TaskCenterText.Text 与 LegacyS 对 9 类 JSON 值逐一对照；嵌套对象/数组字段也覆盖。
- 旧 PageUi.Truth：JSON true 或字符串 "true"（OrdinalIgnoreCase）为真；false、数字 1、缺失/ null 为假。TaskCenterText.Truth 与 LegacyTruth 对 13 类 JSON 值逐一对照；verify.ok 与 operation.ok 同时保留展示文本（S）与 Truth 布尔两个字段，避免展示/分支偏移。
- retry_of：缺失/JSON null → IsNull=true（状态/列表行显示 "-"）；空串 → IsNull=false 且显示 ""；数字 7 → "7"。OnRetry 前缀仍用原始 RetryOf（null 为空串，不加 "-"），与旧页一致。
- progress/error：仅当字段是对象时才有 typed 对象，否则 null（旧 as 对象）。steps/artifacts/logs/tasks/invalid/issues 非数组为空；数组保留全部元素，对元素读取字段（非对象/null 元素读成空串视图；旧页对 JSON null 元素也得到空字段，对非对象标量旧页会抛异常，新实现容错为空字段——仅畸形响应的稳健性偏差，正常核心响应完全一致）。
- logs：内嵌日志只在 logs 是非空数组时清空并重写 LogsList/LogsSummaryText（旧 `is JsonArray && Count>0`）；task-center-logs 切片则总是清空 LogsList 并逐条重画。
- list.invalid：InvalidCount 取原始数组长度（含非对象项），旧 `(invalid as JsonArray)?.Count ?? 0`；后缀仅在 >0 时追加。
- verify：Ok 文本仍显示 "ok=true/false/…"（S 语义），分支用 Truth；artifacts 的 exists/ok 仍为 "true"/"false" 文本，actual_digest 为 null 时显示 ""；issues 行 "ISSUE code @ path：message · fix：fix" 与旧页逐字一致。
- 服务调用与校验参数保持不变（confirm = CheckBox.IsChecked == true、reason 原文不 Trim、Run 的 resume / Retry 的 retry_key 入参次序均同旧页）；未改 TaskCenterService.cs / XAML / 任何阈值。

## 验证证据（本机实跑，2026-12-26）

```
# Core 单测（含 TaskCenterViewTests.Run）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore
# exit 0：PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library

# 全量应用构建 Release x64
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary
# 已成功生成 NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App · 0 个警告 · 0 个错误（exit 0）

# 质量棘轮（未改 baseline/threshold）
python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
# 最终快照（含并发 DeliveryForm / ProjectionSpec 改动）：json_object 1080（baseline 1115）、json_node 142（<=143）、
# get_value_generic 99（<=105）、ensure_calls 102（=102）、async_void 0、null_forgiving 0、empty_catch 0、
# max_member_block_lines 123（=123）、member_blocks_ge_60 14（=14）、member_blocks_ge_100 1（=1）

# 新静态门 + 相关 v6 / Windows 静态门
python -X utf8 -m pytest app/tests/test_windows_taskcenter_typed_view.py app/tests/test_v6_58_e2e.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_states.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_i18n_lint.py -q --tb=short -p no:cacheprovider
# 70 passed in 22.29s（含新静态门 6 条；test_v6_58_e2e 12 条）

git diff --check -- app/windows/src/NFStudio.App/Pages/TaskCenterPage.xaml.cs app/windows/tests/NFStudio.App.Core.Tests/Program.cs app/windows/tests/NFStudio.App.Core.Tests/TaskCenterViewTests.cs app/windows/src/NFStudio.App.Core/Domain/TaskCenter app/tests/test_windows_taskcenter_typed_view.py
# exit 0

# 自检：旧 TaskCenterPage.xaml.cs（git show HEAD 版本）160 条唯一字符串字面量 → page+Domain 缺失 0
# 自检：page JsonObject 12→0、JsonNode 1→0、JsonArray 8→0、JsonValue 0→0、GetValue< 0→0、System.Text.Json.Nodes 1→0
```

新测试覆盖（TaskCenterViewTests，466 行）：Text/Truth 旧语义逐值对照；Object/IsNull/ArrayItems/ArrayCount/Root；task 全字段 + 空对象默认 + retry_of null/空串/数字分支 + 非对象 progress/error + 非数组步骤/产物/日志 + 混合数组空字段；operation 全字段 + task 非对象为 null + 默认空 + string TRUE/number 1 Truth 边界 + reason null；list total/count/invalidCount（含非对象项）/list_digest/tasks/invalid 字段 + 空默认 + 非数组 + 混合数组；logs 全字段 + 缺 step + 空默认 + level null；verify 全字段 + artifacts/issues + ok 文本/Truth 分离 + 字符串 TRUE/数字 1 + 非数组/混合数组；ViewModel 初始/接受/越界/清空/拒绝 null；5 个 parser 的 Error/null/非对象 Result 边界。

新静态门（app/tests/test_windows_taskcenter_typed_view.py，6 条）：页面 0 JSON 类型/旧 S·Truth/_taskIds/节点下标；8 个服务调用、4 个 operation 成功解析点、3 个失败路径、Task/Listing/Logs/Verify 各 1 点、ViewModel 4 个 Accept 点与 8 个未就绪分支；Domain 全文件 UI-free、0 旧节点类型、0 服务调用；Text/Views/Parser/VM 关键锚点；XAML 事件集合 / 35 个控件 / 旧文案 / a11y / 键盘锚点；Core 测试接线与 90+ 条测试标签覆盖锚点。

## 剩余 / 遗留

- 未做 WinUI 真机 UI smoke / 屏幕读屏器实测（本环境只做编译 + Core 单测 + 静态/e2e 门；XAML 未改，旧「未跑」注记仍在）。
- 未 commit；未改 baseline/threshold、GATES / SELF_AUDIT / conftest、.github 测试列表；未 git reset。新静态门未登记进 .github 显式 pytest 列表（按约束不动该列表，留给 lead 收口）。
- 工作区中的 DeliveryFormPage / ProjectionSpecPage 改动、Domain/DeliveryForm / Domain/ProjectionSpec、app/results/GATES.json / SELF_AUDIT.json 修改及根目录临时物/报告是并发会话或既有状态，不属于本任务改动；本报告数字为并发改动回稳后的最终复跑结果。
- TaskCenter 真机行为验证（点击提交/运行/取消/重试/打开产物）仍依赖 lead 的端到端/实机阶段；A-02 其他页面不在本任务范围。

## 设计偏差

- 与 ContextPage 同型：展示文案/行格式保留在页面（旧页 160 条字符串字面量全在 page+Domain 可查到），Domain 侧 TaskCenterText 是 JSON 读取语义助手（S/Truth/as 对象/is 数组/Count/IsNull），不是文案拼装器。这样最小化行为/文案漂移，且页面仍只读 typed 字段。
- 旧 _taskIds 是唯一跨回调状态，迁入 TaskCenterPageViewModel.TaskIds；VM 另保存最近 typed CurrentTask/Listing/CurrentLogs/Verification 供测试与后续扩展，页面不依赖这些状态做显示（显示仍按旧控制流逐行重画），不改变 UI 行为。
- ArrayItems 不跳过非对象/null 元素，而是让 parser 将其读成全空字段视图（保持旧页逐项遍历 + S(null) 空串的行为；旧页对非对象标量元素本会因下标抛异常，新实现只对畸形响应更宽容，正常核心响应不变）。
- 失败分支旧页用 r.Result?["task"] 原节点；新页用 TaskCenterViewParser.Operation(r)?.Task（仅当 task 是对象）。正常 operation 响应的 task 始终为对象，行为一致；仅 r.Result 非对象时新页返回 null → 旧「结果为空」分支而非潜在异常，属稳健性偏差。
- 保留 Err(r)（PageUi.Err）仅用于错误信封格式化（无 JSON 节点接触；页面其它 S/Truth 助手已清零）。
