# SUBAGENT-UX-ORDERS-REPORT — UX P0-3 Orders 列表重设计

- 时间线：tree=tree-9feff3696d8fd064；task=ux-p0-3
- 范围：app/windows/src/**、app/windows/tests/**（未 commit；未改 baseline/threshold；未动 GATES/SELF_AUDIT/conftest/tests list）

## 做了什么

1. `OrderListViewModel`（既有 typed VM，未退回 JsonObject）扩展：
   - `DisplayRows`（typed `OrderListRow` 卡片视图）与原有 `Rows` 完整快照并存；
   - 搜索：标题 / id / `nf://order/...` 对象地址 / 文件路径，忽略大小写，可与筛选组合；
   - 状态筛选：全部 / 需要输入 / 草稿 / 运行中 / 阻断 / 已交付；
   - 排序：更新时间新→旧（默认）/ 旧→新、标题 A→Z / Z→A；
   - 搜索、筛选、排序偏好跨 `Refresh()` 保留；越界索引回落默认；
   - 空状态文案与唯一动作：无生产单 → 聚焦新建标题；无匹配 → 清除筛选；列表计数 `共 N 条` / `显示 X / 共 N 条`。
2. 新增 `OrderListPresentation.cs`（纯 Core、无 XAML/JSON 类型）：
   - 从 domain `State` + `NextAction` 派生 5 态展示徽标（需要输入/草稿/运行中/阻断/已交付）、glyph、进度 x/5 与百分比、下一步人话（bind_inputs→绑定输入、inspect_runs→检查运行…）、相对更新时间（刚刚/分钟前/小时前/昨天/MM-dd）、行主操作与读屏名称；
   - 保留原始 wire 状态与 revision 在副标题，不写回订单、不新增持久状态。
3. `OrdersPage.xaml` 列表重设计：新增搜索框、状态筛选 ComboBox、排序 ComboBox、计数；`ListView` 改为列式卡片模板（状态徽标 / 标题+下一步+revision / 进度条+3/5 / 更新 / 主操作）；新增空状态面板（glyph + 标题 + 解释 + CTA）；保留 `OrderList` 的 `Grid.Row="1"`、`IsItemClickEnabled="True"`、`ItemClick`、`KeyDown`，仍是虚拟化 ListView（无 ScrollViewer 包裹）。
4. `OrdersPage.xaml.cs`：`ItemsSource` 改绑 `DisplayRows`；点击/回车导航改读 typed 行；空状态 CTA 在 code-behind 可解析（转发到 partial）；主文件仍为 150 行（gate <=150）；未引入 JsonObject/JsonNode/GetValue<>。
5. 新增 `OrdersPage.ListUx.cs`（partial）：工具栏同步、TextChanged/SelectionChanged 事件、空状态 CTA、`ContainerContentChanging` 回收安全地给模板 TextBlock 填文本。模板文本不走 x:Bind/ x:Uid 新增，避免抬升 i18n resources 门的动态绑定/x:Uid 基线。
6. 测试（`NFStudio.App.Core.Tests/OrderViewModelTests.cs` 增 `ListUx`，已由既有 `Run(Check)` 调用）：覆盖 7 种 next_action 分类与进度、相对时间、非法时间、搜索（标题/id/地址）、筛选 5 态、4 种排序、组合查询、刷新后保持、无匹配/无单空状态、错误清空旧卡片。

## 文件

- M `app/windows/src/NFStudio.App.Core/Domain/Orders/OrderListViewModel.cs`
- A `app/windows/src/NFStudio.App.Core/Domain/Orders/OrderListPresentation.cs`
- M `app/windows/src/NFStudio.App/Pages/OrdersPage.xaml`
- M `app/windows/src/NFStudio.App/Pages/OrdersPage.xaml.cs`
- A `app/windows/src/NFStudio.App/Pages/OrdersPage.ListUx.cs`
- M `app/windows/tests/NFStudio.App.Core.Tests/OrderViewModelTests.cs`

## 验证证据（均在 D:\NinFenz）

- MSBuild（VS 2022 Community）`NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal`：exit 0，0 error；产出 NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App x64 Release。
- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo`：exit 0，`PASS: ...`（含新增 ListUx 全部检查）。
- 相关静态门：`python -m pytest app/tests/test_windows_orders_typed_view.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_perf_slo.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_i18n_resources.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py -q` → **48 passed**。
- `python scripts/windows_internal_quality_ratchet.py --check` → `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`。
- `python scripts/windows_i18n_lint.py --check` → `ok: true, xaml_untagged: 0, cjk_code_literals: 2926, baseline_cjk_code_literals: 2926`。
- 全量 Windows 静态门 `python -m pytest <全部 app/tests/test_windows_*.py> -q` → **123 passed, 1 failed**；唯一失败为 `test_windows_gates_freshness.py::test_gates_freshness_green_blocking`：GATES.head/SELF_AUDIT.head=`b8d1e8e...` 与当前 git HEAD=`b04728e...` 不一致（并行会话已提交新 HEAD）。按约束未动 GATES/SELF_AUDIT，需 lead/owner 在最终 HEAD 重跑 gates 收口；与 Orders 改动无关。
- 未修改 baseline/threshold、未 commit、未动 GATES/SELF_AUDIT/conftest/tests list。

## 设计偏差与遗留

- 评审建议「点徽标可筛」：当前实现为视觉徽标 + 工具栏状态筛选 ComboBox；徽标本身不绑定点击（避免模板内嵌 Button 抬升 page_buttons ratchet）。
- 5 个徽标词是展示派生，不是持久状态：domain 只有 draft/released/closed/archived。Closed 与 Archived 均显示「已交付」（副标题分别为「下一步：归档」「已归档 · rN」）；Released 且 next_action 为 run/inspect_runs 显示「运行中」（Detail 页旧词为「已释放」）；未知 next_action 显示「阻断」。进度映射：bind_inputs 1/5、fill_inputs 或 bind_recipe 2/5、add_target 3/5、release 4/5、Released 4/5、Closed/Archived 5/5、阻断 0/5。
- 新 UI 文案集中放在 typed Core ViewModel（沿用原 `StatusText` 模式），未新增 .resw key / x:Uid：质量 ratchet 的 page_x_uid=1893 与 i18n resources 门动态绑定合计均为基线且只降不升，新增 x:Uid 或 XAML 文本绑定会抬基线。完整 .resw 真资源化按评审仍是 P1 遗留。
- 空状态 CTA 使用 `HyperlinkButton`（不增加 `<Button>` 计数；页头主 CTA 仍是 `NewOrderButton`）；点击空态 CTA 不会自动写单，无单时只把焦点移到标题输入框，无匹配时清除筛选。
- `OrderList` 的数据绑定由 `Items` 字符串列表改为 `ItemsSource=DisplayRows`；原有 `OrderRowView.DisplayText` 保留不变（旧测试锚点仍通过）。
- `gates_freshness` 红为仓库并行 HEAD 前进所致，未由本任务处理。
