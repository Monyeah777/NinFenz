# A-02 FormTemplatePage typed view model 报告

- Timeline: tree=tree-8e24d54d8f5d9ac3，task=a-02
- 范围：仅 FormTemplatePage.xaml.cs（原 52 个 JsonObject）+ 新 App.Core typed 领域 + 新测试/静态门/本报告；不 commit。
- 结论：FormTemplatePage 的读/展示/操作路径已全部切到 typed view model；页面 JsonObject 52 -> 0，页面 System.Text.Json / JsonObject / JsonNode / JsonArray / JsonValue / GetValue< 均为 0。

## 做了什么

新增 `app/windows/src/NFStudio.App.Core/Domain/FormTemplates/`：

- FormTemplateViews.cs：typed view（模板/样例注册表、模板/样例详情、模板起手、样例打开/验证/导出、issue/format/file 行）。
- FormTemplateJson.cs：核心响应 -> JsonElement 的唯一边界；保留旧 PageUi.S 语义（null/缺失为空、字符串原文、其它值紧凑 JSON 文本；严格 bool 判定只认真布尔 true）。
- FormTemplateParser.cs：核心响应 -> typed view 的 parse（8 个操作：TemplateRegistry / SampleRegistry / TemplateShow / SampleShow / TemplateStart / SampleOpen / SampleVerify / SampleExport）；结果不是对象或缺 template/sample 对象时返回 null，由页面沿用旧 Err 文案。
- FormTemplateText.cs：旧页面展示文案逐字搬运（列表/冲突/无效/缺模板/缺样例行、registry digest 行、模板/样例详情、起手/打开/验证/导出状态与 digest、issue 行、首个导出格式选择）。
- FormTemplatePageViewModel.cs：包装 FormTemplateService；`FormTemplateCall<T>`（typed Value + 原 CoreResponse）覆盖页面用到的全部 8 个操作。

修改：

- FormTemplatePage.xaml.cs：全部 JSON 节点读取/构造替换为 typed view model / FormTemplateText 调用；不再 using System.Text.Json.Nodes；保留全部 XAML 控件名/事件处理器/确认闸/状态提示/错误路径/旧文案锚点（含 NF-FT-015）。XAML 未改。
- app/windows/tests/NFStudio.App.Core.Tests/FormTemplateViewTests.cs（新增）；Program.cs 仅追加 `FormTemplateViewTests.Run(Check)` 接线（工作区另有并发 agent 的 Diff 改动，未触碰）。
- app/tests/test_windows_formtemplate_typed_view.py（新增静态门）：页面无 JSON 类型/解析边；全部路径走 typed VM/文案；Domain 无 UI/旧 JSON 节点依赖；XAML 事件/控件/旧文案锚点仍在；core 测试已接线。

## 验证证据

- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore` -> exit 0，输出 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`（含新增 FormTemplateViewTests）。
- MSBuild Release x64（VS2022 MSBuild，app/windows/src/NFStudio.App/NFStudio.App.csproj /p:Configuration=Release /p:Platform=x64 /restore）-> exit 0，CoreClient/App.Core/App 全部构建成功，无 error/警告输出。
- `python scripts/windows_internal_quality_ratchet.py --check` -> `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`；baseline/threshold 未改。当前仓库 json_object=1953、json_node=181（baseline 2051/182）；页面自身 JsonObject 52 -> 0。
- `python -m pytest app/tests/test_windows_formtemplate_typed_view.py app/tests/test_v6_34_e2e.py::test_q14_studio_static_surface app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py -q` -> 18 passed。
- 扩展静态面 `test_windows_csharp_coverage.py test_windows_internal_quality_ratchet.py test_windows_xaml_wellformed.py` + 上述新门/v6 门 -> 29 passed。
- `python -m pytest app/tests/test_v6_34_e2e.py -q` -> 15 passed。
- 逐项计数：旧页 JsonObject=52/JsonNode=1/JsonArray=37/JsonValue=1/GetValue<=1/System.Text.Json=1，新页全部 0；新增 Domain 文件内同样为 0（静态门断言）。页面 347 -> 306 行。

## 剩余 / 遗留

- FormTemplatePage 范围内无剩余阻塞项。
- 未做 WinUI 真机 UI smoke（本环境仅做编译 + 静态/单测验证；XAML 未改）。
- A-02 其余页面不在本任务范围，由 lead 汇总。
- 未 commit；未改 baseline/threshold、GATES、SELF_AUDIT、conftest、tests list；未 git reset。

## 设计偏差

- 保留 CoreResponse 返回面：`FormTemplateCall<T>.Response` 仍是原核心信封，仅用于 `Err(res.Response)` 文案；typed Value 才是页面读面。
- 核心返回形状异常（非对象 Result / 缺 template 或 sample 对象）-> parser 返回 null，页面回退旧 `Err(res.Response)` + 旧状态文案；注册表缺列表字段按旧行为当空列表；数组中非对象条目显示时跳过，同时保留原始数组长度用于旧 `Count` 语义的 digest/status（正常核心形状下一致）。
- 旧 `S()` 文本语义与旧严格 bool 判定（already/passed 仅 JSON true 为真）通过 FormTemplateJson 统一保留，新增单测逐项锁定。
- 导出格式由 typed card 的 `ExportFormats`（逐元素旧 S 文本）首个非空选择，缺省 `md`，与旧 `(exp["export_formats"] as JsonArray)[0]` 行为一致。
