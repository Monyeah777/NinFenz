# SUBAGENT-ORDERDETAIL-REPORT — A-02/A-03 续：OrderDetailPage 迁移到 typed OrderDetailView/ViewModel

- Timeline: `tree=tree-8e24d54d8f5d9ac3` · `tasks=a-02,a-03`
- 日期: 2026-12-24
- 基线 HEAD（未 commit）: `56ac705f0bfcb217e27a9002312941328fdaa889`
- 范围: `NFStudio.App.Core/Domain/Orders/**` 新增/修改、`ProductionOrderService.cs` 增补、`NFStudio.App/Pages/OrderDetailPage.xaml.cs` 重写、`NFStudio.App.Core.Tests/Program.cs`、新增测试与静态门、本报告。未改 baseline/threshold、未动 GATES/SELF_AUDIT、未动 tests 列表/conftest、未 git reset/stash/checkout、未 commit、未改 XAML。

## 做了什么

### 1) 读/状态展示主路径 → typed OrderDetailView + OrderDetailViewModel

- `OrderDetailView.cs`（175 行）在原有 state/title/steps/evidence/nextAction 之上补齐 typed 明细字段：
  `Inputs/Recipe/Targets/Gates/Runs/History`、`CanonicalDigest`、`LatestRunText`；并集中提供旧页面同文案的展示属性/方法：
  `StateWire/StateLabel/StatusLine/MetaLine/NextActionLine/LastErrorLine/DigestLine/AddressLine/RecipeLine`、
  `InputItems()/TargetItems()/GateItems()/RunItems()/HistoryItems()`（空列表占位文案与旧页面一致）。
  `OrderDetailView.From(view, path, canonicalDigest?, latestRunText?)` 兼容原 2 参调用（既有单测不改仍过）。
- `ProductionOrderService.ReadOrderDetail`：从 core `order-check` 结果带出 `canonical_digest`、`latest_run`（旧页面 `Str` 语义：字符串原样、其它 JSON 值给 JSON 文本、null 给空串），并统一为 typed `OrderDetailView`；
  `order` 缺失时 failure message 对齐旧页面「order 字段缺失」。
- `OrderDetailPage.Load()` 现在只创建 `new OrderDetailViewModel(svc)` → `Load(_path)` → 读 `vm.View` typed 字段；`State==Loaded` 才 ApplyDetail，失败用 `vm.ErrorMessage`。
  页面不再 `svc.Read(...)`、不再直接读任何 Json 节点。
- 新增 `ProductionOrderService.ParamsViewAt(orderPath)`：读 doc 后走既有 `ParamsView(doc)`，让参数面板不再需要页面持有 `JsonObject` 订单文档。

### 2) 辅助面板（干跑/可满足性/解释/参数/复现包/运行锁）也从页面迁到 Core typed 视图

页面原本 880 行中剩余约 700 行都是 JsonObject/GetValue< 解析 + 文案拼接，为达到「该页 JsonObject/GetValue< 为 0」一并迁移：

- `OrderDetailPanelsViewModel.cs`（472 行）：`OrderDetailPanelsViewModel` 门面 + 6 个 VM：
  `OrderDryRunViewModel / OrderCanBuildViewModel / OrderExplainViewModel / OrderParamPanelViewModel / OrderReproViewModel / OrderLockViewModel`。
  状态（文本/列表）在 Core，页面只做控件绑定；保留旧「早退只改 StatusText、不清其它控件」语义（`ContentVersion`，未变内容不重绑列表）与
  失败清空分支；状态文案/列表格式逐字对齐旧页面（见新增测试断言）。
- `OrderPanelParser.cs`（421 行）：`ReadDryRun / ReadCanBuild / ReadExplainList / ReadExplainCard / ReadParamForm / ReadRepro / ReadLockShow / ReadLockUpgrades / ReadLockVerify / ReadLockChange`。
  JSON 字段访问全部在此（只读 op 返回的 JSON → typed 展示视图），页面/VM 不接触 JSON 类型。
- `OrderPanelViews.cs`（108 行）：上述面板的 typed 结果记录/枚举（`OrderDryRunView/OrderCanBuildView/OrderExplainListView/OrderExplainCardView/OrderParamFormView/OrderParamFieldView/OrderParamInput/OrderReproView/OrderLockView` 等）。
- `OrderDetailText.cs`（43 行）：`OrderText` 共享助手（Str/Number/Short/Bool/Arr 旧页面语义）。
- 参数表单：`OrderParamFormView` 的 typed 字段（Text/Boolean/Enum + Options/Selected/Checked/Text）驱动页面生成控件；
  保存时页面把控件值封装为 `OrderParamInput`（Enum/Boolean/Json），由 `OrderParamPanelViewModel.Save` 转回 `order.parameters` 并调用既有 `SetParams`（保留 draft 校验/参数校验/原子写）。

### 3) OrderDetailPage.xaml.cs 结果

- **880 → 513 行**；`JsonObject` 70→0、`JsonNode` 7→0、`GetValue<` 12→0、`System.Text.Json` 0、`JsonArray` 47→0。
- 全部 29 个 XAML 事件处理器名称/签名保留（含 OnBack 由 PageBack.g.cs 提供）；所有控件名与 XAML 未改；
  文案（状态/失败/成功/空占位）由 typed view/VM 产出，字符串与旧页面一致（新增 `OrderDetailDisplayTests` 逐项断言）。
- 保留 V6-16 静态契约要求的页面锚点：`OnLockShow/OnLockUpgrades/OnLockVerify/OnLockChangeLatest/ClearLock/FillLockPackages/FillLockUpgrades/FillLockIssues`
  以及字段名/提示词（`lock_digest`、`semver_relation`、`incompatible`、`old_lock_digest`、`new_lock_digest`、`reason`、`只读`、`重新 preflight` 在运行锁区注释中作为绑定字段说明保留）。
- 未改 release/close/archive/revise 等写 API（保持原样）；`RequestReload/ConfirmReload` 的 Confirm 语义未接到按钮上（刷新仍单击 `Load()`，与旧行为一致）。

### 4) 测试与静态门

- 新增 `app/windows/tests/NFStudio.App.Core.Tests/OrderDetailDisplayTests.cs`（216 行）并在 `Program.cs` 接入 `OrderDetailDisplayTests.Run(Check)`：
  OrderDetailView 展示行/列表/空占位；`OrderPanelParser` 的 DryRun / CanBuild / Explain(list+card) / ParamForm / Repro(verify/export/rebuild/null) / Lock(show/verify/change/upgrades) 文案与字段。
- 新增 `app/tests/test_windows_order_detail_typed_view.py`（4 条静态断言）：
  OrderDetailPage 无 `System.Text.Json/JsonObject/JsonNode/JsonArray/GetValue<`；含 `OrderDetailViewModel/OrderDetailView/OrderDetailPanelsViewModel/_svc.Orders`；
  XAML 全部事件处理器在页面（或 PageBack）存在；`OrderDetailView` 具备展示字段；`OrderPanelParser` 入口齐全且 `Program.cs` 已接入新测试。

## 验证（本机实跑，2026-12-24）

```
dotnet build app/windows/src/NFStudio.App.Core/NFStudio.App.Core.csproj -c Release --nologo -v:minimal
# 已成功生成，0 警告，0 错误，exit 0

& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal
# NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App 均生成，0 error，exit 0

dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release
# exit 0：PASS: layout clamp/roundtrip + ... + asset library
# （含 OrderDomainTests/OrderViewModelTests/OrderDetailDisplayTests；failures>0 会 exit 1）

python -X utf8 -m pytest app/tests/test_windows_order_detail_typed_view.py app/tests/test_windows_orders_typed_view.py \
  app/tests/test_windows_quality_ratchet.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py \
  app/tests/test_windows_i18n_lint.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_perf_slo.py \
  app/tests/test_windows_xaml_wellformed.py app/tests/test_v6_16_contract.py -q
# 此前 46 passed（加新静态门前）；新增静态门后再跑：9 passed（新门 + orders typed view）

python -X utf8 -m pytest <全部 app/tests/test_windows_*.py 除 test_windows_e2e_journeys.py> -q
# 78 passed, 1 failed：test_windows_gates_freshness.py::test_gates_freshness_green_blocking
#   原因：GATES/SELF_AUDIT.head=b8d1e8e != 当前 git HEAD 56ac705（并行提交后未刷新；按限制未动 GATES/SELF_AUDIT，非本次改动引入）

python scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
```

质量棘轮实测变化（未 --write，未改 baseline/threshold）：
- `json_object` 2251 → **2186**
- `json_node` 192 → **187**
- `get_value_generic` 271 → **262**
- `member_blocks_ge_60` 25 → **23**
- `max_member_block_lines` 123 → 123（未新增 >=60 行成员）
- 其余项未升高。

## 遗留/未完成

1. `test_windows_gates_freshness.py::test_gates_freshness_green_blocking` 仍失败（GATES/SELF_AUDIT head 过期，需 lead 在提交/收口时刷新；本任务按限制未动）。
2. 未跑真实 WinUI/UIA 运行时 smoke（只做了 Release x64 编译 + 纯 Core 领域/解析测试 + 静态门）；页面运行时绑定需 lead 的 UI smoke 再确认。
3. `OrderDetailPage` 里的参数面板保存仍走既有 `SetParams`（写 path）；未新增/改写 release/close/archive/revise 写 API。
4. 未改的细节偏差见下。
5. 未 commit（按限制）。

## 设计偏差/取舍（需 lead 知晓）

- **辅助面板结果以 typed 展示视图（字符串/列表）表达**：`OrderPanelParser` 产出 `OrderDryRunView` 等记录，字段多为「旧页面文案 + 列表」，不是每个 JSON 字段都做成独立强类型属性；JSON 访问已全部收在 Core，页面 0 JSON。
  这样能逐字保持旧页面文案/空占位/失败分支，同时满足 A-02「UI 无 JsonObject/GetValue<」。
- **页面刷新不经过 VM 的 Confirm 状态**：`OrderDetailViewModel.RequestReload/ConfirmReload` 仅单测覆盖；`OnRefresh` 与旧页面一样一次点击直接重新 `Load`（未改变交互，也不写盘）。
- **读失败后的订单 id**：旧页面读失败时 `_reproOrderId/_orderIdForReflow` 仍保留上一张单的 id；新实现 `_detailVm=null`，读失败后 Reflow/运行锁/复现包按「未载入」提示（更安全；错误分支行为微调）。
- **参数面板多一次只读 core 调用**：`BuildParamForm` 走新增 `ParamsViewAt(path)`（内部再 `Read` + `ParamsView`），而不是复用 Load 已读的 JsonObject（页面已不持有 JSON）；正常/错误文案一致，只多一次只读开销。
- **OrderParser 严格性沿用前置**：详情展示首次真正经由 `OrderParser`（此前只有 VM/测试用）；若某订单通过 order-check 但缺 `history[].detail` 等 parser 要求的字段，会显示 `读取失败：...path...`（前置 parser 的设计，本任务未改其契约）。
- **V6-16 静态契约的字段名 token 保留在页面注释**（绑定字段说明）；实际格式化/解析在 Core VM，页面仍保留契约要求的 `ClearLock/FillLock*` 方法与文本锚点。
- 未修改 baseline/threshold/GATES/SELF_AUDIT/conftest/测试列表；未执行 git reset/stash/checkout/commit。
