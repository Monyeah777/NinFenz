# A-02 NumberPage typed view model 报告

- Timeline: tree=tree-8e24d54d8f5d9ac3，task=a-02
- 范围：仅 NumberPage.xaml.cs（原 46 个 JsonObject，top1）+ 新 App.Core typed 领域 Domain/Number + 测试/静态门/本报告；不 commit。
- 结论：NumberPage 的公式构建/校验/求值/保存/回溯/重算/渲染/quantity 路径全部切到 typed view model，页面 JsonObject 计数 46 → 0；System.Text.Json / JsonObject / JsonNode / JsonArray / JsonValue / JsonElement / GetValue< 均为 0。

## 做了什么

新增 `app/windows/src/NFStudio.App.Core/Domain/Number/`：

- NumberViews.cs：typed view（issue / result / 列表项 / 节点 / 校验 / 求值 / trace / save / render / quantity 共 22 个类型）。
- NumberFormula.cs：`NumberFormulaForm` / `NumberPrecisionForm` + `NumberFormulaBuilder`；与旧 BuildFormula/BuildPrecision/ParseWhere/Agg/IntOf 等价（op 白名单、where 静态对象、精度默认、round/yoy 字段、旧 FormatException 文案与错误顺序）；AST 序列化只在 App.Core 内。
- NumberViewParser.cs：CoreResponse → typed view 唯一边界；list 只接受 nodes 数组（缺失/null/形状不符返回 null → 旧 Err）；show/eval 在内部保留完整节点供只读重算。
- NumberPageViewModel.cs：包装 NumberService；`NumberCall<T>`（Value + 原 CoreResponse）；List / Show / Validate / Eval / EvalNode / Trace / Save / Render / QuantityValidate(Response) / QuantityParse(Response)。
- NumberText.cs：旧页面逐字文案（列表行 / issue 行 / digest / result / trace 面板 / recompute / save / render / quantity；quantity round-trip 的 True/False 大写也保持）。

修改：

- NumberPage.xaml.cs（578 → 393 行）：全部改走 typed VM；删除 Truth/ParseWhere/Agg/IntOf/Short；保留 BuildFormula/BuildPrecision/ShowIssues/ShowNodeResult 名称、全部 XAML 控件名/事件/旧状态与错误文案、确认闸、只读/写入路径、quantity 预览/round-trip 文案。
- app/windows/tests/NFStudio.App.Core.Tests/NumberViewTests.cs（新增）+ Program.cs 仅追加 `NumberViewTests.Run(Check)` 接线（Program.cs 另有并发 SlotTasks agent 的追加，未触碰）。
- app/tests/test_windows_number_typed_view.py（新增静态门）：页面 JSON 边 0、全部路径经 typed VM、Domain 无 UI 依赖、XAML 事件/控件/旧文案锚点、core 测试接线。
- XAML 未改；NumberService.cs 未改（继续收 JsonObject，typed AST 在 App.Core 转回它）。

## 验证证据

- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore` → exit 0，输出 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`（含 NumberViewTests）。
- MSBuild Release x64（VS2022 MSBuild.exe，NFStudio.App.csproj，/p:Configuration=Release /p:Platform=x64 /restore /v:m）→ exit 0；输出无 warning/error 行（WARN_OR_ERROR_LINES=0）。
- `python scripts/windows_internal_quality_ratchet.py --check` → `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`；json_object=1784（baseline 1860）、json_node=172（baseline 176）、get_value_generic=251（baseline 252）、member_blocks_ge_60=21（baseline 21）；baseline/threshold 未改。
- `python -m pytest app/tests/test_windows_number_typed_view.py app/tests/test_v6_23_contract.py app/tests/test_v6_27_contract.py -q` → 20 passed。
- 扩展受影响静态面：`test_windows_i18n_lint.py test_windows_csharp_coverage.py test_windows_v6_pages.py test_windows_v6_page_behaviors.py test_windows_xaml_wellformed.py test_windows_internal_quality_ratchet.py` → 25 passed。
- 页面 token 计数：JsonObject 46 → 0；JsonNode / JsonArray / JsonValue / JsonElement / GetValue< / System.Text.Json / Truth( / ToJsonString 均 0。

## 剩余 / 遗留

- NumberPage 范围内无剩余阻塞项。
- 未做 WinUI 真机 UI smoke（本环境仅做编译 + 单测 + 静态门验证；XAML 与交互行为未改）。
- A-02 其余页面不在本任务范围，由 lead 汇总。
- 未 commit；未改 baseline/threshold、GATES、SELF_AUDIT、conftest、tests list，未 git reset。

## 设计偏差

- 保留 CoreResponse 返回面：`NumberCall<T>.Response` 仍是原核心信封，仅用于旧 `PageUi.Err` 文案；typed Value 才是页面读面。
- 为满足既有 `test_v6_27_contract.py` 的旧字面量门，NumberPage 的 quantity 两个 handler 仍直接写 `_svc.Numbers.QuantityValidate(` / `_svc.Numbers.QuantityParse(`（保留旧服务调用），随后把 CoreResponse 交给 `_vm.QuantityValidate(response)` / `_vm.QuantityParse(response)` 做 typed 解析；其余操作全部经 VM 调 NumberService。
- `NumberNodeView` 内部保留完整节点 Document（internal，仅 Domain VM 重算用），页面不可见；JsonObject 只在 Domain 内用于向既有 NumberService 发请求/保留节点（Domain/Number 新增 11 处，页面 0）。
- 边界解析对形状异常/不可反序列化返回 null，页面按旧逻辑回退通用 Err 或「未找到」；正常核心 JSON 形状下与旧行为一致（旧页面 S() 对非字符串标量宽容；typed 字段是字符串 / bool? / long? 等，core 输出形状下等价）。
