# Windows IADE 底层可信度整改 · error-concurrency 子代理报告（2026-12-27）

- tree：`tree-1f64f5597aee964a`；task：`error-concurrency`；HEAD：`52382eb2f`（未 commit）。
- 范围：`async void` 异常兜底、ProcessRunner 多窗口所有权、SR-12 PackInstaller TOCTOU、SR-20 启动取消/重试堆积、SR-24 半吞失败仍报成功。
- 约束遵守：未改 `app/results/GATES.json` / `SELF_AUDIT.json` / `conftest.py` / `results/.../risk.json`；未执行 commit/stash/reset；他人未提交改动保留。
- 并行协作：`transaction-boundary-hardening` 询问过的 `AtomicFile.cs` / `HomePaths.cs` / `order_cmd.py` / `WorkbenchSessionStore.cs` 我未改。

## 结果总览

| 项 | 结果 | 关键改动 |
|---|---|---|
| async void 兜底 | 已落地（静态结构 gate + 行为路径补齐） | 49 个显式 async void 全部 await 位于会 `ReportUiException` 的 try 内；2 个 async lambda 同步兜底；旧“全局计数 guarded>=handlers”弱测试替换为按方法体的结构扫描 |
| 多窗口进程所有权 | 已落地（ProcessScope 生命周期 + 双窗/竞态真实子进程测试） | `ProcessScope`（每窗）、`ProcessRunner(..., owner)`、MainWindow 每窗 ServiceGraph scope、Closed 只 Close 本窗；最后窗口才全局 KillAll 兜底 |
| SR-12 PackInstaller | 已消除 source TOCTOU（带残余说明） | copy→对 staging 快照 `pack-verify`→`Directory.Move` 原子落位；本地 id 形状防御；拒绝 reparse point；失败清理 |
| SR-20 启动超时/等待 | 已显著收口（native 加载仍不可中途抢占） | 同步 Ensure 不再等 Gate/不再抢跑；超时取消后重试用 Task 续体排在旧加载收尾后（不新起等锁线程）；单飞 Attempt 计数可测 |
| SR-24 半吞失败 | 重点 Workbench 写入路径已改为显式错误（不再报成功） | 模块运行快照 / last-asset manifest / 搜索历史 写/删失败 → false+error，页面显示错误并 return，不再写成功状态 |

## 1) async void 异常兜底

- 结构审计（Python brace 匹配）：49 个 `async void`，修前 3 个 await 不在 reporting try 内；修后 0 个 issue。
  - `Pages/TaskCenterPage.xaml.cs` `OnRun`：catch 内补 `App.ReportUiException(ex, "OnRun")`。
  - `Pages/WorkbenchPage.Assemble.cs` `OnResumeCheckpoint`：catch 内补 `App.ReportUiException(ex, "OnResumeCheckpoint")`。
  - `Pages/WorkbenchPage.xaml.cs` `OnDocTitleTapped`：try/catch 包住 await → `ReportUiException`。
  - `MainWindow.xaml.cs` 两个 retry 的 `async (_, _) =>` lambda（重试按钮 / retry timer）补 try/catch → `ReportUiException`（phase `OnRetryClick` / `OnRetryTimer`）。
- 测试：`app/tests/test_windows_quality_ratchet.py` 的 `test_async_void_handlers_are_guarded` 改为逐方法体结构校验（每个 await 必须位于 catch 链含 `ReportUiException` 的 try 内）；新增 `test_async_void_lambdas_are_guarded`。反例自测：裸 `await`、只有赋值 catch 不报告的 try 均被判失败。
- 残余：WinUI 运行态未在本机跑 UI 冒烟；这是静态结构 gate + 编译验证。全局 UnhandledException 兜底仍在，作为最后一道防线。

## 2) ProcessRunner 多窗口所有权

文件：`app/windows/src/NFStudio.App.Core/ProcessRunner.cs`
- 新增 `ProcessScope`：独立 Gate + live 集合；`TryAdd` 在 Close 后拒绝（迟到启动立即 KillTree 并抛 OperationCanceledException，不泄漏）；`Close()` 标记关闭并只杀本 scope 进程；`KillLive()` 只杀不关闭；杀进程不再在 Kill 侧 Dispose（由 RunAsync 的 using 拥有，避免并发 Dispose 打架）。
- `ProcessRegistry`：保留全局兜底 scope + 跟踪全部 scope；`KillAll()` 只在最后窗口关闭时调用并关闭所有已登记 scope；兼容既有 `Count/Add/Remove`。
- `ProcessRunner.RunAsync/Run(... , ProcessScope? owner = null)`；默认 global；超时/取消行为不变。
- `ComboWorkbenchService` / `DomainPackWizardService`：构造参数 `ProcessScope? owner = null`，Run 传 owner。
- `ServiceGraph.ForWindow(ProcessScope)`：每窗轻量图，共享静态 catalog，只把会起进程的两个服务绑定本窗 scope；`ServiceGraph.Current`（全局默认）不变。
- `MainWindow`：每窗 `ProcessScope`；`_svc = ServiceGraph.ForWindow(_processScope)`，MainWindow 所有导航（ActionHistory/Help/Navigation/xaml.cs 共 81 处 `ServiceGraph.Current`）改走本窗 `_svc`。
- `App.xaml.cs` Closed：`if (window is MainWindow closedMain) closedMain.OwnedProcesses.Close();`，随后 `Windows.Count == 0` 时才 `ProcessRegistry.KillAll()` 兜底。
- 测试（`ProcessRunnerTests.cs`，真实 python 子进程）：双 scope 各起一个 sleep，关 A 只杀 A、A task 完成且 exit!=0、B 仍运行且 B scope 仍持有；closed scope 再 Run 被拒；6 个并发起步与 Close 竞态后全部 settle、scope 清空、无“活成功”。
- 残余：WinUI 双窗关闭的端到端未跑（无 UI 运行）；所有权覆盖当前所有 MainWindow 导航路径；其它页面若用 `ServiceGraph.Current` 导航到未来会起进程的新页面需改用 `ForWindow`。最后窗口的 `KillAll` 会兜底关闭所有 scope（含未关窗口的 scope，仅在 Windows.Count==0 时发生）。

## 3) SR-12 PackInstaller TOCTOU

文件：`app/windows/src/NFStudio.App.Core/PackInstaller.cs`
- 旧：verify(source) → CopyDirectory(source) → Move（源在 verify 后被改则装进未经验证内容）。
- 新：解析并本地校验 id（`^[a-z][a-z0-9-]{1,63}$`，路径拼装前）→ 建唯一 staging `.nf-pack-install-<guid>` → 复制源为 staging 快照 → **对 staging 调 core `pack-verify`** → 校验 staging 内 manifest id 与已校验 id 一致 → `Directory.Move(tmp, target)` 原子改名（不覆盖）。
- 复制改为自行遍历：拒绝 reparse point（符号链接/junction），不跟随；普通文件 `File.Copy(..., false)`。
- 失败清理 staging；verify 失败直接返回原 CoreResponse；并发安装 `Directory.Move` 只有一个赢家，输家检测 target 已存在返回 NF-E-003。
- 测试（新 `PackInstallerTests.cs`，`CoreClient.CreateForTest`）：① fake core verify 期间修改源 data.txt，断言 verify 的 root 是 staging 且安装目标仍是 original 内容（旧流程会装 mutated）；② verify failure → 返回错误、无 target、无 staging 残留；③ `../escape` id 零 core 调用、零逃逸写；④ 真实 NTFS junction → 被拒、未拷贝外部 secret.txt（环境无法建 junction 时跳过并打印）；⑤ 两个线程并发 Install 同 id → 恰一个成功、输家 NF-E-003、目标完整、无 staging 残留。
- 残余：staging 是 root 下 GUID 私有目录；同用户恶意进程若扫描 root 并精准在 verify 与 move 之间改动 staging 仍是同权限信任域内问题（OS ACL 级隔离未做）。源目录 TOCTOU 已消除。

## 4) SR-20 启动超时、同步 Ensure 与重试堆积

文件：`app/windows/src/NFStudio.App/AppServices.cs`
- `Ensure()`：不再用阻塞 `lock(Gate)`。若 `_ensureTask` 已由 EnsureAsync 接管（非 null）则只回报状态：在飞 → PublishLoading（catalog Error=`UxCode_PageState_LoadingMessage`，stage=loading）并立即 false；已失败 → false（保留真实错误）。否则 `Monitor.TryEnter(Gate, 0)`，拿不到 Gate 也立即 false+loading，绝不冻结 UI 线程。
- `EnsureAsync`：在飞且未取消直接复用；已取消/失败且 `_activeLoad` 仍在收尾 → `ChainAttemptLocked` 用 `ContinueWith(ExecuteSynchronously).Unwrap()` 等旧加载完成后才开新 attempt；若旧加载已完成 → `StartAttemptLocked`。取消后不再把 `_ensureTask` 置 null，所以每次重试都不会新起一个阻塞在线程池 Gate 上的线程。
- `CancelEnsure` 只 cancel CTS（不丢在飞引用）。
- 新增测试故障注入 `NFSTUDIO_FAULT_BLOCKING_CORE_MS`：模拟不可取消 native 加载（`ManualResetEventSlim.Wait`，持 Gate），用于回归“等锁线程堆积/同步 Ensure 冻结”。
- 新 `EnsureConcurrencyTests.cs`：起 1.5s blocking 后台加载后，`Ensure()` 返回 false 且 <500ms、stage 为 loading；CancelEnsure 后连续两次 EnsureAsync 返回同一 Task、attempts 仍 1；清 blocking 后旧加载收尾并恰好再起 1 个 attempt（attempts=2），重试以 missing core 的真实失败结束；此后同步 Ensure 仍快速 false 且不再起重复加载。
- 残余：`CoreClient.Load` 是 native 同步调用，无法中途抢占；取消在阶段边界生效（Load 前、Abi 后、Build 后）。同步 Ensure 在后台加载有结果前会返回 false（页面显示 loading 文案），页面不会自动重试刷新，需要用户再次操作或等全局 ready；这是为避免 UI 冻结的显式取舍。

## 5) SR-24 对失败输出明确错误、不 return 成功

文件：`app/windows/src/NFStudio.App.Core/Domain/Workbench/WorkbenchJsonBoundary.cs`（同 namespace 新增 `WorkbenchPersistence` 类，未新增 .cs 文件以免破坏 i18n source-file 基线 605）与 `Pages/WorkbenchPage.xaml.cs`
- `WorkbenchPersistence.TrySaveModuleRun / TryWriteLastAsset / TryWriteSearchHistory / TryDeleteSearchHistory`：内部 try/catch → `StartupDiag.WriteCrash(ex, phase)` + out error → false；成功才 true。
- `WorkbenchPage.OnAgentDrop`：模块运行回滚快照写失败 → `SetStatus(UxCode_Workbench_ModuleSaveFailed + err)` 并 return，不再继续显示“可回滚模块运行”的成功文案。
- `OnExportAssetDefault`：last-asset manifest 写失败 → `SetStatus(UxCode_Workbench_AssetExportFailed + err)` 并 return，不再显示“资产已导出”成功状态。
- 搜索历史：`PersistSearchHistory` 改返回 bool 并在失败时显示错误；`RememberSearch` 返回 bool，`OnSearch` 失败直接 return（不再继续搜索并覆盖错误状态）；`OnDeleteSearchHistory` 失败 return 不再报“已删除”；`OnClearSearchHistory` 删除失败显示错误不再报“已清空”；`LoadSearchHistory` catch 设置可见错误。
- 新 `WorkbenchPersistenceTests.cs`：成功路径真实写盘断言文件与内容；分别用“把 dataHome 指成文件”强制 `Directory.CreateDirectory`/写失败，断言四个 Try* 的失败分支返回 false+非空 error（不静默成功）。
- 残余：其它 `WriteCrash("swallowed")`（App 外观/日志杂项、HomePaths 维护、若干清理 best-effort 删除等）仍是记 crash 后继续；本轮只将“写失败后仍给成功状态”的 Workbench 持久化路径改为显式错误。SR-24 总体仍建议 accepted/部分修复（宽口径未清零）。

## 验证（最终）

| 命令 | 结果 |
|---|---|
| `dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release` | 通过（0 warnings/0 errors；最终因并行 agent 测试 exe 锁住默认输出，改用 `-p:OutputPath=D:\NinFenz\.ptc-tmp\ct-out\` 同样 0 warnings/0 errors） |
| `dotnet .ptc-tmp/ct-out/NFStudio.App.Core.Tests.dll` | exit 0，末行 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`（含 ProcessRunnerTests / PackInstallerTests / EnsureConcurrencyTests / WorkbenchPersistenceTests / SecurityRegressions 等全部） |
| MSBuild `app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -restore` | 通过（NFStudio.App.dll 生成） |
| `python -m pytest app/tests/test_windows_quality_ratchet.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_risk_ledger.py -q` | 26 passed |
| `python scripts/windows_internal_quality_ratchet.py --check` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)` |
| `python scripts/windows_i18n_lint.py --check` | ok（source_files_scanned 605 保持；无新增 CJK literal；新类合并到既有 .cs） |
| 结构审计脚本 `.ptc-tmp/error-concurrency-audit2.py` | `total 49 issues 0` |

说明：`dotnet run` 默认输出路径期间被其它并行 agent 的 `NFStudio.App.Core.Tests.exe` 锁住（MSB3021/3027），未杀他人进程；改用 `-p:OutputPath` 构建后直接 `dotnet <out>/NFStudio.App.Core.Tests.dll` 运行完整套件通过。

补记（收尾后）：transaction-boundary 报告 `test_windows_workbench_typed_view.py` 的 `WorkbenchJsonBoundary.ModuleRunJson(` 页内断言因 SR-24 下沉而失败；已把 `ModuleRunJson` / `SerializeSearchHistory` 加入该测试的 combined（pages+domain）haystack（同 `AdePatchCompact/AdePatchJson` 先例），`test_windows_workbench_typed_view.py` 9 passed。随后整体 quality pytest 出现 `null_forgiving 0->1` / `thread_sleep 0->1`，来源是并行 agent 正在改的 `app/windows/src/NFStudio.App.Core/WorkbenchSessionStore.cs:133,142`（非本任务文件，未动），已告知对方。

## 改动文件（仅本人改动）

- Core：`ProcessRunner.cs`、`PackInstaller.cs`、`ComboWorkbenchService.cs`、`DomainPackWizardService.cs`、`Domain/Workbench/WorkbenchJsonBoundary.cs`
- App：`AppServices.cs`、`ServiceGraph.cs`、`App.xaml.cs`、`MainWindow.xaml.cs`、`MainWindow.ActionHistory.cs`、`MainWindow.Help.cs`、`MainWindow.Navigation.cs`、`Pages/TaskCenterPage.xaml.cs`、`Pages/WorkbenchPage.xaml.cs`、`Pages/WorkbenchPage.Assemble.cs`
- 测试：`app/tests/test_windows_quality_ratchet.py`、`app/tests/test_windows_workbench_typed_view.py`（SR-24 下沉后 `ModuleRunJson` / `SerializeSearchHistory` 的调用在新 `WorkbenchPersistence`（Domain/Workbench）内，允许在 combined domain 文本中命中；其余断言不变）、`NFStudio.App.Core.Tests/ProcessRunnerTests.cs`、`Program.cs`（仅注册新 Run）、新增 `EnsureConcurrencyTests.cs` / `PackInstallerTests.cs` / `WorkbenchPersistenceTests.cs`
- 报告：本文件 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-ERROR-CONCURRENCY-REPORT.md`

## 建议台账变化（未由我改 risk.json）

- SR-12：建议 `fixed`（evidence：`PackInstaller.cs` 的 staged verify + atomic move；`PackInstallerTests.cs`）。残余注：同用户 staging 篡改需同权限写 root。
- SR-20：建议保持 accepted/部分修复，更新 evidence：`AppServices.cs` 的 TryEnter/PublishLoading/ChainAttemptLocked；`EnsureConcurrencyTests.cs`；残余 native Load 不可抢占、页面 loading 后需再操作。
- SR-24：建议保持 accepted/部分修复并追加 evidence：`WorkbenchPersistence` + `WorkbenchPersistenceTests.cs`；残余说明见上。
