# Windows IADE 安全整改续 · 子代理报告（2026-12-23）

任务：在 `app/windows/src/**`（C#）内最大化关闭 2026-12-21 审计剩余 SR finding。
约束：未改 `app/core/src/**`、未改 `REMEDIATION-2026-12-21.md`、未改任何 baseline/测试阈值；未用 git reset/stash/checkout；未用外网。

## 状态总览

| ID | 状态 | 一句话 |
|---|---|---|
| SR-05 | accepted（部分修复） | C# 回执：原子写+只读+key_fingerprint；核心验签仍只用当前本机私钥（app/core 范围） |
| SR-06 | accepted（部分修复） | Combo/DomainPack/Restore 的硬编码 confirm 已移除，改显式 confirmed；FFI capability/consent 层与其余 iade-* 写 op 仍开放 |
| SR-10 | accepted（部分修复） | Redact 规则补全并接入全部落盘日志/AI 错误；Allow 仍未作为执行面控制、Scan 仍只在 SecurityPage 手动 |
| SR-11 | fixed | C# 启动即收紧 iade/keys 目录 ACL；私钥先收紧再原子改名；不再吞 ACL 异常；公私钥不匹配拒绝加载 |
| SR-13 | fixed | SafeLog（先脱敏再追加+轮转）接入 crash/error 日志与 AI 错误正文 |
| SR-17 | accepted（部分修复） | Portable/Backup/Batch.replay 已移出 UI 线程；IadePage.Refresh/OrderDetail/Dataset 等仍同步 |
| SR-18 | fixed | CreateNew 原子锁、PID 复用防护（process_started_at）、fail-closed、锁冲突/预检失败可读窗口、--new-instance 真正可用（显式解锁并提示） |
| SR-19 | fixed | 回退数据根有 FallbackNotice 并进启动横幅；迁移排除 keys/logs/tmp/backups/lock 且原子复制；维护清理 restore-*、不再删用户备份 zip |
| SR-20 | accepted（部分修复） | 启动/重试共享同一在飞 EnsureAsync 任务（不再堆线程）；超时不取消在飞加载、UI 线程同步 Ensure 仍可能等锁 |
| SR-21 | fixed | 取消补 cancelled 结果/事件且台账标 cancelled；坏 jobs.json 隔离保留再 Upsert；manifest Sha 失败不丢整批 |
| SR-22 | accepted（部分修复） | 固定 .tmp 名全部消除（唯一临时名→原子 rename）；写回已原子；读写仍无版本/CAS 比较 |
| SR-24 | accepted（部分修复） | 裸 catch 计数 0（基线6，只降不升）；本次补 boot 标记/维护删除/Jobs 读取留痕；仍有 WriteCrash 后继续的半吞失败 |
| SR-25 | not-touched | S3 性能面；未确认 O(n²)，需 UI 异步化/虚拟化，风险与改动面大，本次不动 |

已修并回归的前序项 SR-01/02/03/04/07/08/09/16 本轮未回退；另顺带加强 SR-03（见文末）。

## 逐条证据

### SR-05 · accepted（部分修复）
- 理由：核心 `iade-receipt-verify` 用当前本机私钥派生公钥验签、回执无 key id/内嵌公钥，属于 `app/core/src/iade.rs`，本轮禁改。C# 侧可改的三项已改：原子写、只读属性、签发钥匙指纹标识。
- 证据：`NFStudio.App.Core/IadeReceiptService.cs:36-37` 写 `key_fingerprint`（不参与 7 字段签名文本，与核心 `receipt_signing_text` 兼容）；`:45` `AtomicFile.WriteAllText`；`:47` 落盘后 `FileAttributes.ReadOnly`。
- 回归：`SecurityRegressions.ReceiptAndSigning` 断言 `key_fingerprint` 64 位、只读属性、创建后 Verify 通过。
- 未做：C# `IadeReceiptService.Verify` 仍用本机当前公钥（`IadeReceiptService.cs:73` 附近，未改 `_signing.PublicKeyBase64()`）；跨钥历史回执验证需核心契约变更，留给父代理/后续。

### SR-06 · accepted（部分修复）
- 理由：桌面链路没有 capability grant / consent 入口是 `ffi.rs` + `ops/mod.rs` 结构问题（app/core 禁改）；C# 侧能做的「service 不写死 confirm」与页面显式确认已落地。
- 证据：`ComboWorkbenchService.cs:138-145,149-152,164-166,174-176,195-202` —— `Consent(confirmed,...)` 返回 `NF-E-CONSENT`，`New/Edit/Materialize/CreateOrder/CompatSave/CompatAck` 增加 `confirmed=false` 参数；`DomainPackWizardService.cs:167` `Install(id, confirmed=false)`；`IadeWorkspaceService.cs:138-141` `Restore(archive, confirmed=false)` 不再硬编码 true。
- 页面：`ComboWorkbenchPage.xaml:25` 新增 `ConfirmEditCheck`；`ComboWorkbenchPage.xaml.cs:168,182,338,354,496,546` 全部先查确认控件；`DomainPackWizardPage.xaml.cs:309` 传 `InstallConfirmCheck.IsChecked == true`；`IadePage.xaml.cs:345` 对话框确认后才 `Restore(file.Path,true)`。
- 回归：`SecurityRegressions.ConsentGates` 断言三个服务无 confirm 返回 `NF-E-CONSENT` 且不触盘。
- 未做（accepted）：`IadeWorkspaceService` 其余写 op（Import*/Repair/Annotate/UpdateBlock/Delete*/Claim*/CreateReceipt 等）仍在 C# 无统一确认闸；核心 iade-* op 自身不查 confirm。需在 FFI/ops 层加 consent 或做全量页面确认改造。

### SR-10 · accepted（部分修复）
- 理由：`Allow` 白名单仍未成为执行面控制，`Scan` 仍未接入入口；但“看起来有安全面”的脱敏已从演示函数升级为真实日志/错误面的统一防线，规则也补全。
- 证据：`SecurityService.cs:19,22-37`：`RedactText` 覆盖 PEM 私钥、URL 内嵌凭据、Bearer、独立 `sk-`、带引号 JSON 键（api_key/token/secret/password/authorization 等）、连接串 `Password/Pwd=`、email/phone；`Redact` 转发静态实现。
- 接入点：`StartupDiag.cs:57`（crash JSON message/stack 脱敏）、`App.xaml.cs:68,247`（workbench-crash.log 经 SafeLog）、`WorkbenchPage.xaml.cs:1000`（workbench-error.log）、`AiProvider.cs:86,97`（HTTP 错误响应体/异常消息）；`SafeLog.cs:11` 写前统一 `RedactText`。
- 回归：`SecurityRegressions.RedactionAndLogs`（6 项脱敏断言 + 轮转/脱敏日志断言）。
- 未做（accepted）：`Allow(...)` 仍仅 SecurityPage 展示（`SecurityPage.xaml.cs:25-31`）；`Scan` 仍只在 SecurityPage 手动按钮。执行面控制需能力层同意闸（SR-06 同源）。

### SR-11 · fixed
- 证据：`IadeSigningService.cs:76-97` `HardenKeyDirectory(home)`：Windows 下对 `iade/keys` 设 `SetAccessRuleProtection(true,false)` 并仅授当前用户继承 FullControl；`:104` 每次 `Ensure` 先收紧目录；`:71,100` 加实例锁串行化 Ensure；`:129` 校验 `_private.GeneratePublicKey()` 与 `_public` 一致，不匹配拒绝加载；`:147-156` 新私钥写唯一临时文件→`HardenFile` 收紧 ACL→`File.Move` 原子改名，公钥走 `AtomicFile.WriteAllBytes`；`:165-182` `HardenFile` 不再空 catch，失败抛 `InvalidOperationException`。
- 启动接线：`AppServices.cs:125` 在构造服务目录阶段、任何核心 op 之前调用 `IadeSigningService.HardenKeyDirectory(home)`；目录一旦受保护，后续核心在该目录生成的新文件继承受限 ACL。
- 回归：既有 signing 回归 + 新增 `SecurityRegressions.ReceiptAndSigning`（公私钥不匹配拒绝且私钥字节不变）。
- 边界：仅改了 C# 入口；CLI/核心单独运行时不经过 App 的目录 ACL 收紧，仍需核心侧后续处理（app/core 禁改）。

### SR-13 · fixed
- 证据：新增 `NFStudio.App.Core/SafeLog.cs:6-24`：`Append` 先 `SecurityService.RedactText`，单文件超 `DefaultMaxBytes=2MB` 轮转 `.1`（`File.Move(path,path+".1",true)`）。
- 接入：`StartupDiag.WriteCrash` 的 message/stack 脱敏（`StartupDiag.cs:57`），`App.xaml.cs:68,247`、`WorkbenchPage.xaml.cs:1000` 改 SafeLog，`AiProvider.cs:86,97` 错误正文脱敏；`StartupDiag.Mark` 原有 5MB 轮转保留。
- 回归：`SecurityRegressions.RedactionAndLogs`（轮转 `.1`、旧/新文件均已脱敏）。

### SR-17 · accepted（部分修复）
- 已做：`PortablePage.xaml.cs:20-41` Export/Import/Merge 改 `_ = RunAsync(...)`（async Task + `BackgroundWork.Run`，防重入 `_busy`）；`BackupPage.xaml.cs:26,45` Restore/Create 均 `BackgroundWork.Run`；`BatchPage.xaml.cs:21-32` Replay 改 `ReplayAsync` + 后台。
- 未做（accepted）：`IadePage.Refresh`、`OrderDetailPage.Load/DryRun/CanBuild/Explain`、`DatasetPage` 各 handler、`MappingPage.OnArchive`/`MergePage.OnMerge`/`SharePage` 同步读写、`BoardPage` 构造器读盘、`SettingsPage.RefreshCore` 同步 Ensure 等仍可能占 UI 线程；需要逐页 async 化与缓存，本轮风险/改动面过大未做。

### SR-18 · fixed
- 证据：`HomePaths.cs:137-178` `AcquireLock`：`new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None)` 原子创建（无法双赢），失败读现有锁；`:186-226` `LockHeldByOtherProcess` 比对 `process_started_at`（StartTime）防 PID 复用，损坏锁 2 分钟内按持有（fail-closed），2 分钟后清理重试；任何异常都返回 false 不再 `catch → true`；`:180` `ProcessStartStamp`。
- 心跳：`HomePaths.HeartbeatLock` 仍 `AtomicFile.WriteAllText(path,...)`；锁文档包含 `process_started_at`（`:149`）。
- 启动：`App.xaml.cs:34-46,78-109` `PrepareStartup`；锁被占用设置 `_startupBlock` 并返回，`OnLaunched` 显示 `ShowFallbackWindow` 可读原因（`App.xaml.cs:257-261`）而非静默 `Environment.Exit(2)`；预检异常也走 `_startupBlock` 不再无锁继续；`--new-instance` 跳过 AppInstance 与数据根锁（`:89-102`）并写明确 StartupNotice“未持有数据根互斥锁”。
- 回归：`SecurityRegressions.RootLock`（首次获取、同 PID 重入、死 PID 接管并写自己的 pid、新损坏锁 fail-closed）。
- 边界：`--new-instance` 现在可用但仍不与其他实例互斥（启动横幅明确警告，避免静默）。

### SR-19 · fixed
- 证据：`HomePaths.cs:13,48` `FallbackNotice` 记录回退原因并 `StartupDiag.Mark("data_home_fallback")`；`App.xaml.cs:83-87` 使用 `DataHome()` 实际根并把 FallbackNotice 拼进 `StartupNotice`（启动横幅可见），不再“静默第二数据根”。
- 迁移：`HomePaths.cs:93-133` `IsMigrateExcluded` 排除 logs/cache/tmp/backups/crashes/iade/keys/.instance.lock/*.tmp；复制改为唯一 `.part` → rename（`:105-120`），失败不留下次被跳过的半文件；失败写 crash 日志（`:114`）。
- 维护：`HomePaths.cs:269-270` 用户备份 zip 不再按 30 天静默删除（只清 `backups/portable` 自动副本）；`:254-296` 删除成功才计数、失败写 `maintenance_delete_failed`；`:281-293` 清理 30 天以上 `restore-*` 目录。
- 回归：`SecurityRegressions.MaintenancePreservesUserBackups`（40 天用户备份保留、portable 自动副本被清）。

### SR-20 · accepted（部分修复）
- 已做：`AppServices.cs:103-113` `EnsureAsync` 用 `EnsureTaskGate` 合并同一在飞加载任务（`_ensureTask`），失败后可重试；`MainWindow.xaml.cs:92` 启动改用 `_svc.EnsureAsync()`；`ServiceGraph.cs:82` 转发。超时后的重试不再 `Task.Run` 新线程堆在 `Gate` 上。
- 未做（accepted）：15s 超时仍只放弃等待、不取消/不抢占 `EnsureCore` 在飞加载；各页面同步 `_svc.Ensure()` 仍会在 UI 线程等 `Gate`（`ensure_calls` 仍多）。彻底修需 EnsureCore 分段可取消+全面 async Ensure，本轮不做。

### SR-21 · fixed
- 证据：`BatchJobService.cs:26` `BatchJobResult` 增加 `Cancelled`；`:41-75` 队列预先 `ToList`，取消时 `MarkCancelled`（`:112-121`）给未处理项补 `cancelled` 结果与事件；manifest 写 `cancelled` 且 `items.sha256 = TrySha`（`:84,106-110`）单文件读失败不致整批丢失；`:78` AtomicFile 写 manifest。
- 台账：`JobStore.cs:115-116` `BoardJobService.Run`：`result.Cancelled ? "cancelled" : done/partial` 并加 cancelled 事件；`JobStore.cs:68-84` Upsert 读坏文件先隔离为 `jobs.corrupt-<stamp>.json` 再继续；`:35-56` List 设 `LastLoadError` 并写 crash，不再完全静默空列表。
- 回归：`SecurityRegressions.JobsAndBatchCancel`（坏 jobs 隔离+新 job 保留；预取消批处理两项均 `cancelled`、manifest 含 cancelled、BoardJob status=cancelled）。

### SR-22 · accepted（部分修复）
- 已做：全量消除固定 `.tmp` 名写入（`AgentPolicy.cs:83-88`、`AppSettings.cs:52-59`、`WorkbenchSessionStore.cs:51-57`、`WorkbenchLayoutStore.cs:110-115`、`HomePaths.cs:73-74`、`App.xaml.cs:404-405` 改直写最终路径）：`AtomicFile.WriteAllText` 唯一 `.name.<guid>.tmp` → `File.Move(overwrite)`（`AtomicFile.cs:10-24`）；新增 `AtomicFile.WriteAllBytes`（`:28-42`）；`ProductionOrderService.cs:581` SetParams、`MappingPage.xaml.cs:347` OnArchive、`IadeReceiptService.cs:45` Create 均已原子写（前两者前序已改，本轮核对保留）；`IadeSigningService.cs:145-156` 密钥也原子写。
- 未做（accepted）：读-改-写仍无版本/CAS 比较（并发 lost update 可发生，尤其 SetParams/MappingPage 回写 orders/*.json）。

### SR-24 · accepted（部分修复）
- 现状：`empty_catch` ratchet 计数 6→0（本轮未新增空 catch，并把新增的两处空 catch 改为 `WriteCrash`）。前序已把 62 处裸 catch 改为 `StartupDiag.WriteCrash`/`swallowed`。
- 本轮补充：`StartupDiag.cs:78-81` 坏 boot-marks 写 `boot_marks_corrupt`、`:89-95` BeginBoot 失败留 `boot_mark_failed`；`HomePaths.cs:276-279` 维护删除成功才 `n++` 且失败写 crash；`JobStore.cs` 损坏读取留 `LastLoadError`+crash；`HomePaths.AcquireLock` 所有错误 fail-closed 并 WriteCrash。
- 未做（accepted）：`WriteCrash(ex,"swallowed")` 后仍继续的部分（如 ProductionOrderService 地址解析/FindRecipeDoc 跳过坏文件、`ReadJsonObject` 返回 null、若干 Workbench 快照/manifest 写失败）未改成可见错误/部分失败结果；这是设计层面的“记录后继续”，比静默强但仍会吞真失败。

### SR-25 · not-touched
- 理由：审计已确认无 O(n²) 可证循环；问题是每个按钮/选择全量同步 core 调用 + 大结果整表 TextBox 渲染。属 S3 体验/性能架构改造（异步、缓存、虚拟化），本轮未动以防回归。相关 SR-17 只做了 zip/备份/批重放的明显重活。

## 顺带加强（前序已修 SR 的残余）
- SR-03：`SafeZip.cs:11-56` 增加重名条目拒绝、压缩比上限（默认 500）、失败回滚本次解出的文件/新建目录；`BackupService.cs:11-20` Restore 目录带 GUID 不撞名且异常清理，`:28` Backup 输出名加 GUID。回归：`SecurityRegressions.ZipRollbackAndBackupRestore`（字节上限触发后 dest 不存在；两次 Restore 目录不同且可读）。

## 回归与门禁证据（最终）

- MSBuild Release x64：最后一次直接构建因另一个并行会话正在运行的 `NFStudio.App (PID 3492)` 锁住 `NFStudio.App.Core.dll` 复制而报 MSB3021/MSB3027（非编译错误）；同一源码用 `-p:OutDir=.nf-logs\win-audit-2026-12-21\secbuild-out\` 构建成功：`NFStudio.CoreClient/NFStudio.App.Core/NFStudio.App` 全部 →dll，无 error。此前（本轮 App 代码全部改完后）直接构建亦成功。
- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo` → `PASS: ...` exit 0。
- 新增 `app/windows/tests/NFStudio.App.Core.Tests/SecurityRegressions.cs`（36 个 `check(...)` 调用），覆盖：脱敏规则、SafeLog 轮转、回执只读/指纹/往返验签、公私钥不匹配拒绝、三处 consent 拒绝、锁原子性/死 PID/坏锁、坏 jobs 隔离、批取消台账、zip 回滚/备份唯一目录、维护保留用户备份。
- `python scripts/windows_internal_quality_ratchet.py --check` → `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`（修复过程中曾出现 empty_catch 8 / ge_60 28 / new_core_error 98 / task_run 13，均通过去掉空 catch、抽 `PrepareStartup`/`MarkCancelled`、复用 `Err` 辅助、新增 `BackgroundWork` 并替换新增 `Task.Run` 归零到基线以下）。
- `python -m pytest app/tests/test_windows_quality_ratchet.py app/tests/test_windows_internal_quality_ratchet.py -q` → `14 passed`；7 个 Windows 静态门 pytest 文件全跑 → `31 passed`（在最后一次维护逻辑改动前；之后重跑 ratchet + 14 passed，均绿）。

## 主要改动文件
- 新增：`NFStudio.App.Core/SafeLog.cs`、`NFStudio.App.Core/BackgroundWork.cs`、`NFStudio.App.Core.Tests/SecurityRegressions.cs`。
- Core 改：`AtomicFile.cs`、`SecurityService.cs`、`StartupDiag.cs`、`AiProvider.cs`、`HomePaths.cs`、`IadeSigningService.cs`、`IadeReceiptService.cs`、`SafeZip.cs`、`BackupService.cs`、`BatchJobService.cs`、`JobStore.cs`、`ComboWorkbenchService.cs`、`DomainPackWizardService.cs`、`IadeWorkspaceService.cs`、`AgentPolicy.cs`、`AppSettings.cs`、`WorkbenchSessionStore.cs`、`WorkbenchLayoutStore.cs`。
- App 改：`App.xaml.cs`、`AppServices.cs`、`ServiceGraph.cs`、`MainWindow.xaml.cs`、`Pages/PortablePage.xaml.cs`、`Pages/BackupPage.xaml.cs`、`Pages/BatchPage.xaml.cs`、`Pages/ComboWorkbenchPage.xaml(.cs)`、`Pages/DomainPackWizardPage.xaml.cs`、`Pages/IadePage.xaml.cs`、`Pages/WorkbenchPage.xaml.cs`；测试 `NFStudio.App.Core.Tests/Program.cs`。
