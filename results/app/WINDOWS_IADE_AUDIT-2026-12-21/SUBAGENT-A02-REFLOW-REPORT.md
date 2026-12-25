# A-02 ReflowPage typed view model 报告

- Timeline: tree=tree-8e24d54d8f5d9ac3，task=a-02
- 范围：仅 ReflowPage.xaml.cs（原 34 个 JsonObject，top2）+ 新 App.Core typed 领域 Domain/Reflow + 新测试/静态门/本报告；不 commit。
- 结论：ReflowPage 的起步/决定/清除/校验/回放/入库全部切到 typed view model；页面 JsonObject 计数 34 → 0，JsonNode / JsonArray / JsonValue / JsonElement / GetValue< / System.Text.Json 也全部为 0；XAML 控件名/事件/旧文案/服务操作不变。

## 做了什么

新增 `app/windows/src/NFStudio.App.Core/Domain/Reflow/`（5 个文件）：

- ReflowViews.cs：typed 读面（草案 source/order_ref/run_ref/anchor/block、decisions 的 slot/asset/rule/omit 展示、replay、check report/coverage/issues、apply 的 recipe/spec/template/assets/rules/reflow）。
- ReflowText.cs：旧页面逐字文案（区块行/决定行/digest/块详情/来源地址/起步状态/check 状态/replay/coverage/issue/apply 状态/入库行/下一单命令）；`S()` 的 bool 小写与数组 ToJsonString 语义在 typed 侧保持。
- ReflowDecision.cs：`ReflowDecisionForm`（控件原始值）+ `ReflowDecisionBuilder` + `ReflowDecisionDraft`；负责 block/range selector、slot/asset/rule/omit 子对象、constraints JSON 与范围整数校验，旧报错文案逐字保留（“范围选区需要同时给整数 start/end（UTF-16）”、“constraints 不是合法 JSON：…”）。JsonObject 只在 App.Core 内构造。
- ReflowViewParser.cs：CoreResponse → typed view 的唯一边界（Draft/Check/Apply）；形状不符返回 null，页面沿用旧通用 Err 文案。
- ReflowPageViewModel.cs：包装既有 ReflowService；`ReflowCall<T>`（Value + 原 CoreResponse）；Start / Decide / DecideRemoveBlock / Check / Apply。

修改：

- ReflowPage.xaml.cs：`_draft`、`_blocks` 改 typed；SetDraft/SelectedBlock/BuildDecision/全部 handler 改走 ReflowPageViewModel、ReflowDecisionBuilder、ReflowText；保留全部 XAML 控件名/事件、确认闸、旧状态与错误文案、共享 StateView 接线、ServiceGraph 服务取用。
- app/windows/tests/NFStudio.App.Core.Tests/ReflowViewTests.cs（新增）+ Program.cs 仅追加 `ReflowViewTests.Run(Check)` 接线（Program.cs 另有其他并发 A-02 agent 的追加，未触碰）。
- app/tests/test_windows_reflow_typed_view.py（新增静态门）：页面 JSON 边 0、全部读写路径经 typed VM/Domain、Domain 无 UI 依赖、XAML 事件/控件/旧文案锚点、core 测试接线。
- XAML 未改；ReflowService.cs 未改（继续收 typed decision 在 Domain 转回的请求对象）。

## 验证证据

- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore` → exit 0，输出 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`（含 ReflowViewTests）。
- MSBuild Release x64（VS2022 MSBuild.exe，NFStudio.App.csproj，`/p:Configuration=Release /p:Platform=x64 /restore /v:m`）→ exit 0；输出无 warning/error 行（WARN_OR_ERROR_LINES=0）。
- `python scripts/windows_internal_quality_ratchet.py --check` → `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`；当前 json_object=1589（baseline 1634）、json_node=165（baseline 165）、get_value_generic=245（baseline 246）、member_blocks_ge_60=19（baseline 20）、max_lines=123；baseline/threshold 未改。
- `python -m pytest app/tests/test_windows_reflow_typed_view.py app/tests/test_v6_reflow_contract.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_ux_states.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_internal_quality_ratchet.py -q` → 50 passed（含新静态门 6 项、test_v6_reflow_contract 等）。
- 页面 token 计数：JsonObject 34 → 0；JsonNode 1 → 0；JsonArray 7 → 0；JsonValue / JsonElement / GetValue< / System.Text.Json 均 0；.DeepClone( / .ToJsonString( 均 0。

## 剩余 / 遗留

- ReflowPage 范围内无剩余阻塞项。
- 未做 WinUI 真机 UI smoke（本环境仅做编译 + 单测 + 静态门验证；XAML 与交互行为未改）。
- 验证期间并发 PointPage typed 改造曾短暂影响共享门（及 MSBuild 文件锁）；收口复跑时 a02-point 已恢复，50 passed + MSBuild 0 error 复验通过。非本任务文件，未触碰。
- A-02 其余页面不在本任务范围，由 lead 汇总。
- 未 commit；未改 baseline/threshold、GATES、SELF_AUDIT、conftest、tests list，未 git reset。

## 设计偏差

- 保留 CoreResponse 返回面：`ReflowCall<T>.Response` 仍是原核心信封，仅用于旧 `PageUi.Err` 文案；typed Value 才是页面读面。
- `ReflowDraftView` 只保留页面展示需要的字段（id/state/reflow_digest/source/decisions/replay 的读面），不回存整份 JSON；既有 ReflowService 每次都从磁盘 show 草案后发请求，因此不依赖页面回传原文。
- 边界解析对形状异常返回 null，页面按旧逻辑回退通用 Err 或「check 未返回 report」；正常核心 schema 形状下与旧行为一致。旧页面 S() 对非字符串标量宽容，typed 字段用 string? / bool? / long?，核心输出形状下等价。
- 旧文案中由控件值拼成的状态/行文本迁到 Domain/Reflow/ReflowText.cs（及 DecisionBuilder 的校验错误），页面只赋值；旧文案字符串仍全部存在于仓库并经静态门锁定。
- 页面在 handler 内保留 `_svc.Reflows` 判空并按需懒建 VM（OnNavigatedTo 也会初始化），以保留原核心未就绪/服务为空时的旧文案与 StateView；实际服务调用全部经 VM。
