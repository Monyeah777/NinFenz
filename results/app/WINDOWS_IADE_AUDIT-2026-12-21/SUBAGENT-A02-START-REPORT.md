# A-02 StartPage typed view 收尾验证报告

- Timeline: tree=tree-8e24d54d8f5d9ac3，task=a-02
- 范围：仅 StartPage.xaml.cs + Domain/Start（新增 4 文件）+ StartViewTests.cs + Program.cs 接线 + 新静态门 test_windows_start_typed_view.py + 本报告；未改 XAML / StartPage.States.cs / StartService.cs / baseline / threshold / GATES / SELF_AUDIT / conftest / tests list；未 commit、未 reset。
- 结论：StartPage typed 化完成并通过已跑验证。页面 JSON 类型全 0（旧页 JsonObject 29→0、JsonNode 1→0、JsonArray 12→0、JsonValue 1→0、GetValue< 1→0、System.Text.Json 1→0、JsonElement 0→0）；StartService 全部调用保留在页面，XAML 控件名/事件/旧文案/确认闸不变。

## 做了什么

新增/修改：

- app/windows/src/NFStudio.App.Core/Domain/Start/StartViews.cs：typed 读面（StartFormSourceView / StartFormOptionView / StartCountsView / StartOptionsView / StartTemplateView / StartSampleView / StartMissingView / StartChoicesView / StartChosenFormView / StartBlockerView / StartCanBuildView / StartStateView / StartTransitionView）。counts 用 long?，布尔兼容字段（already / evaluated / passed / witness_present）与 formats 元素用 JsonElement?，其余文本用 string?。
- .../StartText.cs：Text（旧 S() 字符串语义）、Long（InvariantCulture）、NodeText（旧 PageUi.S()：字符串原文，其他标量/对象/数组紧凑 JSON，null 空）、StrictTrue（旧 StartPage.B()：只认 JSON bool true，字符串 \"true\" 为 false）、Short（>16 字符截断加 …）。
- .../StartViewParser.cs：唯一响应→typed 边界。Options 要求 Result 是 JsonObject 且 options 为数组；New 要求 Result 是 JsonObject 且 state 是对象；Transition 只要求 Result 是 JsonObject（state 缺失保留给页面 ApplyState 旧提示）。JsonSerializer.Deserialize + PropertyNameCaseInsensitive=false + AllowReadingFromString；JsonException/NotSupportedException → null。
- .../StartPageViewModel.cs：持有 Options / Templates / Samples / StateId / FormId / Digest；ApplyOptions / ApplyChoices / ApplyState / SetStateId；ApplyState 仅在 state 对象存在时改 StateId/Digest，仅在 chosen_form 存在时改 FormId（保住旧字段切换语义）；过滤 JSON null 数组槽位。
- app/windows/src/NFStudio.App/Pages/StartPage.xaml.cs：全部 JSON 节点读取与 B/Short 助手替换为 StartViewParser / StartPageViewModel / StartText；8 个 StartService 调用与全部参数原样保留（Options / StartNew / StartChoose / StartStart×3 / StartBack / StartShow），保留确认闸、空态/错误态、旧文案与三步流程。
- app/windows/tests/NFStudio.App.Core.Tests/StartViewTests.cs（新增）：文本语义（含 StrictTrue 对字符串 true 为 false、Short 截断）、options 解析（digest/counts/source builtin 与 pack/字符串数字/JSON null 槽位）、choose 解析（chosen_form/choices/templates/samples/missing/格式数组元素文本）、created 与 draft 的 can_build/blockers/order 字段、失败信封/非对象/缺 options/非数组/嵌套畸形/缺 state 回退、ViewModel 字段切换与列表过滤。
- app/windows/tests/NFStudio.App.Core.Tests/Program.cs：在 RegressionViewTests 后追加 3 行接线 StartViewTests.Run(Check)（保留并发 agent 的 Card/其它接线）。
- app/tests/test_windows_start_typed_view.py（新增静态门 7 条）：Domain 文件/UI-free；页面 JSON 类型与旧解析边 0；typed parser/VM 接线与全部服务调用/确认闸顺序保留；parser 边界与 StrictTrue 语义；XAML 控件/事件/旧文案/读屏锚点；Core 测试接线与覆盖标签。
- 未改：StartService.cs、StartPage.xaml、StartPage.States.cs、baseline/threshold、GATES/SELF_AUDIT、conftest、tests list；未 commit/reset。

## 验证证据（实际已跑）

- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore` → exit 0，输出 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`（StartViewTests 已接线执行，无 FAIL）。
- MSBuild Release x64（VS2022 Community `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -clp:Summary`）→ exit 0，`已成功生成。 0 个警告 0 个错误`（00:00:28.57）。
- `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` → `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`，exit 0；baseline/threshold 未改。
- `python -X utf8 -m pytest app/tests/test_windows_start_typed_view.py -q` → 7 passed。
- 相关 Windows 静态门批量（test_windows_start_typed_view + test_windows_ux_states + test_windows_internal_quality_ratchet + test_windows_v6_pages + test_windows_v6_page_behaviors + test_windows_xaml_wellformed + test_windows_ux_terms + test_windows_ux_design_gates + test_windows_csharp_coverage + test_windows_i18n_lint + test_windows_i18n_resources + test_windows_q0_encoding + test_windows_a05_cancellation + test_windows_quality_ratchet）→ 87 passed in 97.99s，exit 0。
- `python -X utf8 -m pytest app/tests/test_v6_36_e2e.py -q` → 15 passed in 6.44s，exit 0（StartPage 静态可访问性/三步/禁用词等契约）。
- `python -X utf8 -m pytest app/tests/test_v6_42_e2e.py -q` → 14 passed in 8.52s，exit 0。
- 页面 token 实测（git HEAD → 工作区逐字计数）：JsonObject 29→0、JsonNode 1→0、JsonArray 12→0、JsonValue 1→0、GetValue< 1→0、System.Text.Json 1→0、JsonElement 0→0；页面行数 396→387。

## 剩余 / 遗留

- 未另跑全仓 pytest / 全量 check12；未做 WinUI 真机 UI smoke 与屏幕阅读器实跑（本环境仅编译 + Core 单测 + 静态门）。
- 工作区其它并发 agent 的改动（CardPage/Domain/Card/CardViewTests、GATES.json、SELF_AUDIT.json、SUBAGENT-A05 报告等）未触碰；Program.cs 中 Card 的接线为并发 agent 追加，本任务只追加 Start 的 3 行。
- 本任务范围内无阻塞项。

## 设计偏差 / 已知差异

- 与 A-02 前序 typed 化同边界：页面经 StartService 直接发起核心调用、parser 在边界转 typed，以满足 v6_36 的 Studio 静态契约；页面源码不出现 JSON 类型名。
- 严格布尔差异已对齐旧页 B()：只有 JSON bool true 为真；未采用 PageUi.Truth 的字符串 true 兼容。
- 畸形响应：旧页用 `is JsonObject` 跳过数组内非对象元素，新 parser 对 List<T?> 中 JSON null 保留为 null、由 VM 过滤，但数组混入非 null 非对象/嵌套字段类型错误会抛 JsonException → 整个 typed view 为 null → 页面走既有 Err/加载失败分支；合法 core 输出不受影响。另外 VM 过滤 null 槽位后列表计数不包含 null 槽位（旧页原始数组计数会包含）；有效 core 输出无 null 槽位。
- 对 StartChoose/StartStart/Back/Show，旧页只判 Result 是 JsonObject 再在 ApplyState 判 state；新 Transition 对 state 为 JSON 字符串等畸形值反序列化失败会返回 null，页面走对应 Err 分支，而不是旧页「核心返回缺 state」提示；state 字段缺失（null/缺省）仍保留旧提示。
- counts/unit_count 使用 long? + AllowReadingFromString（数字字符串同旧 S() 显示）；若 core 输出非整数/非数字形态会反序列化失败（有效 core schema 为整数）。文本字段使用 string?；若字段是数字/对象，旧 S() 会输出 JSON 文本，新模型反序列化失败；有效 core 输出为字符串。
