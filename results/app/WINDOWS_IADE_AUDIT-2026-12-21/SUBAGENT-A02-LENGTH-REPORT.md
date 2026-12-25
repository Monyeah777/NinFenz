# A-02 LengthPage typed view model 报告

- Timeline: tree=tree-8e24d54d8f5d9ac3，task=a-02
- 范围：仅 LengthPage.xaml.cs（原 28 个 JsonObject、top2 指标）+ 新 App.Core/Domain/Length + 新测试/静态门/本报告；不 commit。
- 结论：LengthPage 的读取/展示/预算编辑/检查/预检路径已全部切到 typed view model；页面 JsonObject 28→0、JsonNode 2→0、JsonArray 12→0、JsonValue 1→0、GetValue< 1→0、System.Text.Json 1→0。

## 做了什么

新增 `app/windows/src/NFStudio.App.Core/Domain/Length/`（5 个文件）：

- LengthViews.cs：typed view（LengthBudgetView/Slot/Section/Total、LengthSummaryView、LengthItemView（HasUsed/HasMin/HasMax/HasRemaining/HasSlotId 保留旧 null 判空）、LengthIssueView、LengthCheckReportView、LengthOperationView）。
- LengthJson.cs：核心响应 -> JsonElement 的唯一读边界；保留旧 PageUi.S 语义（null/缺失为空、字符串原文、其它值紧凑 JSON 文本）、旧严格 Truth（仅 JSON true 或字符串 "true" 大小写不敏感为真）、Raw 回退与数组对象过滤。仅用 JsonElement/JsonValueKind，不用旧 JsonNode 节点类型。
- LengthParser.cs：Budget / Report / Operation 三个边界解析；schema 不符或结果非对象返回 null，由页面沿用旧 Err；只取对象数组条目；summary 缺失按旧 new() 语义给空字段；HasNoBudget 精确复刻旧「slots/sections/totals 都是存在的空数组」判据。
- LengthText.cs：旧页面展示文案逐字搬运（Icon/Label、预算摘要、Summary、ItemLine、Usage、IssueLine、Over、Detail、StatusAfterCheck、Preflight/PreflightStatus、SavedTemplateBudget、SavedPreset）。
- LengthPageViewModel.cs：包装同一 LengthService；LengthCall<T>（typed Value + 原 CoreResponse + 旧文件/校验 Error 文案）；LoadSpec 接管数据根内 spec 读取/越界检查/JSON 解析/schema 检查并调用 BuildBudget；Check 构造 contents 并调用 Check；SetSpecBudget 构造 patch 并做旧 min/max 校验后调用 SetSpecBudget(..., true)；SavePreset 调用 SaveBudget(spec, confirm)。JsonObject/JsonNode 只在 VM 中作为既有 LengthService JSON 契约的薄边界出现。

修改：

- LengthPage.xaml.cs（447 -> 251 行）：移除 using System.Text.Json.Nodes、_spec/_items 及全部节点读取/构造；_report 改为 LengthCheckReportView?；CollectContents 改为 Dictionary<string,string>；SetSpecBudget 的 clear/min/max 校验移入 VM；所有显示走 LengthText。保留全部 XAML 控件名/事件处理器/旧文案/同一 LengthService 操作/确认闸/Focus/AutomationProperties。FillBudget、FillReport、RunCheck、RebuildSlotBoxes、JumpToSelected、OnSlotTextChanged 等旧方法名保留。
- app/windows/tests/NFStudio.App.Core.Tests/LengthViewTests.cs（新增 227 行）：typed view/parser/文案/边界校验单测（预算字段与 S 语义、报告 summary/items/issues、operation/changed_slots、所有旧文案、ViewModel 读文件错误、ApplyBounds 校验）。
- app/windows/tests/NFStudio.App.Core.Tests/Program.cs：仅追加 `LengthViewTests.Run(Check);` 接线（FormPreview 等并发 agent 的接线未触碰）。
- app/tests/test_windows_length_typed_view.py（新增 238 行静态门）：页面无 JSON 类型/解析边；全部路径走 typed VM/文案；Domain 无 UI 依赖、除 VM 薄边界外无旧 JsonNode 节点类型；XAML 事件/控件/旧文案/v6_25 静态锚点在；core 测试已接线。

### 编译冲突处理

首次 MSBuild 报 `PageInjection.g.cs(135,29): CS0111 LengthPage 已定义 OnNavigatedTo`：该生成文件已为未 override 的页面注入 `OnNavigatedTo`。按约束不改生成文件，改为删除我方新增的 `OnNavigatedTo` override；生成部分仍负责 `_svc = e.Parameter as ServiceGraph ?? _svc`，`_vm` 在 OnLoadSpec 里以 `_svc.Length` 懒创建（OnCheck 等其他路径在未加载 spec 时仍回旧「先点加载…」错误）。随后 MSBuild Release x64 成功。

## 验证证据

- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore` → exit 0，输出 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`（含 LengthViewTests）。
- MSBuild Release x64（VS2022 Community MSBuild 17.14，`app/windows/src/NFStudio.App/NFStudio.App.csproj /p:Configuration=Release /p:Platform=x64 /restore`）→ exit 0，NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App 全部生成成功，0 error，输出无 warning。
- `python scripts/windows_internal_quality_ratchet.py --check` → `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`；baseline/threshold 未改。页面 JsonObject 28→0、JsonNode 2→0、JsonArray 12→0、JsonValue 1→0、GetValue< 1→0、System.Text.Json 1→0。
- `python -m pytest app/tests/test_windows_length_typed_view.py -q` → 6 passed。
- 相关门集合（新静态门 + test_windows_v6_page_behaviors / v6_pages / ux_states / ux_design_gates / csharp_coverage / xaml_wellformed / internal_quality_ratchet / test_v6_25_contract / test_v6_25_e2e / a05_cancellation）：71 passed, 1 failed —— 仅 test_v6_25_e2e.py::test_s5_performance_1000_and_10000_slots（Rust core CLI 墙钟 p95 门，非本次 C# 改动；组合跑时 p95=69.0ms > 50ms）。此前同一测试单独跑曾 4.33s PASS，之后再单独重跑又因负载 p95=73.5ms FAIL；test_v6_25_e2e 其余 8 项功能用例通过（此前整套单独跑 9 passed）。
- `test_v6_25_contract.py` 的 Studio 静态可访问性/接线断言通过（组合跑中该文件全绿）。

## 剩余 / 遗留

- v6_25 performance 门（S5 1000 槽位 p95<=50ms）在本机并发负载下不稳定，组合跑与后续单独重跑均失败（53~74ms），仅一次单独重跑通过；如实登记为未稳定通过，需在安静环境重跑/由 lead 判断。这是 Rust core CLI 墙钟性能项，不依赖本次页面 typed 改造。
- 未做 WinUI 真机 UI smoke（本环境只做编译 + 静态/单测验证；XAML 未改）。
- A-02 其余页面不在本任务范围。
- 未 commit；未改 baseline/threshold、GATES、SELF_AUDIT、conftest、tests list；未 git reset。工作区中 GATES/SELF_AUDIT、FormPreview 及相关并发 agent 文件改动不是本任务所做。

## 设计偏差

- 既有 LengthService 的公开签名接收 JsonObject，故 VM 边界保留 JsonObject/JsonNode 以调用同一 BuildBudget/Check/SaveBudget/SetSpecBudget；parser/views/text/LengthJson 全部 JsonElement，页面为 0。新静态门仅豁免 LengthPageViewModel.cs 使用旧节点类型。
- `LengthCall<T>` 额外带 Error（旧页面读 spec/输入校验文案），Response 始终非空（无核心调用时用占位 CoreResponse，页面只在核心失败分支使用）；核心错误文案仍由页面现有 `Err(CoreResponse)` 生成。
- 无 spec 时 VM.Check 返回失败调用（页面旧逻辑在调用前已拦截）；`_vm` 在未加载/服务不存在时为 null，页面以 `_vm?.HasSpec != true` 走旧错误文案。新增仅一条服务不可用兜底文案「长度服务未就绪。」（旧代码此处 Require 会抛异常）。
- SelectedItem 的索引改为 typed Items 列表下标（旧代码对原始 JsonArray 下标）；合法 core 响应只含对象条目时等价，畸形数组时可能跳过非对象条目后展示序号更稳（旧行为依赖非法响应形状）。
- OnPreflight 的「首项」取 typed Issues[0]（旧代码要求原始 issues[0] 是对象）；合法 core 响应等价。
