# A-02 ProviderPage typed view model 报告

- Timeline: tree=tree-8e24d54d8f5d9ac3，task=a-02
- 范围：仅 ProviderPage.xaml.cs（原 32 个 JsonObject 计数、页面成员块 top1）+ 新 App.Core typed 领域 + 新测试/静态门/本报告；不 commit。
- 结论：ProviderPage 的读/展示/操作路径已全部切到 typed view model；页面 JsonObject 32 -> 0，JsonNode 1 -> 0，JsonArray 14 -> 0，JsonValue 0，GetValue< 0，System.Text.Json 1 -> 0。

## 做了什么

新增 `app/windows/src/NFStudio.App.Core/Domain/Provider/`：

- ProviderViews.cs：typed view（cost/stats、能力卡、invalid、list、issue、validate、requirement、candidate、chosen、plan、plan row、plan list、verify、attach）。字段沿用旧 PageUi.S 文本语义。
- ProviderJson.cs：核心响应 -> JsonElement 的唯一边界；保留旧 PageUi.S 语义（null/缺失为空、字符串原文、其余值紧凑 JSON 文本）、Raw 回退语义、旧 Arr 的逐项 S 语义（TextItems）、原始数组长度（ArrayCount）与 is null 判定（HasValue）。
- ProviderParser.cs：核心响应 -> typed view 的 parse（ListProviders / ShowProvider / ValidateCard / SaveCard / Plan / SavePlan / ShowPlan / ListPlans / Verify / AttachNeeds）；Result 非对象返回 null，由页面沿用旧 Err 文案；数组只取对象条目；原始 invalid 数组长度仍按 ArrayCount 复现旧 `(invalid as JsonArray)?.Count ?? 0`。
- ProviderText.cs：旧页面展示文案逐字搬运（能力卡、list 行/摘要、invalid 行、validate 头/issue 行、保存卡摘要、plan counts/chosen/digest、candidate 行、missing 行、plan saved、plan row、plan list 摘要、candidate detail、verify、attach 摘要）。
- ProviderPageViewModel.cs：包装 ProviderService；`ProviderCall<T>`（typed Value + 原 CoreResponse）覆盖页面用到的全部 11 个操作。

修改：

- ProviderPage.xaml.cs：全部 JSON 节点读取替换为 typed view model / ProviderText；不再 using System.Text.Json.*；保留全部 XAML 控件名/事件处理器/服务可用性判断（`_svc.Providers is null || _vm is null`）/确认闸/状态提示/错误路径/旧文案锚点；OnNavigatedTo 构建 `_vm`。页面 424 -> 275 行。
- 未改 ProviderPage.xaml、ProviderService.cs、其他页面。
- app/windows/tests/NFStudio.App.Core.Tests/ProviderViewTests.cs（新增）；Program.cs 仅追加 `ProviderViewTests.Run(Check)` 接线（+3 行）。
- app/tests/test_windows_provider_typed_view.py（新增静态门，6 个测试）：页面无 JSON 类型/解析边；全部路径走 typed VM/文案；Domain 不依赖 UI/旧 JsonNode 节点类型；XAML 事件/控件/旧文案锚点仍在；core 测试已接线；ProviderService 调用保留。

## 验证证据

- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore` -> exit 0，`PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`（含新 `ProviderViewTests.Run(Check)`）。
- MSBuild Release x64（VS2022 Community MSBuild 17.14，app/windows/src/NFStudio.App/NFStudio.App.csproj /p:Configuration=Release /p:Platform=x64 /restore）-> exit 0，CoreClient/App.Core/App 全部构建成功，`0 个警告 / 0 个错误`。
- `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` -> `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`；baseline/threshold 未改。页面 JsonObject 32 -> 0、JsonNode 1 -> 0、JsonArray 14 -> 0、JsonValue 0、GetValue< 0、System.Text.Json 1 -> 0；仓库 json_object 1538 -> 1506、json_node 164 -> 163；member_blocks_ge_60 18 -> 18、max_lines 123 -> 123、null_forgiving 0 -> 0；无 Provider 文件进入成员块 top 列表。
- `python -X utf8 -m pytest app/tests/test_windows_provider_typed_view.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_v6_pages.py app/tests/test_windows_ux_states.py app/tests/test_windows_ux_design_gates.py app/tests/test_windows_csharp_coverage.py app/tests/test_windows_xaml_wellformed.py -q` -> 49 passed。
- `python -X utf8 -m pytest app/tests/test_v6_50_e2e.py -q` -> 16 passed（含 V6-50 Studio static surface：ProviderPage 控件/处理器/VirtualKey/AutomationProperties 锚点）。
- `python -X utf8 -m pytest app/tests/test_v6_45_e2e.py -q` -> 14 passed。

## 剩余 / 遗留

- ProviderPage 范围内无剩余阻塞项。
- 未做 WinUI 真机 UI smoke（本环境仅做编译 + 静态/单测验证；XAML 未改）。
- 未运行 V6-51/V6-54 全量 e2e（它们仅与 route-plan 后端相关，与页面 typed 迁移无直接关系；本次验证了 V6-50/V6-45 与全部页面静态门）。
- 未改 baseline/threshold、GATES.json、SELF_AUDIT.json、conftest、tests list；未 git reset、未 commit。
- 工作区存在并发 agent 的改动（GATES/SELF_AUDIT/其他 Domain 等）未触碰；Program.cs 并发接线保留（diff 仅 +3 行）。

## 设计偏差

- 保留 CoreResponse 返回面：`ProviderCall<T>.Response` 仍是原核心信封，用于旧 Err 文案与 `Response.Error is not null` 判断；typed Value 才是页面读面。页面错误判断保留 `call.Response.Error is not null || call.Value is not { } r`，与旧 `res.Error is not null || res.Result is not JsonObject` 语义一致。
- Root 结果非对象时 parser 返回 null；非对象数组条目在显示时跳过，但 invalid 的 Count 仍用原始数组长度（ArrayCount）复现旧 `(invalid as JsonArray)?.Count ?? 0` 语义；`chosen_provider_id` 缺失/JSON null 用 `ChosenProviderIdPresent=false` 复现旧 `is null ? "null"` 语义。
- 旧 `S()` 的 null→空、字符串原文、非字符串紧凑 JSON 文本语义集中在 ProviderJson；旧 `Arr()` 由 ProviderJson.TextItems + ProviderText.Arr 组合复刻（含 null 元素→空串、数字/布尔→紧凑 JSON 文本）；旧 `source/needs/provider_needs?.ToJsonString() ?? "{}"` 回退由 ProviderJson.TextOr 保留，并有单测锁定。
- 页面保留 OnHelp 的旧口径长文案与全部旧提示文案；展示模板集中在 ProviderText（页面只拼列表/流程）。
- UI 依赖仍只在页面；Domain/Provider 无 Microsoft.UI.Xaml 依赖。
