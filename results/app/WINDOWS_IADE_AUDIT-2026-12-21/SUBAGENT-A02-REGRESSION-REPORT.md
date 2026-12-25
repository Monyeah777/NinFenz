# A-02 RegressionPage typed view 收尾验证报告

- Timeline: tree=tree-8e24d54d8f5d9ac3，task=a-02
- 范围：仅 RegressionPage.xaml.cs + Domain/Regression（新增 5 文件）+ RegressionViewTests.cs + Program.cs 接线 + 新静态门 test_windows_regression_typed_view.py + 本报告；不 commit/reset。
- 结论：RegressionPage typed 化完成并通过已跑验证。页面 JSON 类型全 0（旧页 JsonObject 32→0、JsonNode 1→0、JsonArray 14→0、System.Text.Json 1→0）；9 个 RegressionService 调用保留在页面，XAML 控件名/事件/旧文案/确认闸不变。按 lead 要求停止继续验证并收尾，未跑的全量门不在本报告伪报。

## 做了什么

新增/修改：

- app/windows/src/NFStudio.App.Core/Domain/Regression/RegressionViews.cs：typed 读面（Assertion/Diff/FirstDiff/Issue/Warning/Actual/Case/Summary/Selection/Report/ReportSnapshot/InvalidFile/SuiteItem/SuiteList/SuiteSnapshot/SuiteSave/ReportSave/ReportVerify/Deliverable/ReportItem/ReportList）。自由值（expected/actual/context/selection 数组/布尔兼容字段）用 JsonElement?，数值计数用 long?，文本用 string?。RegressionReportSnapshot 保留原始报告对象供保存；RegressionSuiteSnapshot 保留 suite 原始对象。
- .../RegressionText.cs：NodeText（字符串原文/其余紧凑 JSON/null→空）、Truth（bool 或大小写不敏感字符串 true）、Long（InvariantCulture）、Present（缺省与 JSON null 视为未提供）。
- .../RegressionViewParser.cs：唯一响应→typed 边界；Report/SuiteList/Deliverable/Suite/SuiteSave/ReportSave/ReportVerify/ReportList；Read 要求 Result 为 JsonObject，JsonSerializer.Deserialize + PropertyNameCaseInsensitive=false + AllowReadingFromString，JsonException/NotSupportedException→null；SuiteFile 还原旧 JsonNode.Parse(File.ReadAllText(path)) as JsonObject 及异常 Message 回传。
- .../RegressionJson.cs：SuiteObject/ReportObject 返回 snapshot.Document（写 op 原样回传，不重算 digest）。
- .../RegressionPageViewModel.cs：CurrentReport / ApplyReport / Reset（替代旧 _currentReport 字段）。
- app/windows/src/NFStudio.App/Pages/RegressionPage.xaml.cs：全部 JSON 节点读取替换为 RegressionViewParser/RegressionJson/RegressionText/RegressionPageViewModel；保留 _svc.Regression.Run/ListSuites/Deliverable/ShowSuite/SaveSuite/SaveReport/ShowReport/VerifyReport/ListReports 全部原调用与参数；保留旧文案、错误码、确认闸、空态/错误态调用。
- app/windows/tests/NFStudio.App.Core.Tests/RegressionViewTests.cs（新增）：文本语义、report/selection/cases/assertions/diff/first_diff/issues/warnings、report-list、suite-list、suite-show 快照与 suite.json 文件（正常/非对象/坏 JSON/缺失）、deliverable、verify、save 回执、失败信封/非对象回退、VM 状态；含 ReportObject/SuiteObject 原样保留断言。
- app/windows/tests/NFStudio.App.Core.Tests/Program.cs：仅在 ProviderViewTests 后追加 3 行接线 RegressionViewTests.Run(Check)（保留并发 agent 的 Provider 接线）。
- app/tests/test_windows_regression_typed_view.py（新增静态门 6 条）：Domain 文件/UI-free；页面 JSON 类型与旧解析边 0（含 \bJson[A-Z]）；所有路径经 typed parser 且 9 个服务调用与确认闸保留；parser/边界与 SuiteFile 回退；XAML 控件/事件/旧文案/读屏锚点；Core 测试接线与覆盖标签。
- 未改：RegressionService.cs、RegressionPage.xaml、RegressionPage.States.cs、baseline/threshold、GATES/SELF_AUDIT、conftest、tests list；未 commit/reset。

## 验证证据（实际已跑）

- dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore → exit 0，输出 PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library（RegressionViewTests 已接线执行，无 FAIL）。
- MSBuild Release x64（VS2022 Community MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -clp:Summary）→ exit 0，0 个警告 / 0 个错误（46.97s）。
- python -X utf8 scripts/windows_internal_quality_ratchet.py --check → WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)，exit 0；baseline/threshold 未改。
- python -X utf8 -m pytest app/tests/test_windows_regression_typed_view.py -q → 6 passed。
- 相关 v6/Windows 门批量（test_windows_regression_typed_view + test_v6_42_e2e + test_windows_ux_states + test_windows_internal_quality_ratchet + test_windows_v6_pages + test_windows_v6_page_behaviors + test_windows_xaml_wellformed + test_windows_ux_terms + test_windows_ux_design_gates + test_windows_csharp_coverage + test_windows_i18n_lint + test_windows_i18n_resources + test_windows_q0_encoding + test_windows_a05_cancellation + test_windows_quality_ratchet）→ 100 passed in 368.93s，exit 0。
- 页面 token 实测（git HEAD → 工作区逐字计数）：JsonObject 32→0、JsonNode 1→0、JsonArray 14→0、JsonValue 0→0、GetValue< 0→0、System.Text.Json 1→0；页面行数 349→354。

## 剩余 / 遗留

- 按 lead 指示已停止继续验证；未另跑全仓 pytest / 全量 check12，未做 WinUI 真机 UI smoke 与屏幕阅读器实跑（本环境仅编译 + Core 单测 + 静态门）。
- 工作区其它并发会话改动（GATES.json、SELF_AUDIT.json、ProviderPage/ProviderViewTests/Provider Domain、SUBAGENT-A05 报告等）未触碰。
- 本任务范围内无阻塞项。

## 设计偏差 / 已知差异

- 与 A-02 前序 Consistency/Diff 同一边界方案：使用 JsonSerializer.Deserialize<T>，对 schema 合规的 core 输出与旧页一致；若响应内层字段类型损坏（例如 cases 数组混入非 object、summary 计数为不可解析值），反序列化抛 JsonException → 整个 typed view 为 null → 页面走通用 Err；旧页对数组内非 object 元素会跳过。仅影响畸形响应，不影响 core 实际输出。
- 页面保留 RegressionService 直接调用（与 DiffPage 同型：页面调 _svc、parser 在边界转 typed）以满足既有 v6_42 的 AppServices/_svc 静态契约；写 op 通过 RegressionJson.SuiteObject/ReportObject 回传原始对象，页面源码不出现 JsonObject 类型名。
- 布尔/Truth 字段沿用 JsonElement? + RegressionText.NodeText/Truth，保持旧页 true 小写文本与字符串 true 兼容语义；数值计数改为 long? + InvariantCulture，缺失仍为空串，与旧 S() 输出一致。
- 在排查 v6_42 q11 时发现 conftest 的 Windows 源码兼容读视图（test_ 前缀模块把 _svc. 显示为 AppServices. 等）；本任务未改 conftest，仅据此确认页面需保留 _svc.Regression.* 调用。
