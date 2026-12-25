# A-02 SlotTasksPage typed view model 报告

- Timeline: tree=tree-8e24d54d8f5d9ac3，task=a-02
- 范围：仅 SlotTasksPage.xaml.cs（原 41 个 JsonObject、页顶 top2 指标）+ 新 App.Core typed 领域 + 新测试/静态门/本报告；不 commit。
- 结论：SlotTasksPage 的读/展示/操作路径已全部切到 typed view model；页面 JsonObject 41 -> 0，页面 System.Text.Json / JsonObject / JsonNode / JsonArray / JsonValue / GetValue< 均为 0。

## 做了什么

新增 `app/windows/src/NFStudio.App.Core/Domain/SlotTasks/`：

- SlotTaskViews.cs：typed view（槽位解析、任务卡/refs/output_schema/constraints/acceptance、issue、slots/graphs、validate/show 报告、create 回执与拒绝报告、submission/checks、accept 回执、list 行与 invalid、verify、chain 提交/入稿行）。全部字段沿用旧 PageUi.S 文本语义。
- SlotTaskJson.cs：核心响应 -> JsonElement 的唯一边界；保留旧 PageUi.S 语义（null/缺失为空、字符串原文、其它值紧凑 JSON 文本）、RawOr 回退语义与旧 PageUi.Truth 语义（仅 JSON true 或字符串 "true" 大小写不敏感为真）。
- SlotTaskParser.cs：核心响应 -> typed view 的 parse（9 个操作：Slots / Validate / Create / Show / List / Submit / Accept / Verify / Chain）；结果不是对象或缺少必需对象时返回 null，由页面沿用旧 Err 文案；数组只取对象条目，同时保留 input_refs/context_refs 原始数组长度用于旧 Count 语义；ReadTask 拆分为 ReadTaskSlot/ReadOutputSchema/ReadConstraints/ReadAcceptances 以避免成员块超限。
- SlotTaskText.cs：旧页面展示文案逐字搬运（任务卡、issue 行、槽位清单、validate/stored/create/accept 摘要行、任务清单、verify 摘要/追溯链）。
- SlotTasksPageViewModel.cs：包装 SlotTasksService；`SlotTaskCall<T>`（typed Value + 原 CoreResponse）覆盖页面用到的全部 9 个操作。

修改：

- SlotTasksPage.xaml.cs：全部 JSON 节点读取/构造替换为 typed view model / SlotTaskText 调用；不再 using System.Text.Json.Nodes；保留全部 XAML 控件名/事件处理器/确认闸/状态提示/错误路径/旧文案锚点。OnNavigatedTo 构建 `_vm`；各处理器仍保留 `_svc.SlotTasks is null` 可用性判断（v6 page-behavior 门要求处理器内可进 `_svc.`）。
- 未改 SlotTasksPage.xaml、未改 SlotTasksPage.States.cs（StateView 第二批改动原样保留）；页面仍调用 ResetStateViews/ShowNoIssues/HideNoIssues/ShowSlotTasksFailure/ShowSlotTasksServiceUnavailable。
- app/windows/tests/NFStudio.App.Core.Tests/SlotTasksViewTests.cs（新增）；Program.cs 仅追加 `SlotTasksViewTests.Run(Check)` 接线（并发 agent 的 NumberViewTests 接线未触碰）。
- app/tests/test_windows_slottasks_typed_view.py（新增静态门）：页面无 JSON 类型/解析边；全部路径走 typed VM/文案；Domain 不依赖 UI/旧 JsonNode 节点类型；XAML 事件/控件/旧文案锚点仍在；StateView 第二批锚点在；core 测试已接线。

## 验证证据

- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore` -> exit 0，输出 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`；Program.cs 同时含 `SlotTasksViewTests.Run(Check)` 与并发 agent 的 `NumberViewTests.Run(Check)`。
- MSBuild Release x64（VS2022 Community MSBuild 17.14，app/windows/src/NFStudio.App/NFStudio.App.csproj /p:Configuration=Release /p:Platform=x64 /restore）-> exit 0，CoreClient/App.Core/App 全部构建成功，日志 0 warning / 0 error。
- `python scripts/windows_internal_quality_ratchet.py --check` -> `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`；baseline/threshold 未改。页面 JsonObject 41 -> 0、JsonNode 1 -> 0、JsonArray 11 -> 0、JsonValue 0、GetValue< 0、System.Text.Json 1 -> 0。
- `python -m pytest app/tests/test_windows_slottasks_typed_view.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_v6_pages.py app/tests/test_windows_ux_states.py app/tests/test_windows_ux_design_gates.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_xaml_wellformed.py -q` -> 47 passed。
- `python -m pytest app/tests/test_windows_slottasks_typed_view.py app/tests/test_windows_internal_quality_ratchet.py -q` -> 8 passed。
- `python -m pytest app/tests/test_v6_45_e2e.py -q` -> 14 passed（含 q13 studio 静态可访问性/接线门）。
- 页面 348 -> 276 行；新增 Domain 文件：SlotTaskViews.cs 252、SlotTaskText.cs 113、SlotTaskJson.cs 91、SlotTaskParser.cs 357、SlotTasksPageViewModel.cs 76 行。

## 剩余 / 遗留

- SlotTasksPage 范围内无剩余阻塞项。
- 未做 WinUI 真机 UI smoke（本环境仅做编译 + 静态/单测验证；XAML 未改）。
- A-02 其余页面不在本任务范围，由 lead 汇总。
- 未 commit；未改 baseline/threshold、GATES、SELF_AUDIT、conftest、tests list；未 git reset。

## 设计偏差

- 保留 CoreResponse 返回面：`SlotTaskCall<T>.Response` 仍是原核心信封，仅用于 `Err(...)` 文案与 Error 判空；typed Value 才是页面读面。
- 核心返回形状异常（非对象 Result / submit 缺 status 或 status 为 null）-> parser 返回 null，页面回退旧 `Err(response)` + 旧失败状态文案；数组非对象条目显示时跳过，但 input_refs/context_refs 仍用原始数组长度复现旧 `(ins?.Count ?? 0)` 语义。
- 旧 `S()` 文本语义与旧严格 bool 判定（已接受/ok 仅 JSON true 或字符串 true 为真）通过 SlotTaskJson 统一保留，新增单测锁定。
- 旧 `(r["model"]?.ToJsonString() ?? "null")` / `required ?? "[]"` 等原始 JSON 回退语义由 SlotTaskJson.Raw 保留，新增单测锁定。
- 页面保留 `ShowSubmission` 文案拼接（现有 v6_45 门直接查页面内 `[ACCEPTED 已接受]` / `[REJECTED 已拒绝]` 锚点）；其余渲染在 SlotTaskText。
- 并发期间的 `member_blocks_ge_60` 波动来自另一 agent 的 Domain/Number（已由其修正）；我方 Domain/SlotTasks 无 >=60 行成员块，最终 ratchet ok。
