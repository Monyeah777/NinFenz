# A-02 DomainPackWizardPage typed view model 报告

- Timeline: tree=tree-8e24d54d8f5d9ac3，task=a-02
- 范围：仅 DomainPackWizardPage.xaml.cs（原 32 个 JsonObject，top2）+ 新 App.Core typed 领域 Domain/DomainPackWizard + Core 单测 + 新静态门 + 本报告；不 commit。
- 结论：域包制作向导页的列表/重开/模板/查重/新建/复制/编辑文件/改标题/校验/安装/仓库全部切到 typed view model/parser；页面 JsonObject 32→0、JsonNode 1→0、JsonArray 12→0、JsonValue 0→0、GetValue< 1→0、System.Text.Json 1→0。XAML/States 分部/服务未改，A-05 取消 token 与 UX P0-5 第二批 StateView 接线保留。

## 做了什么

新增 app/windows/src/NFStudio.App.Core/Domain/DomainPackWizard/：

- DomainPackViews.cs：typed view 18 个类型（template_ref / basis / allocation / derived_from / params / check_item / issue / validation / file / install / draft / draft_row / list / conflict / suggestions / check / template / repo）。展示字段保留旧 PageUi.S() 的字符串形态（数组/对象为紧凑 JSON 文本）；可空对象承载旧 `as JsonObject` 的有/无分支。
- DomainPackText.cs：旧 S()/Truth() 的 typed 等价物：Root（CoreResponse.Result → 顶层 JSON object 的 JsonElement，否则 null，对应旧 `Result is JsonObject`）、NodeText/Read（字符串原文，Null/缺失为空，其余 JsonSerializer.Serialize 紧凑文本）、Truth（JSON bool 或大小写不敏感字符串 true）、ObjectItems（只收 object 元素并保序）、ArrayCount（原始数组长度，含非 object 元素）。
- DomainPackViewParser.cs：CoreResponse → typed view 唯一边界：List（drafts 缺失/非数组→空清单）、Draft（show/new/copy/edit/validate/install 共用）、Check、Templates、Repo。顶层非 object 或不可序列化返回 null，页面沿用旧 Err 文案；不改写业务 JSON。
- DomainPackWizardPageViewModel.cs：DomainPackCall<T>（Value + 原 CoreResponse）与包装 DomainPackWizardService 的 Templates/Show/Repo/Check/New/Copy/EditParams/EditFile/Validate/Install typed 调用，参数表与原服务一致；ParseList(CoreResponse) 为异步 list 结果做 typed 解析。

修改 app/windows/src/NFStudio.App/Pages/DomainPackWizardPage.xaml.cs（348→347 行）：

- 删除本地 `I(JsonNode?)` 助手与 `using System.Text.Json.Nodes`；`_doc` 改为 DomainPackDraftView?，`_files` 改为 List<DomainPackFileView>；ApplyDoc 改用 typed 字段，保留 `InstallButton.IsEnabled = state == "validated"` 等门禁锚点。
- 其余 handler 保留原 `var svc = _svc.DomainPackWizards; if (svc is null) …` 判空/文案，随后 `new DomainPackWizardPageViewModel(svc)` 调 typed op；`call.Value is { } doc` 判空、`Err(call.Response)` 走原 CoreResponse 文案。
- LoadDraftsAsync 保留 A-05 结构：`PageOps.Begin()` → `ShowDraftsLoading()` → `PageOps.RunAsync(lease, ct => BackgroundWork.Run(() => svc.List(ct), ct), …)`；回调内 `vm.ParseList(r)` 转 typed；`PageOps.IsCurrent(lease)` + App.ReportUiException + `ShowDraftsFailed(ex.Message)` 保持。
- 旧展示文案逐字保留：字符串字面量对比（git HEAD vs 新文件）旧 246 个，新 175 个；缺的 93 处 = 51 个 JSON key 字面量（全部移入 Core parser），用户可见文案 0 丢失、新增用户可见字面量 0。
- States 分部 DomainPackWizardPage.States.cs、XAML、DomainPackWizardService.cs 未改；第二批 DraftsState/PageStates 与 --confirm 安装确认闸均未回退。

测试/门：

- app/windows/tests/NFStudio.App.Core.Tests/DomainPackWizardViewTests.cs（新增）：Text 语义（string/number/bool/null/object/array、Truth 字符串宽容、ObjectItems 跳坏元素、ArrayCount 原始长度、Root 只认顶层 object）、List/Draft/Check/Templates/Repo 解析、copied_from 紧凑 JSON 与 tree_digest、validation.issues 原始计数 vs object 列表、坏形状降级与顶层非 object 回退 null。
- app/windows/tests/NFStudio.App.Core.Tests/Program.cs：仅追加 3 行（注释 + `DomainPackWizardViewTests.Run(Check)`）。
- app/tests/test_windows_domainpack_wizard_typed_view.py（新增静态门，6 条）：Domain 文件存在、页面 JSON 类型/旧解析边 0（含 `\bJson[A-Z]` 正则）、全部路径经 typed VM/parser、Domain 无 UI 依赖且代码不碰 JsonObject/JsonNode（只读 JsonElement）、XAML 控件名/14 个事件/旧文案锚点/A-05 与第二批 StateView 接线保留、Core 测试接线。

## 验证证据

- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-restore` → EXIT=0；输出 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`（含 DomainPackWizardViewTests）。
- `& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore -nologo -v:minimal -clp:Summary` → MSBUILD_EXIT=0，0 个警告 / 0 个错误，输出 12 行、WARN_OR_ERROR_LINES=0。
- `python scripts/windows_internal_quality_ratchet.py --check` → `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`；json_object 1589→1560、json_node 165→164、get_value_generic 245→244、cancellation_token 26→26、null_forgiving 0→0、empty_catch 0→0、async_void 0→0、max_member_block_lines 123→123、member_blocks_ge_60 19→18。baseline/threshold 未改。
- 新静态门：`python -m pytest app/tests/test_windows_domainpack_wizard_typed_view.py -q` → 6 passed。
- 相关 v6/静态面扩展：`pytest` 跑新门 + test_v6_17_contract + test_windows_a05_cancellation + test_windows_ux_states + test_windows_v6_page_behaviors + test_windows_v6_pages + test_windows_internal_quality_ratchet + test_windows_xaml_wellformed + test_windows_csharp_coverage + test_windows_i18n_lint + test_windows_i18n_resources + test_windows_ux_terms + test_windows_ux_design_gates + test_windows_q0_encoding → 80 passed（76.23s）。
- 独立 `--check` 与 v6/a05/stateview 门另跑一轮：34 passed + RATCHET_EXIT=0。
- 页面 token 实测（HEAD→新）：JsonObject 32→0、JsonNode 1→0、JsonArray 12→0、JsonValue 0→0、GetValue< 1→0、System.Text.Json 1→0、JsonElement 0→0。

## 剩余 / 遗留

- 未做 WinUI 真机 UI smoke / 读屏实跑（本环境仅编译 + 单测 + 静态门；XAML 未改，WinUI 构建 0 warning/0 error）。
- A-02 其余页面不在本任务范围。
- 未 commit；未改 baseline/threshold、GATES/SELF_AUDIT、conftest、tests list；未 git reset。工作区中 GATES.json/SELF_AUDIT.json 及 .ptc-* / Domain/Consistency 等非本任务改动未触碰。
- 本任务范围内无剩余阻塞项。

## 设计偏差

- 异步 list 仍由页面直接 `svc.List(ct)`（DomainPackWizardService）走 A-05 token，再由 `DomainPackWizardPageViewModel.ParseList(r)` → `DomainPackViewParser.List` 做 typed 解析：若在 VM 上放带 `CancellationToken` 参数的 List 包装，会让棘轮 cancellation_token 26→27（只降不涨）失败，且会丢掉既有门禁要求的 `svc.List(ct)` 字面锚点。其余 op 均经 VM 调原服务；保留 CoreResponse 作旧 Err 文案。
- VM 无状态、每个 handler 用 `new DomainPackWizardPageViewModel(svc)`：保留旧 `var svc = _svc.DomainPackWizards; if (svc is null)` 判空与旧文案，并满足 v6 行为门“至少一个 Click handler 内含 `_svc.`”。
- 展示字符串格式化仍留在页面（表达式逐字对齐旧实现），Core 只做 typed 边界解析/文本语义；`?.`+`?? ""` 等价于旧 `S(node)` 对 null/缺失对象的空串。
- Truth 兼容旧行为：JSON bool 与大小写不敏感字符串 "true" 为真；数字等其他形状为 false。validation.IssuesCount 保留旧原始数组长度（含非 object 元素），Issues 列表只列 object 元素；Templates.FilesCount 同样是原始数组长度。
- Core 仅用 JsonElement（SerializeToElement/Serialize）读边界，不构造/改写业务 JSON，也不使用 JsonObject/JsonNode/JsonArray/JsonValue 类型（文档注释中提及旧名，静态门按非注释代码行判断）。
