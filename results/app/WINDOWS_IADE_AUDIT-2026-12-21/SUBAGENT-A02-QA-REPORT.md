# A-02 QaPage typed view 收尾验证报告

- Timeline: tree=tree-8e24d54d8f5d9ac3，task=a-02
- 范围：仅 QaPage.xaml.cs + Domain/Qa（新增 4 文件）+ QaViewTests.cs + Program.cs 接线 + 新静态门 test_windows_qa_typed_view.py + 本报告；未改 XAML / QaService.cs / baseline / threshold / GATES / SELF_AUDIT / conftest / tests list；未 commit、未 reset。
- 结论：QaPage typed 化完成并通过已跑验证。页面 JSON 类型全 0（旧页 JsonObject 21→0、JsonNode 0→0、JsonArray 19→0、JsonValue 0→0、GetValue< 2→0、System.Text.Json 1→0、JsonElement 0→0，Json[A-Z] 40→0）；QaService 全部调用保留在页面，XAML 控件名/事件/旧文案/确认闸不变。

## 做了什么

新增：

- app/windows/src/NFStudio.App.Core/Domain/Qa/QaViews.cs：typed 读面（QaStatusCounts / QaPending / QaSetSummary / QaSetListView / QaRuleBody / QaRuleView / QaSourceRef / QaItemView / QaIssue / QaSetView / QaMapItem / QaSourceEntry / QaMissingSource / QaSourceMapView / QaWriteView）。文本字段按旧 PageUi.S 语义存为 string；Historical/Already 为严格 bool；数组计数（MissingCount、ChangedCount/AddedCount/RemovedCount）保留旧强制数组 Count。
- .../Domain/Qa/QaText.cs：QaText.NodeText / Str / StrictTrue（JSON bool true 才真）/ Short（>16 字符截断加 …）；内部 QaRead.Object / Array / ArrayCount 只接受对象/数组，其它形状按旧 as 对象 / is 数组语义视为缺失。
- .../Domain/Qa/QaViewParser.cs：唯一响应→typed 边界（List / Rule / Show / SourceMap / Write）。顶层 Result 不是对象或解析失败返回 null；字段级以 JsonElement 只读，数组只保留对象项，字段名大小写敏感。
- .../Domain/Qa/QaPageViewModel.cs：SetId / CurrentDigest / PreviousDigest / SelectedItem / Items；ApplySet（当前 id 取请求值，摘要取 set_digest）、SelectItem、ApplyWrite（previous_set_digest 非空才更新，旧字段语义）。
- app/windows/tests/NFStudio.App.Core.Tests/QaViewTests.cs（新增）：文本语义（含字符串 "true" 对 StrictTrue 为 false、Short 16 字符边界）、List/Rule/Show/SourceMap/Write 解析（字段、对象数组过滤、嵌套 set.source_graph、historical/already 严格布尔、legacy 数组 Count）、ViewModel（Set/Select/Write 与旧选择保留语义）、顶层非对象/error envelope 回退。
- app/windows/tests/NFStudio.App.Core.Tests/Program.cs：在 failures 汇总前追加 3 行 QaViewTests.Run(Check)（保留并发 agent 的 AiLedger/其它接线）。
- app/tests/test_windows_qa_typed_view.py（新增静态门 7 条）：Domain 文件/测试存在；页面 JSON 类型与旧解析边 0；typed parser/VM 接线与全部服务调用/确认闸顺序保留；文本助手/parser/VM 语义锚点；XAML 控件/事件/旧文案/读屏锚点；Core 测试接线与覆盖标签。
- 未改：QaPage.xaml、QaService.cs、baseline/threshold、GATES/SELF_AUDIT、conftest、tests list；未 commit/reset。

页面改动：

- app/windows/src/NFStudio.App/Pages/QaPage.xaml.cs：删除 System.Text.Json.Nodes using、_items/_itemIds/_selectedItem/_setId/_currentDigest/_previousDigest/_lastDiff 与本地 Short/S 读取；改为 QaPageViewModel + QaViewParser.List/Rule/Show/SourceMap/Write + QaText.Short。List/RuleShow/Show/Require().Confirm/Edit/Delete/Reproject/SourceMap 调用与参数原样保留；全部旧提示/文案、[OUTDATED]/[INVALID]/[REMOVED]/[DELETED]/[fresh]、[CONFIRMED→降级 …]、[MISSING SOURCE]、状态地图标签、回车处理、确认闸与错误分支保留。
- 页面行数 310→284（按换行计）；XAML 未动。

## 验证证据（实际已跑）

- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore` → exit 0，输出 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`（QaViewTests 已接线执行，无 FAIL）。
- MSBuild Release x64（VS2022 Community `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -clp:Summary`）→ exit 0，`已成功生成。 0 个警告 0 个错误`（00:00:04.37）；构建后 NFStudio.App.dll（22:32:56）与 x64 NFStudio.App.Core.dll（22:32:32）晚于 QaPage 改动（22:31:23）。
- `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` → `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`，exit 0；baseline/threshold 未改。当前全局 json_object=1238 <= 1279、json_node=156 <= 156、get_value_generic=234 <= 236，members max=123/ge60=15（并发 agent 的 AiLedger 降量也计入，本任务只降不升）。
- `python -X utf8 -m pytest app/tests/test_windows_qa_typed_view.py app/tests/test_v6_32_e2e.py::test_s4_registry_consent_and_studio_static -q` → 8 passed in 1.30s，exit 0。
- 相关 Windows 静态门批量（test_windows_qa_typed_view + test_windows_ux_states + test_windows_internal_quality_ratchet + test_windows_v6_pages + test_windows_v6_page_behaviors + test_windows_xaml_wellformed + test_windows_ux_terms + test_windows_ux_design_gates + test_windows_csharp_coverage + test_windows_i18n_lint + test_windows_i18n_resources + test_windows_q0_encoding + test_windows_a05_cancellation + test_windows_quality_ratchet）→ 87 passed in 76.71s，exit 0。
- `python -X utf8 -m pytest app/tests/test_v6_32_e2e.py -q` → 11 passed in 19.40s，exit 0（Qa CLI/registry/consent 与 Studio 静态契约）。
- 页面 token 实测（git HEAD → 工作区逐字计数）：JsonObject 21→0、JsonNode 0→0、JsonArray 19→0、JsonValue 0→0、JsonElement 0→0、GetValue< 2→0、System.Text.Json 1→0、Json[A-Z] 40→0；页面行数 310→284。

## 剩余 / 遗留

- 未另跑全仓 pytest / 全量 check12；未做 WinUI 真机 UI smoke 与屏幕阅读器实跑（本环境仅编译 + Core 单测 + 静态门）。
- 工作区其它并发 agent 的改动（GATES.json、SELF_AUDIT.json、AiLedgerPage/Domain/AiLedger/AiLedger 测试与报告、A05 报告等）未触碰；Program.cs 中 AiLedger 的接线为并发 agent 追加，本任务只加 Qa 的 3 行。
- 本任务范围内无阻塞项。

## 设计偏差 / 已知差异

- 采用与 A-02 前序 AiActions typed 化同边界的手写 JsonElement 读面（不复制 core schema/digest/候选门槛逻辑），以满足 v6_32 的 Studio 静态契约；页面源码不出现任何 JSON 类型名或 System.Text.Json。
- 旧页 `sh["historical"]?.GetValue<bool>() == true` / `op["already"]?.GetValue<bool>() == true` 在字段为非 bool 非 null（如字符串 "true"）时会抛 InvalidOperationException；新 QaText.StrictTrue 只认 JSON bool true，其它值按 false 显示，不再抛。合法 core 输出（均为 JSON bool）语义一致。
- 旧页对 `issues`、`items`、`sets`、`by_source`、`missing`、`source_refs`、嵌套 items 的数组内非对象项：循环项跳过；`missing` 总计数及写回执 changed/added/removed 的 Count 在旧页按原数组长度（含非对象项），新 view 以 MissingCount/ChangedCount/AddedCount/RemovedCount 保留该语义；`issues` 内非对象项旧页取字段会抛，新 parser 直接跳过（畸形输入更稳，合法 core 输出无差异）。
- 旧页 `_lastDiff` 只赋值从未读取，已不保留；`_previousDigest` 也只在旧页赋值，现由 VM.PreviousDigest 保留并单测覆盖（页面不再直接读写）。
- 文本字段按旧 `PageUi.S` 语义在 parser 中落为 string（字符串原文；数字/布尔/对象/数组为紧凑 JSON 文本；缺键/null 为空），未改用 `[JsonPropertyName]` 强类型反序列化，以保留旧页对混合 JSON 标量的显示语义；属性名大小写敏感（JsonElement.TryGetProperty），与旧 JsonNode 索引一致。
