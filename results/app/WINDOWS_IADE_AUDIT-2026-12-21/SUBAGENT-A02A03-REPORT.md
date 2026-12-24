# SUBAGENT-A02A03-REPORT — 蓝图 A-02「JsonObject 退场（Orders 先行）」 + A-03「ViewModel 层（Orders 先行）」

- Timeline: `tree=tree-8e24d54d8f5d9ac3` · `tasks=a-02,a-03`
- 日期: 2026-12-24
- 范围: 新增 `NFStudio.App.Core/Domain/Orders/**`、改 `ProductionOrderService.cs`、`OrdersPage.xaml.cs`、`App.Core.Tests/Program.cs`、新增 `App.Core.Tests` 两个测试文件与 `app/tests/test_windows_orders_typed_view.py`、本报告；未改 baseline/threshold、未动 GATES/SELF_AUDIT、未动 conftest 兼容层、未 git reset/stash/checkout、未 commit。

## 做了什么

### A-02 typed 领域（`app/windows/src/NFStudio.App.Core/Domain/Orders/`）

- `OrderId.cs`：`readonly record struct OrderId`，校验对齐 schema `^po_[a-z0-9][a-z0-9-]{1,62}$`；`TryParse`/`Parse`（失败抛带 `$.id` 的 `OrderParseException`）。
- `OrderState.cs`：`OrderState { Draft, Released, Closed, Archived }` + `OrderStates.TryParse/ToWire`。
- `OrderView.cs`：`OrderView` record（Id/Title/State/Revision/CreatedAt/UpdatedAt/Inputs/Recipe/Targets/Gates/Runs/History/ReleaseDigest/LastError；`NextAction` 派生）+ `OrderInputView/OrderRecipeView/OrderTargetView/OrderGateView/OrderRunRefView/OrderHistoryEventView/OrderErrorView`。
- `OrderParser.cs`：`Parse(JsonObject) -> OrderView`；缺失/类型非法/枚举非法/最小值非法抛 `OrderParseException`，`Path` 精确定位（如 `$.title`、`$.inputs[2].slot`、`$.history[0].action`），Message 也带路径；另提供 `TryParse(..., out OrderView?, out OrderParseError?)`。业务不变量仍由 core `order-check` 判定。
- `OrderTransitions.cs`：`OrderAction { Edit, Release, Revise, Close, Archive, RecordRun }`；`IsAllowed/AllowedActions/Apply/RequiresReason` 对齐 core `production_order` 的 draft→released→closed→archived、released→draft（revise）、draft→archived、draft edit、released record_run、archived 终止；`NextAction(OrderView)` 与 core `next_action` 同规则（bind_inputs/fill_inputs/bind_recipe/add_target/release/run/inspect_runs/archive/none）。
- `OrderDetailView.cs`：`OrderDetailView` record（State/Title/Steps/Evidence/NextAction + Id/Revision/Path/时间/digest/lastError）；`Steps` 为四阶段生命周期步骤（Done/Current/Pending/Skipped），`Evidence` 由 history/run/input/release_digest/last_error 派生。

### A-03 服务面 + ViewModel + 测试替身

- `OrderServiceContracts.cs`：`OrderUiState { Loading, Loaded, Error, Confirm }`、`OrderFailure`、`OrderIssueView`、`OrderRowView`（含 `DisplayText` 与 `FromSummary`）、`OrderListSnapshot`、`OrderDetailResult`（Success/Fail）、`OrderCreateResult`、`OrderDraftRequest`、`IOrdersService { Root; ListOrders(); ReadOrderDetail(path); CreateOrderDraft(title, deliveryFormId); }`。ViewModel 只依赖这些领域记录，不依赖 XAML/JsonObject/CoreResponse。
- `OrderListViewModel.cs`：初始 `Loading`；`Refresh()` → `Loaded`/`Error`（服务异常落 Error 状态并写 `ErrorMessage/StatusText`）；`ProposeCreate(title, formId)` → `Confirm`（**不调用服务写**；缺交付形态直接 Error）；`ConfirmCreate()` 才调用 `CreateOrderDraft`，失败→Error，成功→Refresh→Loaded 并保留 `CreatedPath`；`CancelCreate()` 回 Loaded 不写。
- `OrderDetailViewModel.cs`：初始 `Loading`；`Load(path)` → `Loaded`/`Error`（`ErrorCode/ErrorMessage/ErrorFix`）；`RequestReload()` 在 Loaded → `Confirm`（尚未读取）；`ConfirmReload()` 才重新 `Load`；`CancelConfirm()` 回 Loaded。**Confirm 语义是「确认重新载入」而非写状态迁移**（见设计偏差）。
- `FakeOrdersService.cs`：内存 `IOrdersService` 测试替身，可注入 `ListResult/DetailResult/CreateResult` 与异常/DetailHandler，记录 `ListCalls/DetailCalls/CreateCalls/DetailPaths/CreateRequests`，用于「未确认不写」「错误显示」断言。
- `OrdersGoalViewModel.cs`：把原 OrdersPage 的 V6-06 从目标倒推状态/编辑/撤销/建单逻辑抽为 `OrdersGoalPanelViewModel`，把 V6-07 nf:// 地址解析抽为 `OrdersAddressViewModel`，把交付形态下拉读取抽为 `OrdersPageQueries.DeliveryFormIds`；全部在 App.Core 内，保留原有中文提示与流程语义（页面只做控件映射）。

### 生产实现接入

`ProductionOrderService.cs`：
- `ProductionOrderService : IOrdersService`。
- `ListOrders()`：由既有 `List()` 的 `ProductionOrderSummary` 映射 `OrderRowView`，映射失败（id/state 非法）归入 invalid，不丢文件；行为/排序沿用原 List()。
- `ReadOrderDetail(path)`：先走既有 `Read(path)`（核心 `order-check` + 文件读取），再把 `Result.order` 经 `OrderParser.Parse` → `OrderDetailView.From`；失败映射 `OrderFailure`（缺文件/损坏/不合法 code 保留，解析错误带 `ex.Path`）。
- `CreateOrderDraft(title, formId)`：委托既有 `CreateDraft`（order-new → canonical → 原子写），typed 返回路径或 `OrderFailure`。

### OrdersPage 实际接入（UI 行为保持）

`OrdersPage.xaml.cs` **353 → 150 行**：
- 列表、空/错误状态、行显示文本、无效文件提示、键盘 Enter/点击导航全部改走 `OrderListViewModel`（typed `OrderRowView`/`OrderIssueView`），不再读 `ProductionOrderSummary` 原始字段；`DisplayText` 与原行格式一致。
- 新建流程走 `ProposeCreate` + `ConfirmCreate`（同一次按钮点击内完成 propose+confirm，保持原单击即建的行为；未确认不写由 VM 测试覆盖），成功路径/清空标题/导航与原行为一致；缺交付形态/标题为空/服务失败的提示文本保持原样。
- V6-06 目标倒推所有按钮/选择事件改调 `OrdersGoalPanelViewModel`，页面 `RenderGoal` 只把属性写到原控件；V6-07 地址解析改调 `OrdersAddressViewModel`；交付形态下拉改调 `OrdersPageQueries`。
- 页面不再包含 `using System.Text.Json` / `JsonObject` / `GetValue<`；仍保留 `_svc.` 服务锚点与 `StatusText` 可见反馈锚点（既有 V6 静态契约测试通过）。
- 未改 `OrdersPage.xaml`（所有控件名/事件名不变）。

### 测试

新增 `app/windows/tests/NFStudio.App.Core.Tests/OrderDomainTests.cs`：
- OrderId/State 正反例；有效订单全字段解析（含 inputs/recipe/targets/gates/runs/history/last_error/release_digest）；`JsonNode.Parse` 文本回环；20+ 缺失/非法字段的 `OrderParseException.Path` 断言与 `TryParse` 定位错误；状态迁移全表正反例/`Apply`/`AllowedActions`/`RequiresReason`/非法迁移抛异常；`NextAction` 各分支；`OrderDetailView` 步骤/证据映射（含 archived-from-draft skip 与 closed）。

新增 `OrderViewModelTests.cs`：
- List VM：初始 Loading、Loaded 行/无效文件/状态文本、空列表、服务异常→Error；ProposeCreate→Confirm 且 `CreateCalls==0`（未确认不写）；Cancel 不写；ConfirmCreate 写一次并 Refresh 回 Loaded + path；缺交付形态不写并 Error；Create 失败/异常→Error；非 Confirm 状态 ConfirmCreate 不写。
- Detail VM：初始 Loading、Load→Loaded、RequestReload→Confirm 且未再读、Cancel 回 Loaded、ConfirmReload 重新读；失败/异常→Error（code/message/fix）；错误态不能进 Confirm；出错后再次 Load 可恢复；Confirm 后重读失败→Error。

`Program.cs` 在 `failures.Count > 0` 判定前调用 `OrderDomainTests.Run(Check); OrderViewModelTests.Run(Check);`（使新增失败也计入原有 PASS/FAIL 判定）。

新增 `app/tests/test_windows_orders_typed_view.py`：纯静态 5 条断言（领域文件齐全、Parser/Transitions API 形状、四态与 Fake/IOrdersService、OrdersPage ≤150 且无 System.Text.Json/JsonObject/GetValue<、Program 已接线四态测试）。

## 验证命令与结果

```
# App.Core.Tests（Release）
dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release
# exit 0; PASS: layout clamp/roundtrip + agent policy + ... (新增 OrderDomainTests/OrderViewModelTests 已在此路径执行

# 全量应用构建（Release x64）
& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal
# exit 0; NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App 均生成，0 error

# 相关 Windows 静态门
python -X utf8 -m pytest app/tests/test_windows_orders_typed_view.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_perf_slo.py -q
# 36 passed

# 除 E2E journey 外的全部 test_windows_*
python -X utf8 -m pytest <all test_windows_*.py except e2e_journeys> -q
# 74 passed, 1 failed: test_windows_gates_freshness.py::test_gates_freshness_green_blocking
#   原因：GATES/SELF_AUDIT head=b8d1e8e != 当前 git HEAD 398133d（并行会话提交/未刷新，本任务按限制未动 GATES/SELF_AUDIT，不是本次改动引入）

# 质量棘轮
python scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
```

质量棘轮数值（本任务改后）：`json_object` 2265 → 2251、`get_value_generic` 276 → 271、`json_node` 192 → 192、`null_forgiving` 356 → 356、`empty_catch` 0、`async_void` 0、`member_blocks_ge_60` 25 → 25、`max_member_block_lines` 123 → 123。没有更新 baseline/threshold。

## 遗留/未完成

1. **`OrderDetailPage.xaml.cs`（880 行）未迁移**：仍含 `using System.Text.Json.Nodes` / `JsonObject` / `GetValue<`，也未接入 `OrderDetailViewModel`。本任务允许修改的 Pages 文件只有 `OrdersPage.xaml.cs`，故只完成 Orders 列表页 + 详情 VM/领域/测试；`A-02` 的「UI 层 JsonObject 归零 / 无 using System.Text.Json / GetValue< 在 UI 0」只在 OrdersPage 达成，全 UI 尚未达成。
2. **详情 VM 的 Confirm 目前是「确认重新载入」**，不是 release/close/archive 等写状态迁移：`ProductionOrderService` 现有代码没有这些写的 C# 入口，补写路径需要复刻 core 锁/参数门/冻结 guard/修订快照/原子写等（CLI `order_cmd._mutate` 才有），超出本次范围且无 core 集成测试保障，故未实现 `IOrdersService` 的 transition 写 API。列表 VM 的 Confirm 是真正的「待确认新建 draft（未确认不写）」。
3. `OrderDetailPage.xaml.cs` 的详情展示/干跑/可满足性/解释/参数/复现/运行锁仍直接走旧服务与 JsonObject；`OrderDetailViewModel` 已可单测但不是页面生产路径。
4. 未运行全量 `app/tests`（只跑了全部 Windows 静态门，未跑 E2E journey/全量 order Python 测试）；`test_windows_gates_freshness.py` 的 1 个失败依赖并行会话刷新 GATES/SELF_AUDIT（本任务禁止改）。
5. 未 commit（按限制）。

## 设计偏差/取舍

- 蓝图写 `OrderParser.Parse(JsonObject) -> Result<OrderView>`，任务明确「Parse JsonObject → OrderView，缺失/非法抛可定位错误」：实现为 `Parse` 直接返回 `OrderView` 并抛 `OrderParseException`（带 `Path`/Message），同时提供 `OrderParser.TryParse(JsonObject, out OrderView?, out OrderParseError?)` 作为非异常 Result 形态。
- `OrderView`/`OrderDetailView` 在蓝图最小字段外扩展了 typed 子记录与路径/时间/digest/LastError 字段（页面与 VM 需要的只读信息），全部为 record，不引入 XAML/JsonObject 类型。
- 为把 OrdersPage 压到 ≤150 行并保住 V6-06/V6-07 行为，额外新增 Core 侧 `OrdersGoalPanelViewModel`/`OrdersAddressViewModel`/`OrdersPageQueries`（工作区内页面的逻辑辅助 VM），保留原中文提示文本；页面控件事件签名不变。
- 列表服务新增 `ListOrders()` 复用旧 `List()`（旧 `ProductionOrderSummary`/`ProductionOrderList` 暂留兼容其他调用者），没有删除旧公共 API。
- 未修改 XAML、未改 baseline、未改 conftest。
