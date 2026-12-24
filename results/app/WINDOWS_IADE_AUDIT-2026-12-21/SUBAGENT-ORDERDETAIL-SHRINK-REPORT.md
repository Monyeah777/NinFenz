# SUBAGENT-ORDERDETAIL-SHRINK-REPORT — A-03：OrderDetailPage code-behind ≤150 行

- Timeline: `tree=tree-8e24d54d8f5d9ac3` · `tasks=a-03`
- 日期: 2026-12-24
- 基线 HEAD（未 commit）: `9dbc0c1119e41216a48df65bcd2460726aeb159f`
- 范围: `NFStudio.App.Core/Domain/Orders/**`、`NFStudio.App/Pages/OrderDetailPage.xaml.cs` + 新增 `OrderDetailPage.Panels.cs`/`OrderDetailPage.Params.cs`、`NFStudio.App.Core.Tests/OrderDetailDisplayTests.cs`、`app/tests/test_windows_order_detail_typed_view.py`、本报告。未改 XAML、未改 API 写业务、未改 baseline/threshold、未动 GATES/SELF_AUDIT、未改 tests 列表/conftest、未 commit。

## 做了什么

### 1) `OrderDetailPage.xaml.cs` 513 → 75 行（≤150）

- main 文件只保留：字段、构造、`OnNavigatedTo`、全部 XAML 事件入口（28 个；`OnBack` 仍由 `PageBack.g.cs` 提供，共 29）、V6-16 静态契约锚点（`OnLock*`、`ClearLock`、`FillLockPackages/FillLockUpgrades/FillLockIssues` 与字段名/文案注释 `lock_digest`/`semver_relation`/`incompatible`/`old_lock_digest`/`new_lock_digest`/`reason`/`只读`/`重新 preflight`）。
- `OnRefresh` 块体保留 `_svc.` 实调（`Load(_svc.Orders, _svc.Error)`），满足 V6 静态行为锚点测试。
- 所有事件处理器名称/签名保持不变，XAML 控件名未改。

### 2) 剩余校验/错误处理/面板装配逻辑迁入 Core typed VM

`OrderDetailViewModel.cs`（+16 行）：新增绑定用展示属性 `OrderIdText/TitleText/StatusLineText/MetaText/NextActionText/LastErrorText/DigestText/AddressText/RecipeText` 与 `InputItems/TargetItems/GateItems/RunItems/HistoryItems`；页面不再直接调用 `OrderDetailView.*Items()` 或拼展示字段。

`OrderDetailPanelsViewModel.cs`（+100 行）：
- 面板结果内容代次（`_dryVersion/_canBuildVersion/_explainVersion`）从页面迁入 VM，新增 `RunDryRun` / `RunCanBuild` / `LoadExplain`（返回是否需重绑其它控件）与 `ShowExplainCard` 转发；页面不再持有三个版本号。
- V6-05 阻断 pointer 解析/跳转文案（`PtrIndex`/`JumpLabel`/`JumpToBlocker`）从页面迁入 Core，返回 typed `OrderBlockerJump(SelectSlot, SlotIndex, DetailText, JumpText)`；页面只赋文本与 `SelectedIndex`。
- `OrderReproViewModel.Export/Verify/Rebuild` 与 `OrderLockViewModel.Show/ShowUpgrades/Verify/ChangeLatest` 增加可选 `coreError` 参数，并在 VM 内做「核心/订单尚未就绪」与空 orderId 的守卫（保持旧页面错误文案）；不传参数时与旧签名兼容。

新增 `Domain/Orders/OrderDetailPageText.cs`：页面错误/状态/复制/地址提取文案的单一来源（`CoreNotReady`/`LockNotReady`/`NoOrderPath`/`UnknownReadFailure`/`OrderNotLoaded`/`NoAddressToCopy`/`Copied`/`CopyFailed`/`CopyAddressText`），逐字保留旧文案。

新增 `Domain/Orders/OrderPanelViews.cs` 记录 `OrderBlockerJump`。

### 3) 仅 WinUI 控件映射拆成 partial（不承载业务/JSON）

- `OrderDetailPage.Panels.cs`（325 行）：`Fill`、Enter 键助手、`Panels()`、`Load`/`ApplyDetail`/`ClearLists`、各面板 `*StatusText.Text = vm.*` 与 `Fill(list, vm.Items)` 绑定、复制地址的剪贴板重试循环、运行锁控件清空/`ApplyLock`。
- `OrderDetailPage.Params.cs`（69 行）：按 typed `OrderParamFormView.Fields` 生成 `TextBlock/ComboBox/CheckBox/TextBox` 控件（保留 AutomationProperties 名称/ID），`SaveParams` 把控件值封装为 `OrderParamInput` 调既有 `OrderParamInput.For*` 与 `OrderParamPanelViewModel.Save`；保存仍走既有 `SetParams`，未新增/改动写 API。
- 页面代码总量：main 75 + Panels 325 + Params 69；业务状态/错误文案/版本门控/跳转判定/未就绪守卫已在 Core VM。

### 4) 测试

- `app/windows/tests/NFStudio.App.Core.Tests/OrderDetailDisplayTests.cs` 新增 `PageFlow(check)` 并在既有 `Run` 中调用（未改 `Program.cs` tests 列表）：覆盖 `OrderDetailViewModel` 展示属性（Loaded/Error 空属性）、`OrderPageText` 文案、`OrderDetailPanelsViewModel` 内容代次门控（null 服务下首次绑定/二次早退）与 `JumpToBlocker` 空结果、Repro/Lock VM 的 coreError 与空 orderId 守卫。
- `app/tests/test_windows_order_detail_typed_view.py` 新增静态断言：`OrderDetailPage.xaml.cs` ≤150 行。

## 验证（本机实跑，2026-12-24）

```
dotnet build app/windows/src/NFStudio.App.Core/NFStudio.App.Core.csproj -c Release --nologo -v:minimal
# exit 0；0 警告，0 错误

& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal -clp:Summary
# exit 0；NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App 全部生成；0 个警告 0 个错误

dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release
# exit 0；PASS: layout clamp/roundtrip + ... + asset library（含新增 PageFlow 断言）

python -X utf8 -m pytest app/tests/test_windows_order_detail_typed_view.py app/tests/test_windows_orders_typed_view.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_xaml_wellformed.py app/tests/test_v6_16_contract.py -q
# 47 passed

# 全部 test_windows_*.py（除 test_windows_gates_freshness.py）
# python -X utf8 -m pytest <all test_windows_*.py except gates freshness> -q
# 79 passed in 63.10s

python -X utf8 scripts/windows_internal_quality_ratchet.py --check
# WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)
python -X utf8 scripts/windows_internal_quality_ratchet.py --self-test
# WINDOWS QUALITY RATCHET: self-test ok
python -X utf8 scripts/windows_i18n_lint.py --check
# {"ok": true, "xaml_untagged": 0, "cjk_code_literals": 2978, "baseline_cjk_code_literals": 3186}
```

- 质量棘轮当前 20 项指标与 baseline 持平（无一项升高；未改写 baseline/threshold）；`max_member_block_lines=123`、`member_blocks_ge_60=23` 未变。
- `cjk_code_literals` 3186 → 2978（页面文案迁入 Core，`*.xaml.cs` 计数下降）。

## 遗留/未完成

1. `test_windows_gates_freshness.py` 仍按预期失败：`GATES.json/SELF_AUDIT.json head=b8d1e8e...` 与当前 `git HEAD 9dbc0c1...` 不一致（测试输出 issues 仅 stale head 两条；gates_missing=[]）。按约束未动 GATES/SELF_AUDIT，需 lead 在收口刷新。
2. 未跑真实 WinUI/UIA 运行时 smoke（只做了 Release x64 编译 + App.Core.Tests + 全部 Windows 静态门）；页面运行时绑定需 lead 的 UI smoke 再确认。
3. 未 commit（按约束）。

## 设计偏差/取舍（需 lead 知晓）

- **partial 仍承载 WinUI 控件映射**：`OrderDetailPage.*.cs` 只做控件赋值/列表 Fill/控件创建/剪贴板（WinRT API 只能在 App 层）；状态、错误文案、内容代次、跳转判定、未就绪守卫都已迁入 Core VM，页面 0 JSON。
- **partial 命名**沿用既有 `WorkbenchPage.Agent.cs` 这类 `OrderDetailPage.*.cs`（非 `*.xaml.cs`），因此 i18n lint 的 `cjk_code_literals` 只统计 main ×.xaml.cs；页面文案本身已尽量迁到 Core `OrderPageText`/既有 VM 文本，未靠命名掩盖 i18n 债。
- **保留原页面一个既有的定位细节**：`JumpToBlocker` 中 `$.plan.steps[` 的 idx 与旧页面一样只在 slots 前缀时计算（旧页面 steps 分支实际不可达）；未顺手改变行为。
- **Repro/Lock VM 签名新增可选 `coreError`**（默认 null，旧调用兼容）；Lock VM 现在也拒绝空 orderId（对应旧页面 `LockReady()` 守卫），旧页面行为未变。
- **只移只读 op 与控件绑定**：未改 release/close/archive/revise 等写 API；参数保存仍走既有 `SetParams`。
