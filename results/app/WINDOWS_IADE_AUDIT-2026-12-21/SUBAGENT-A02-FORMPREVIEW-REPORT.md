# A-02 FormPreviewPage typed view model 报告

- Timeline: tree=tree-8e24d54d8f5d9ac3，task=a-02
- 范围：仅 FormPreviewPage.xaml.cs（原 28 个 JsonObject）+ 新 App.Core typed 领域（Domain/FormPreview）+ 新测试/静态门/本报告；不 commit。
- 结论：FormPreviewPage 的读/展示/回源/复核路径已全部切到 typed view model；页面 JsonObject 28 -> 0，JsonNode 2 -> 0，JsonArray 11 -> 0，JsonValue 1 -> 0，GetValue< 1 -> 0，System.Text.Json 1 -> 0（JsonElement 亦为 0）。

## 做了什么

新增 `app/windows/src/NFStudio.App.Core/Domain/FormPreview/`：

- FormPreviewViews.cs：typed view（preview/kind/parity/mismatch/item/card/page/source link、source result、verify result、issue）。
- FormPreviewJson.cs：核心响应 -> JsonElement 的唯一边界；保留旧 PageUi.S 语义（null/缺失为空、字符串原文、其它值紧凑 JSON 文本；严格 bool 只认真布尔 true）。
- FormPreviewParser.cs：核心响应 -> typed view 的 parse（Document/Preview/Source/Verify）；结果不是对象返回 null，由页面沿用旧 Err 文案。
- FormPreviewText.cs：旧页面展示文案逐字搬运（摘要行、parity/mismatch 行、HTML 摘要、块行、分页按钮内容/Tag/无障碍名、页体、问答行/状态、来源条目/结果、verify 结果/状态、状态标签）。
- FormPreviewDocument.cs：typed View + 原样载荷（只在 Domain 内保存，回传 preview-verify / preview-source）；另承接内联 artifact 文本解析（非 object 返回 null，语法错误向上抛给页面旧 catch）。此文件是 Domain 内唯一出现旧 JSON 节点类型的桥。
- FormPreviewPageViewModel.cs：包装 FormPreviewService；`FormPreviewCall<T>`（typed Value + 原 CoreResponse）覆盖页面用到的全部 4 个服务调用：ShowArtifact / BuildArtifact / Verify / Source。

修改：

- FormPreviewPage.xaml.cs：全部 JSON 节点读取/构造替换为 typed view model / FormPreviewText 调用；不再 using System.Text.Json.Nodes；保留 XAML 控件名/事件处理器/旧文案/服务操作；保留 A-04 的 Display 拆分（RenderSummary/RenderItems/RenderSources，typed 签名）与 `TabIndex = 15 + pageNavIndex++`；XAML 未改。
- app/windows/tests/NFStudio.App.Core.Tests/FormPreviewViewTests.cs（新增）；Program.cs 仅追加 `FormPreviewViewTests.Run(Check)` 接线。
- app/tests/test_windows_formpreview_typed_view.py（新增静态门）：页面无 JSON 类型/解析边；全部路径走 typed VM/文案；A-04 渲染拆分锁定；XAML 控件/事件/旧文案锚点仍在；Domain 除唯一载荷桥外无旧 JSON 节点类型；core 测试已接线。

## 验证证据

- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore` -> exit 0，输出 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`（含新增 FormPreviewViewTests）。
- MSBuild Release x64（VS2022 MSBuild，`app/windows/src/NFStudio.App/NFStudio.App.csproj /p:Configuration=Release /p:Platform=x64 /restore`）-> exit 0，CoreClient / App.Core / App 全部构建成功，无 error/警告输出。
  过程说明：最初两次构建因并发 LengthPage 迁移的暂态（LengthPage 新增 OnNavigatedTo override，同时 PageInjection.g.cs 仍含 LengthPage 注入块）在非本任务文件报 CS0111；未改该文件，先用隔离副本（临时副本中移除 LengthPage override）验证退出 0；Length agent 修正后，真实工作区重跑 MSBuild exit 0。
- `python scripts/windows_internal_quality_ratchet.py --check` -> `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`；当前 json_object=1390（baseline 1434）、json_node=162（baseline 163）、get_value_generic=239（baseline 241）；baseline/threshold 未改。
- `python -m pytest app/tests/test_windows_formpreview_typed_view.py app/tests/test_v6_37_e2e.py::test_q14_accessibility_and_studio_static app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_a05_cancellation.py app/tests/test_windows_ux_a11y.py -q` -> 44 passed（新静态门 7 项含在内）。
- 逐项计数（旧页 -> 新页）：JsonObject 28 -> 0、JsonNode 2 -> 0、JsonArray 11 -> 0、JsonValue 1 -> 0、GetValue< 1 -> 0、System.Text.Json 1 -> 0；行数 374 -> 285。新增 Domain 文件内 JsonObject/JsonNode/JsonArray/JsonValue 只允许 FormPreviewDocument 载荷桥（静态门断言）。

## 剩余 / 遗留

- FormPreviewPage 范围内无剩余阻塞项。
- 未做 WinUI 真机 UI smoke / 读屏实测（本环境仅做编译 + 静态/单测验证；XAML 未改）。
- A-02 其余页面不在本任务范围，由 lead 汇总。
- 未 commit；未改 baseline/threshold、GATES、SELF_AUDIT、conftest、tests list；未 git reset。工作区同时存在其他 agent 的 LengthPage/Length 领域/测试改动与 app/results/GATES.json、SELF_AUDIT.json 改动，均未触碰。

## 设计偏差

- 保留 CoreResponse 返回面：`FormPreviewCall<T>.Response` 仍是原核心信封，仅用于 `Err(res.Response)` 文案；typed Value 才是页面读面。
- preview 回传 verify/source 需要原对象：`FormPreviewDocument.Payload` 以 internal 保存原 CoreResponse.Result（不序列化重排，不暴露给页面）；`FormPreviewDocument.cs` 是 Domain 内唯一旧 JSON 节点桥，页面只读 typed `View`。
- 内联 artifact 文本解析移入 ViewModel/Document：`BuildFromText` 对非 JSON object 返回 null（页面沿用 NF-PRV-005 文案），JSON 语法错误照旧抛出（页面旧 catch 输出 NF-PRV-001 文案）；File.ReadAllText 与 catch 仍在页面，错误文案与状态不变。
- 旧 `S()` 文本语义与旧严格 bool 判定通过 FormPreviewJson 统一保留，单测逐项锁定（数字 ordinal/citation 转文本、非布尔/字符串布尔一律 false、非对象数组条目跳过但 raw 数组长度保留给摘要 pages 数）。
- A-04 的 RenderSummary/RenderItems/RenderSources 名称与调用分工保留，参数由 JsonObject 改为对应的 typed view（RenderSummary(FormPreviewView, FormPreviewKindView, FormPreviewParityView, string, bool) 等）。
