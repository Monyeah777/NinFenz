# A-02 PointPage typed view model 报告

- Timeline: tree=tree-8e24d54d8f5d9ac3，task=a-02
- 范围：仅 PointPage.xaml.cs（原 34 个 JsonObject，top1）+ 新 App.Core typed 领域 Domain/Point + 测试/静态门/本报告；不 commit。
- 结论：PointPage 的列表/搜索/新建/详情/来源跳转/usage 清单/三形态预览/绑定/编辑/重渲染全部切到 typed view model；页面 JsonObject 34 → 0，JsonNode/JsonArray/JsonValue/JsonElement/GetValue</System.Text.Json 均为 0。

## 做了什么

新增 app/windows/src/NFStudio.App.Core/Domain/Point/：

- PointViews.cs：typed view（issue / invalid / by_form / usage summary / list item / list / source ref / source / unit / version / show / usage row / usage / view record / view state / views / render / operation / preview 共 19 个类型）。labels/changed/scope 用 JsonElement 保留旧 S() 的 JSON 文本展示；Sources 按 claim_refs 在前、input_refs 在后的旧顺序拍平。
- PointViewParser.cs：CoreResponse → typed view 唯一边界；list 只接受 points 数组；show 要求 point 对象；usage 要求 used_by 数组；views 要求 views 数组；形状不符/不可反序列化返回 null → 页面沿用旧 Err 回退。
- PointPageViewModel.cs：包装 PointService；PointCall<T>（Value + 原 CoreResponse）；List / Create / Show / Usage / Views / ViewShow / ViewCreate / Edit / Render（typed 请求）与 ParseSource；另保留 Render(CoreResponse) 供旧服务调用锚点后的 typed 解析。
- PointText.cs：旧页面逐字文案（列表行 / 库状态 / 创建状态 / 详情 / issue / 来源行与跳转 / 版本历史 / usage 摘要行与跳转 / 三形态预览状态 / 编辑与重渲染状态）。NodeText 对非字符串用默认 JsonSerializer.Serialize，和旧 JsonNode.ToJsonString 一样转义非 ASCII。

修改：

- app/windows/src/NFStudio.App/Pages/PointPage.xaml.cs（344 → 288 行）：全部改走 typed VM/Text；删除 Truth 与旧 JSON 字段读取；保留全部 XAML 控件名/事件/确认闸/旧状态与错误文案。页面 token：JsonObject 34→0、JsonNode 2→0、JsonArray 17→0、JsonValue 1→0、GetValue< 1→0、System.Text.Json 2→0（修改前为 HEAD 版本）。
- app/windows/tests/NFStudio.App.Core.Tests/PointViewTests.cs（新增）+ Program.cs 仅追加 PointViewTests.Run(Check) 接线（Program.cs 另有并发 Reflow agent 的追加，未触碰）。
- app/tests/test_windows_point_typed_view.py（新增静态门）：页面 JSON 边 0、全部路径经 typed VM/Text、Domain 无 UI 依赖、XAML 事件/控件/旧文案锚点、V6 行为门要求的 Render 服务调用锚点、core 测试接线。
- XAML 未改；PointService.cs 未改。

## 验证证据

- dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore → exit 0，输出 PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library（含 PointViewTests）。
- MSBuild Release x64（VS2022 MSBuild.exe，NFStudio.App.csproj，/p:Configuration=Release /p:Platform=x64 /restore /v:m）→ EXIT=0；WARN_OR_ERROR_LINES=0。
- python scripts/windows_internal_quality_ratchet.py --check → WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)；json_object 1617→1589、json_node 165→165、get_value_generic 246→245、member_blocks_ge_60 19→19、max_member_block_lines 123→123；baseline/threshold 未改。
- python -m pytest app/tests/test_windows_point_typed_view.py app/tests/test_v6_26_contract.py -q → 12 passed。
- 扩展受影响静态面（point gate + v6_26 + i18n_lint + csharp_coverage + v6_pages + v6_page_behaviors + xaml_wellformed + internal_quality_ratchet）→ 37 passed。

## 剩余 / 遗留

- PointPage 范围内无剩余阻塞项。
- 未做 WinUI 真机 UI smoke（本环境仅编译 + 单测 + 静态门；XAML 未改）。
- A-02 其余页面不在本任务范围。
- 未 commit；未改 baseline/threshold、GATES、SELF_AUDIT、conftest、tests list；未 git reset。

## 设计偏差

- 保留 CoreResponse：PointCall<T>.Response 仍是原核心信封，仅用于旧 PageUi.Err 文案；typed Value 才是页面读面。
- 为满足既有 test_windows_v6_page_behaviors.py「每个 V6 页至少一个 Click handler 体含 _svc.」的行为门，OnRerender 仍保留旧字面量 _svc.Points.Require().Render(id, true, null, null, by)，随后把 CoreResponse 交给 _vm.Render(res) 做 typed 解析；其余服务调用全部经 VM。
- JsonObject 只在 Domain 内出现（向 PointService 发 Create 请求的 source、JsonNode.Parse 的 source 载体）；页面 0。
- typed bool 字段按核心契约读 JSON boolean；异常形状（如字符串 "true"）会在边界解析回退 Err，而旧 Truth 对字符串布尔宽容；正常核心 JSON 形状下与旧行为/文案一致。列表/usage 中非对象元素按 null 跳过并保持原索引顺序。
