# SUBAGENT-SETPARAMS-SESSION-REPORT（setparams-cas + session-conflict-ui）

- 日期：2026-12-27
- tree：`tree-fab59704479f3feb`
- tasks：`setparams-cas`、`session-conflict-ui`
- HEAD：`adcf6ec06`（未 commit；未改 GATES / SELF_AUDIT / conftest）

## 做了什么

### A. C# ProductionOrderService.SetParams 接入订单统一锁 + 读时版本 CAS

- 新增 C# `OrderFileLock`（`ProductionOrderService.cs:991`），按 Python `file_lock.FileLock` 的 `nf-file-lock/1` 协议写 `<orders>/<id>.lock`：
  - 锁文件 JSON：`format/lock_id/pid/host/acquired_at/lease_seconds/expires_at`；owner token `lock_id` 32 hex；lease 24h；
  - 与 Python 相同使用 `<lock>.guard` 短命 O_EXCL guard 串行读-判-改，guard 写 `pid/at/token`；
  - 同机 PID 存活检查（死 PID 即时回收；lease 过期回收；损坏锁 5s 宽限）与旧版 `{pid, at}` 锁兼容（活 pid 拒绝、死 pid 清理）；
  - 释放只在 guard 内、且 `lock_id` 仍属于自己时删除锁文件，绝不误删回收后新持有者的锁；
  - 拿不到锁（活锁或 guard 忙）返回 `NF-ORD-008`，`timeout=0`，零写。
- `SetParams(orderId, values, expectedRevision = null, expectedDigest = null)`（`:682`）现在先获取 `<id>.lock`，在锁内重新读最新文件、解析并校验 draft/schema，再走 core `order-edit` / `canonical` / 原子写；`expected_revision` 同时传给 core `order-edit`。
- 读时版本 CAS（`:748`）：锁内先比 `revision`，再比 core `order-check.canonical_digest`（同 revision 的内容版本）；不符 → `NF-ORD-004` exit 3，零写、不调用 `order-edit`。保留锁内的 `AtomicFile.WriteAllTextIfUnchanged` 作为非配合写者的第二道内容复核（不再是唯一保护）。
- `IOrdersService.SaveOrderParams` / `OrderParamSaveRequest`（`OrderServiceContracts.cs`）新增可选 `ExpectedRevision` / `ExpectedDigest`；`FakeOrdersService` 记录并透传；`OrderDetailViewModel.RequestSaveParams` 捕获 Load 时 `View.Revision` + `View.CanonicalDigest`，`ConfirmSaveParams` 传给服务（真实详情页 SaveParams 走此路径）。`ProductionOrderService.SaveOrderParams` 转发给 `SetParams`。
- 新增双语资源（`UxCode_ProdOrder_LockBusyMessage/Fix`、`RevisionMismatchMessage`、`CasMismatchMessage/Fix`），错误文案含 expected/actual 摘要或 revision，fix 要求重新加载后重改。
- 新增 C# 行为测试 `SetParamsCasTests.cs`：真实 core 下正确读时版本保存、旧摘要拒绝零写、旧 revision 拒绝零写、持锁时 `NF-ORD-008` 零写且不删他人锁、崩溃死 PID 锁回收、legacy 锁兼容、`SaveOrderParams` 透传旧摘要拒绝、`OrderDetailViewModel` 透传读时 version/digest；锁文件字段/token/host/pid/expires 与 guard 清理直接断言。

### B. WorkbenchPage.SaveSession 冲突显式提示 + 重新载入/保留本地选择

- 新增 `WorkbenchSessionConflictFlow`（`WorkbenchSessionStore.cs:174`）：`TrySave` 在 `WorkbenchSessionStore.Save` 返回 false 时记 `HasConflict` + 最新 `PendingLocal`，不自动写盘；冲突期间后续 `TrySave` 只更新本地快照、不再产生重复冲突日志。
- `Reload()` 走 store `Load()` 刷新基线并丢弃本地快照；`KeepLocal()` 仅在存在待决冲突时，先 `Load()` 取当前磁盘基线，再以本地快照走正常 CAS `Save` 显式覆盖（期间又被别窗改动则仍返回 false，继续冲突提示）；无冲突时 `KeepLocal()` 返回 false，不做盲写。
- `WorkbenchPage.xaml.cs` 的 `SaveSession` 不再忽略返回值：`SessionFlow.TrySave(session)` 为 false 时设置状态文案并 `await` 显式 `ContentDialog`（实现在 `WorkbenchPage.Ade.cs:241`）：
  - Title = “另一窗口已修改工作台会话”（资源 `UxCode_Workbench_SessionConflictTitle`）；
  - Primary「重新载入」→ `RestoreSession()`（重新 `Load()` 对方会话、清空并恢复本地回滚栈/选中文档）；
  - Secondary「保留本地」→ `SessionFlow.KeepLocal()` 才覆盖，成功后状态提示；
  - Close「取消」→ 不写盘、保留待决冲突，下次保存/导航回来再次提示；
  - 同一时间只显示一个冲突对话框，异常经 `App.ReportUiException` 记录且冲突保留待重试。
- `RestoreSession` 迁到 `WorkbenchPage.Ade.cs:227`（仍在部分类内），重新载入时先 `_adeHistory.Clear()`，避免把本地旧回滚栈叠加到对方会话上。
- 新增 9 个双语 `UxCode_Workbench_SessionConflict*` 资源（Title/Content/Reload/KeepLocal/Cancel/Pending/Reloaded/LocalKept/Retry）；中文 Title/Pending 明确“另一窗口已修改”，按钮明确“重新载入”/“保留本地”。
- 新增 C# 行为测试 `SessionConflictFlowTests.cs`：两 store 共享 Home 时冲突 false 且文件字节不变、冲突期间本地快照更新仍零写、Reload 采用磁盘版本并刷新基线、KeepLocal 仅显式覆盖且之后别窗不能再静默覆盖、无冲突 KeepLocal false、冲突日志存在。
- 新增 Python 静态门 `app/tests/test_windows_setparams_session_conflict.py`（5 项）：SetParams 锁/CAS 接线、C# 锁协议字段与 Python `nf-file-lock/1` 对齐、IOrdersService/Detail VM 透传读时版本、页面不再吞 Save 返回值且存在对话框两分支、双语资源键/占位符/“另一窗口已修改”“重新载入”“保留本地”文案。

## 验证证据

- **MSBuild**：`MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` → exit 0；生成 `NFStudio.CoreClient.dll` / `NFStudio.App.Core.dll` / `NFStudio.App.dll`。
  - 首次运行因并行构建进程占用 `NFStudio.CoreClient.dll`（CS2012）失败；等待后重试成功，非代码错误。
- **Core tests**：`$env:NF_CORE_DLL=<repo>/app/core/target/release/nf_app_core.dll; dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -nologo` → exit 0，输出 `PASS: ...`；包含新增 `SetParamsCasTests`、`SessionConflictFlowTests`（均经 `Program.cs` 注册，检查失败会列入 FAIL）。
- **新增静态测试**：`python -m pytest app/tests/test_windows_setparams_session_conflict.py -q` → `5 passed`。
- **Windows README 静态门**（xaml_wellformed / quality_ratchet / v6_pages / i18n_resources / internal_quality_ratchet / ops_registered / doc_numbers / docs_stats / risk_ledger / csharp_coverage / nuget_governance）→ `62 passed`。
- **相关 Workbench/i18n/无障碍门**（workbench_typed_view / ux_i18n / i18n_lint / a04_blocks1_split / ux_save_shortcuts / ux_a11y / ux_a11y_global / ux_design_gates）→ `83 passed`。
- **内部质量棘轮**：`python scripts/windows_internal_quality_ratchet.py --check` → `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`。
- **GATES freshness**：未刷新（任务禁止改 GATES/SELF_AUDIT）。`pytest app/tests/test_windows_gates_freshness.py -q` → `1 failed, 3 passed`，失败项为 evidence `state=stale`（dirty gate inputs/HEAD 与 receipt 不同；包含并行会话改动与 perf 文件）；按任务边界不由本子任务解决。

## 残留 / 边界 / 设计说明

- 未做真实桌面 UIA 点击验证会话冲突对话框（本环境以 WinUI 编译通过 + Core 行为测试 + 静态门取证）；对话框可见性/交互未声称已做 UI 冒烟。
- `OrderParamPanelViewModel.Save`（`OrderDetailPanelsViewModel.cs` 内旧辅助入口，生产详情页已改走 `OrderDetailViewModel`）仍调用无版本参数的 `SaveOrderParams`；因公共接口的期望版本参数为可选（与 CLI `--if-match-digest` 可选一致），未传版本的直接调用仍可写。生产页 SaveParams 经 Detail VM 已携带读时 version/digest。
- 本轮 C# 锁只接入 `SetParams`（以及其 `SaveOrderParams` 入口）；C# 其它订单写路径不在本任务范围，仍由各自逻辑负责。
- 为不改 i18n-lint 的 `source_files_scanned` 基线，没有新增 `app/windows/src/**/*.cs` 源文件：`OrderFileLock` 追加到既有 `ProductionOrderService.cs`，`WorkbenchSessionConflictFlow` 追加到既有 `WorkbenchSessionStore.cs`，页面冲突对话框/恢复方法放到既有 `WorkbenchPage.Ade.cs` partial，主 `WorkbenchPage.xaml.cs` 只做 `TrySave`/提示接线（行数 1548 ≤ 1600 棘轮）。
- 未 commit；工作区还包含其它并行子任务的文件（perf、contracts tests 等），未纳入本报告、未改动。

## 改动文件（本任务）

- `app/windows/src/NFStudio.App.Core/ProductionOrderService.cs`
- `app/windows/src/NFStudio.App.Core/WorkbenchSessionStore.cs`
- `app/windows/src/NFStudio.App.Core/Domain/Orders/OrderServiceContracts.cs`
- `app/windows/src/NFStudio.App.Core/Domain/Orders/FakeOrdersService.cs`
- `app/windows/src/NFStudio.App.Core/Domain/Orders/OrderDetailViewModel.cs`
- `app/windows/src/NFStudio.App/Pages/WorkbenchPage.xaml.cs`
- `app/windows/src/NFStudio.App/Pages/WorkbenchPage.Ade.cs`
- `app/windows/src/NFStudio.App/Strings/zh-CN/Resources.resw`
- `app/windows/src/NFStudio.App/Strings/en-US/Resources.resw`
- `app/windows/tests/NFStudio.App.Core.Tests/Program.cs`（仅追加两项测试注册）
- `app/windows/tests/NFStudio.App.Core.Tests/SetParamsCasTests.cs`（新增）
- `app/windows/tests/NFStudio.App.Core.Tests/SessionConflictFlowTests.cs`（新增）
- `app/tests/test_windows_setparams_session_conflict.py`（新增静态门）
