# NF Studio / IADE · Windows 端全息架构（专项）

> **范围**：`app/windows/**`（WinUI 3 原生壳 + 应用服务 + CoreClient）与它经 `nf_app_core.dll` 调用的 `app/core/**` 面；含 IADE 主工作台、IADE 资料页与 NF Studio 全部页面。
> **取证口径**：本件由静态阅读（源码 + 证据文件 + 产物目录）写成，取证时刻 2026-12-13。凡「实测通过」都指仓库 `results/app/` 里有可复跑命令与输出；凡只读了代码就一律标「静态」。不把「有代码」写成「已可用」。 **2026-12-21 重核**：af341b914..e8472a6ea 期间 Windows 有 43 个提交（V6-01–V6-62，162 文件，+28,793 行）；页面 33→82，C# 8,123→34,920 行（修补后 34,689 / 202 .cs）。§0 指标已重算；V6 新增功能见 §18；§4.5/§5.9 指到新导航/新页。
> **读法**：§0 一页结论 → §2 分层 → §4 导航 → §5 页面全表 → §6/§7 两页 IADE 的逐功能细节 → §8/§9 服务层与核心契约 → §10 落盘 → §12 台账校准 → §15 缺口。 V6 增量先读 §18。

> **2026-12-21 审计后修补（同日）**：审计报告 `results/app/WINDOWS_IADE_AUDIT-2026-12-21.md`。修补后：MSBuild Release x64 已 0 error / 0 warning；新增 XAML 合法性/页面可达性 CI 门与 App.Core.Tests 入 CI；页面 82、导航按钮 77 / Navigate 目标 76、.cs 202（34,689 行）、App.Core 112、调用 op 431、.rs 173。旧 §2/§4.1/§9.2/§16 的数字为其取证时点，遇冲突以本节与 §0 为准。

---

## 0. 一页结论

**Windows 端不是「一个 IADE 页面」，而是三层半的一台机器**：WinUI 3 壳（**82 个页面 + 77 个导航按钮 / 76 个 Navigate 目标 + 3 条浮出车道**）→ 应用服务层（NFStudio.App.Core，含 V6 新增 51 个 service）→ P/Invoke 客户端（NFStudio.CoreClient）→ Rust 共享核心 nf-app-core（cdylib，JSON over C ABI，app/nf-tools.json 登记 **855 个 op 名**）。壳层大部分是编排；局部有 HTTP/子进程（AiProvider / LocalModelService / V6 的 Process.Start 调用点），核心语义仍以 nf_app_core_call 为准；回执签名见 §11。

**规模实数（2026-12-21 重算；括号内为 12-13 快照）**：

| 项 | 数 | 依据 |
|---|---|---|
| 原生壳页面 | **82**（原 33；V6 新增 49） | app/windows/src/NFStudio.App/Pages/*.xaml |
| 主窗口导航按钮 | **77 个按钮 / 76 个 Navigate 目标**（原 28） | MainWindow.xaml、MainWindow.xaml.cs |
| C# 源码行数 | **34,689 行 / 202 个 .cs**（12-13 快照 8,123 / 93；不含 bin/obj） | app/windows/src |
| NFStudio.App.Core 顶层 .cs | **112**（V6 新增 51 个 service 类 + AtomicFile） | app/windows/src/NFStudio.App.Core |
| C# 调用的核心 op（去重） | **431**（原 51） | app/windows/src 中 Call("...") 扫描 |
| 核心 op 名 | **855**（原 164） | app/nf-tools.json count=855 |
| Rust 核心模块 | **173 个 .rs**（原 90） | app/core/src |
| 测试工程 | 8 个（未变） | app/windows/tests |
| 分发形态 | **待重发**：dist/win-x64 仍是 2026-12-14 快照，未含 V6 增量 | §14.3 |

**必须先记住的十条事实**（后文章节都在展开）：

1. **IADE 在 Windows 上是两页**：`WorkbenchPage`（三车道统一工作台，2,764 行 code-behind，承担资料/证据/ADE/装配/交付/Agent）与 `IadePage`（资料与证据子集，16 个顶栏按钮）。两页共享同一份 `iade/` 数据面，但功能并不对称（搜索页大小、递归导入、删除、修复、备份、同步、资产、CCOS）。
2. **「同一草稿」是进程内单例的后果**，不是持久化：`AppServices.Workbench` 是静态单例（`AppServices.cs:8`）。2026-12-13 起 `WorkbenchPage` 设为 `NavigationCacheMode=Required`（跨导航保状态），并把选中文档/回滚栈/检查点目录落 `workbench-session.json`（跨进程恢复）；搜索游标、浮窗仍只在实例内。
3. **启动链已在 12-14 改成「首帧后异步加载」**：App 构造解析 HomePaths / 单实例 / 锁 → OnLaunched 走 ActivationRouter → MainWindow 轻构造 → RootGrid.Loaded 记 first_frame → BeginStartupAsync 在 Task.Run 里 AppServices.Ensure（15s 超时 + 重试 + Recovery；StartupDiag NDJSON 记账）→ 并行 ApplyChrome / Navigate ImportPage。细节见 §3.1。
4. **`import` 与文件选择器互相矛盾**：`ImportPage` 的 picker 给了 `.pdf/.docx`（`ImportPage.xaml.cs:38-39`），但 `import` op 把 html/docx/pdf/epub 列为不支持（`app/core/src/ops/import_ops/sniff.rs:12`、`extract.rs:124-126`）；同类文件在 IADE 页走 `iade-import-file` 却能进（`IadePage.xaml.cs:40-46`）。同一个文件，两页结论相反。（2026-12-13 已修：picker 只留 `import` 支持的格式，拖放/手输也先拦并提示去 IADE 页。）
5. **导出产物文件名在 C# 里被复制错**：核心写 `result.md/json/zip/docx`（`app/core/src/ops/export.rs:185,198,234,269`），`ExportVerifier` 找 `export-<fmt>.<fmt>`（`NFStudio.App.Core/ExportHistory.cs:43`），所以「Verify all」永远报缺失；「Export all」还把四条历史硬编码成 `ok`（`ExportPage.xaml.cs:62-63`）。（2026-12-13 已修：校验改找 `result.<fmt>`；`Export all` 逐格式记真实 `ok/failed`；导出前自动建目录。）
6. **导出目录必须已存在**：核心 `ensure_out_dir` 只做 metadata 检查、不创建（`app/core/src/fsutil/pack_io.rs:133-141`），`ExportPage` 既不建目录也无目录选择器（`ExportPage.xaml.cs:71`）。`WorkbenchPage` 与批处理会先建（`WorkbenchPage.xaml.cs:2234`、`BatchJobService.cs:37`），所以只有 Export 页会踩。
7. **回执有两套实现**：核心 `iade-receipt-create/verify`（页面真正在用）与 C# 自带 `IadeSigningService`/`IadeReceiptService`（BouncyCastle Ed25519，页面从不调用，只有冒烟测试用）。两套共用同一个 `iade/keys` 目录，id 规则不同（`Guid` vs `sha256(...)[..32]`）。（2026-12-13：核心 `iade-receipt-verify` 改为只读，缺密钥时不再生成。）
8. **台账三套口径，互不一致**：`FeatureRegistry.g.cs` 是目标态（38 模块 × Windows 全 `full`，取自 `platforms.json` 的 `target`）；`PLATFORM_MATRIX.md` 是现状（Win 16/38 full，分 191.5）；`APP_FEATURES.md` 是格子状态（114 格：done 15 / code 92 / author 7）。拿第一套当现状，会以为 Windows 已全做完。
9. **原生发布面已跑通的是「框架依赖绿色目录」**：`publish.ps1` 用 VS MSBuild `-t:Publish` 出目录，补拷 `nf_app_core.dll` 与 `*.xbf`（`app/windows/publish.ps1:55-77`），并把 OCR helper 打进 `ocr/`；当前 82 文件 / 77.1 MB；自包含形态会 0xC000027B（同文件 17-25）；MSIX 只在 CI 由 `package_winui_msix.py` 打未签名包、盘上无留存；`dist/` 不入仓且是 12-12 旧快照（缺 `WorkbenchPage.xbf`）。仓库里已有的 `NFStudio-0.4.0.msi` 来自 Compose reference（`app/desktop`），不是这条原生链。
10. **op 面在 V6 后扩大**：nf-tools.json 现 855 个 op（12-13 快照是 167）；app/windows/src 的 C# 唯一 Call("op") 431 个。app/tests/test_windows_ops_registered.py 仍扫 C# 调用面；V6 新增 op 的调用点见 §18。

**能力现状分级**（本件全部结论归入四档，后文逐条标注）：

| 档 | 含义 | 典型例子 |
|---|---|---|
| A 实测通过 | 有可复跑命令 + 输出证据 | IADE 页导入示例/搜索分页/修复/备份恢复/同步冲突/资产目录；工作台搜索分页、修复、默认目录资产导出、发布目录启动 |
| B 静态可读 | 代码路径完整，本机未点验 | 三车道布局、ADE apply/rollback、Agent 策略、code 面、多数二级页面 |
| C 未验证 | 有代码/单测，但没有端到端点验 | 多窗口、主题、CCOS 评审、Portable/Migration/Delivery、Security |
| D 明确未实现 | 占位或核心直接拒绝 | PDF 导出（`NF-EXP-004`）、打印、OCR（均为旧记录，后已补）；统一视图/粒度与模块编辑已接 core+工作台，缩放式嵌套与 W5 拖给 agent 仍未做 |

---

## 1. 定位与边界

IADE = NF Studio 内的 **IDE + ADE 统一工作台**：编辑、证据、装配、交付、资产回库同一条链（`STRATEGY.md` §〇、`app/docs/IADE.md:7-19`）。Windows 原生是 0.4.0-preview.2 的桌面发布面；Compose reference（`app/desktop`）不是发布 UI；Android 是同一工作台的移动端子集。

本件只描述 Windows 这条链，且不替产品补承诺：

- 当前原生仍不是完整 IADE（`app/docs/IADE.md:21-49`）：统一视图/粒度/模块编辑/资产 provenance 已从占位接到 core 与工作台（workspace 根、自动模块、资产节点、granularity、模块 JSON 保存、plan.asset_provenance）；缩放式嵌套、跨对象改名与「模块拖给 agent 后运行/回滚」仍未完成。
- 证据层默认关闭（`NFStudio.App.Core/AppSettings.cs:13-22`），与「门禁是保险丝不是发动机」一致。
- CCOS 是外部自主系统：端上只发任务包、收结果包（`nf-iade-ccos-task/1`），不执行 agent。

---

## 2. 分层与运行时拓扑

```
┌────────────────── 进程 NFStudio.App.exe（单进程，多窗口） ──────────────────┐
│  NFStudio.App（WinUI 3 / net8.0-windows10.0.19041）                          │
│    MainWindow（180px 侧栏 + Frame）                                          │
│      └─ 82 个 Page：Import/Library/Editor/…/Workbench/Iade/…                 │
│           └─ code-behind：控件、选择器、状态栏、ContentDialog                │
│  NFStudio.App.Core（net8.0，无 UI 依赖；BouncyCastle 2.4.0）                  │
│    ProductionService / ProductionWorkbench / IadeWorkspaceService / …        │
│      ├─ 编排 op，补 home / created_at，拼 plan / grant / JSON                │
│      └─ 本地纯函数：DiffLines、代码检查、大纲、合并、排版、SVG、翻译记忆      │
│  NFStudio.CoreClient（net8.0，零依赖）                                        │
│    CoreClient.Load / Call / AbiVersion：P/Invoke + JSON 信封 + 内存释放       │
└──────────────────────────────┬──────────────────────────────────────────────┘
                               │ nf_app_core_call / nf_app_core_free / abi_version
┌──────────────────────────────▼──────────────────────────────────────────────┐
│ nf_app_core.dll（Rust cdylib，ABI nf-app-core/1）                            │
│   ffi.rs → ops::dispatch(op) → 90 个模块（iade.rs 95KB / production.rs 42KB）│
│   schema/limits/error_codes 编译期内嵌（include_str!），运行时不读盘         │
└──────────────────────────────┬──────────────────────────────────────────────┘
                               │ 文件读写（home / out_dir / run_dir 由端壳给）
┌──────────────────────────────▼──────────────────────────────────────────────┐
│ 数据面：<HomePaths 根>（HomePaths.Resolve：--data-root > NFSTUDIO_HOME > 可移植 > LocalAppData → appdir；见 §3.1/§3.2）                      │
│   iade/ projects/ packs/ recipes/ jobs.json workbench-layout*.json          │
│   agent-policy.json agent-runs/ ade/{tasks,patches}/ runs/ exports/ …       │
└─────────────────────────────────────────────────────────────────────────────┘
```

**依赖方向**（`*.csproj` 事实）：`NFStudio.App` → `NFStudio.App.Core` → `NFStudio.CoreClient`；`App.Core` 另引 `BouncyCastle.Cryptography 2.4.0`（`NFStudio.App.Core.csproj:12`）；`App` 引 `Microsoft.WindowsAppSDK 1.7.250606001`（`NFStudio.App.csproj:16`）。三者 `Nullable=enable`；`App` 为 `WindowsPackageType=None`（未打包 WinUI），最低 Windows 10 17763。

**DLL 为何能单文件拷走**：核心把 `app/schema/*.json`、limits、error_codes 全部 `include_str!` 编进二进制（`app/core/src/error.rs:18`、`limits.rs:42`、`graph.rs:23`），运行时不依赖仓库目录。`nf_app_core.dll`（9.7 MB）只靠 `NF_CORE_DLL` 或程序目录定位（`AppServices.cs:26-27`）。

**语义通道边界（V6 修正）**：常规编排仍通过 CoreClient → nf_app_core_call（唯一核心语义通道）→ Rust core；例外是回执签名（§11）、本地纯函数（§8）、以及 V6 的本地/在线模型 provider（AiProvider、LocalModelService）与组合/域包向导里的 Process.Start 调用。没有内嵌规则表。

---

## 3. 启动链与数据目录

### 3.1 进程启动顺序（按代码执行序 · 全链顶尖化）

> 每个阶段都有 `StartupDiag` 里程碑（`logs/startup-<yyyyMMdd>.ndjson`，5MB 轮转）。耗时字段 `ms` 来自各阶段自己的 Stopwatch。

1. **入口 + App 构造**：`HomePaths.Resolve()`（纯解析：`--data-root` → `NFSTUDIO_HOME` → portable → `%LOCALAPPDATA%\NFStudio` → 程序旁）→ 建根 + `EnsureLayout`（state/data/cache/logs/crashes/backups/tmp/diagnostics + layout.json）→ 一次性旧根迁移（复制不删，`state/legacy-migrated.txt`）→ `StartupDiag.Init` → `Mark app_ctor_begin` → `TrySingleInstance`（`AppInstance.FindOrRegisterForKey("NFStudio.App.Main."+rootHash)`；第二实例 `RedirectActivationToAsync` 后 exit 0；已注册 `Activated` 回调 → UI 队列 → `HandleRedirectedActivation`）→ `AcquireLock`（`.instance.lock` pid/boot/heartbeat，30s Timer；活进程持有时 exit 2）→ `RunMaintenance`（tmp>7d、backups>30d、startup logs>30d、crashes 只留 20）→ `InitializeComponent()` → 注册 `UnhandledException`（结构化 `crashes/crash-*.json` 保留 20 + 旧 workbench-crash.log）→ `Mark app_ctor_end`。可选：`NFSTUDIO_REGISTER_PROTOCOL` 调 `ActivationRegistrationManager.RegisterForProtocolActivation`。
2. **OnLaunched = Activation Router**：`on_launched_begin` → `AppInstance.GetCurrent().GetActivatedEventArgs()` → `FromArgs` 归一化 `ActivationRequest(Kind, Args, CorrelationId)`（Launch/File/Protocol/StartupTask/Unknown；File→IFileActivatedEventArgs.Files，Protocol→Uri）→ `activation_kind` → `RouteActivation`：有 primary 则 `Activate()` + `DeliverActivation`；否则 `window_create_begin` → `new MainWindow()`（带 Stopwatch 分阶段）→ RegisterWindow（WindowRegistry: AppWindow.Id→Window, role）→ `ApplyPlacement`（DisplayArea.WorkArea 夹取 + `WindowPlacement.Clamp`，最小 960×640）→ `HookPlacement`（AppWindow.Changed 500ms debounce → state/window.json）→ `Activate()` → `window_activated{ms}` → `DeliverActivation`（File→IadeWorkspace.ImportFile）。`RouteActivation` 外层 try/catch → `WriteCrash(on_launched)` → fallback 最小窗口（标题「NF Studio — 启动失败」）。`NFSTUDIO_FAULT_ONLAUNCHED=1` 可直接注入验证。
3. **MainWindow 构造（轻 · 只做窗壳）**：`window_ctor_begin` → `InitializeComponent()` → `window_xaml_init{ms≈26}` → ModeBox=Expert → `ApplyMode("Expert")`（只切可见性，不调 Ensure）→ `window_mode_applied` → 订阅 `AppSettings.Changed`（Closed 退订）→ `VersionText` → `RootGrid.Loaded += OnRootGridLoaded` → `window_ctor_end{ms≈105}`。**不再在构造里做**：Mica、自定义标题栏、ImportPage 导航。
4. **首帧 → 首帧后并行**：`RootGrid.Loaded` → `first_frame` → `BeginStartupAsync()`（`_startupStarted` 防重入；其同步段先发出 `Task.Run(Ensure)` 与 boot 标记并行）→ `ApplyChrome()`（MicaController.IsSupported→MicaBackdrop；ExtendsContentIntoTitleBar + SetTitleBar）→ `window_chrome_applied` → `ContentFrame.Navigate(ImportPage)` → `first_page_navigated{ms}` → await startupTask。
5. **BeginStartupAsync（首帧后 · 加固）**：`orchestrator_begin` → 并行 `Task.Run(AppServices.Ensure)` + `Task.Run(StartupDiag.BeginBoot)`：

   - `BeginBoot` 只统计 incomplete 的 boot（`state/boot-marks.json`：`{boot,at,completed}`；10 分钟内 ≥2 条 incomplete → Recovery 横幅）；`CompleteBoot()` 仅在 `ready` 时置 completed=true（正常多次启动不再误报 Recovery）。
   - `Task.WhenAny(ensureTask, Task.Delay(15000))` 超时 → `core_timeout` → Degraded 横幅 + 「重试」ActionButton；`ContinueWith` 到达成功 → `core_ready_late` → 写 ABI/关横幅/CompleteBoot/ready。
   - 成功 → `core_ready{ms}` → 清 error banner → 写 ModeText ABI；Recovery 时 `warmup_skipped`，否则 `warmup_begin → IadeWorkspace.Stats() → warmup_done`；`StartupNotice` 迁移提示 InfoBar；`ready` → `CompleteBoot` → `FlushPendingActivation`。
   - 失败 → `core_failed{ms}` → `ShowCoreFailure`：Error InfoBar + 重试按钮（同 `_startupStarted=false → BeginStartupAsync` 路径）；壳可交互。异常 → `WriteCrash(startup_async)` + `startup_async_failed`。故障注入：`NFSTUDIO_FAULT_FAIL_ONCE=1`、`NFSTUDIO_FAULT_RETRY_ON_FAIL=1`、`NFSTUDIO_FAULT_SLOW_CORE_MS=16500`。
6. **AppServices.Ensure（线程安全 gate + 事务式）**：`lock(Gate)` double-check（并发只初始化一次，失败释放可重试）→ `NF_CORE_DLL` 或 `BaseDirectory/nf_app_core.dll`（trim/去引号；缺失 → ErrorStage=missing）→ `core_ensure_begin` → `CoreClient.Load` → `core_load_end{ms}` → `AbiVersion()` → `core_abi_checked{abi}` → 不匹配：`client.Dispose()` + ErrorStage=abi_mismatch + fail-closed → 所有 62 个服务对象在局部变量构造，**全部成功后一次性发布**（不留半套）；异常：dispose client + ErrorStage=exception → `core_services_ready{ms}`。
7. **CoreClient.Load**：路径空→ArgumentException；`Path.GetFullPath` + File.Exists → FileNotFoundException；`NativeLibrary.TryLoad` → BadImageFormatException；`TryGetExport` 逐导出（缺→EntryPointNotFoundException），任一步失败先 `NativeLibrary.Free` 再抛；`LibraryPath` 记全路径；`_disposed` Interlocked 幂等 Dispose + 终结器；AbiVersion/Call 先 ThrowIfDisposed。

**实测基线（NDJSON 里程碑，2026-12-14，冷=新数据根/热=复用数据根）**：cold T1 p50/p95 181/189ms、T2 230/232ms、T4 350/351ms（3 次里取）；warm 多次 ok（如 201/203、245/246、370/372）。SLO：T1≤250、T2 p50≤400/p95≤800、T4≤2s 均达成；T2 前 UI 线程单次阻塞≤50ms 未测（需 ETW；WPR 在本机 0xc5585011 权限不足）。
**故障注入实测**：缺失 core → alive + `core_failed{ms:3}`；fail-once+retry → `core_failed → startup_retry → core_ready{ms:2} → ready`；slow 16.5s → `core_timeout{ms:15010} → core_ready_late{ms:16520} → ready`；`NFSTUDIO_FAULT_ONLAUNCHED=1` → 标题「NF Studio — 启动失败」+ `on_launched_failed` + crash json。
**单实例实测**：第二进程 exit 0，主实例日志 `activation_received → activation_routed`（同 corr）。**Placement 实测**：`x/y=-99999` 启动 → window.json 变 `0,0` + `clamped_x=0`。**未实测**：File/Protocol 需可写 HKCU 的 AppLifecycle 注册（沙箱 UnauthorizedAccess）；WPR/WPA 帧分析。

### 3.2 数据目录解析（`HomePaths` v1 契约）

- 纯解析优先级：`--data-root` 参数 → `NFSTUDIO_HOME` → `<程序目录>/NFSTUDIO.portable` 标记（用 portable）→ `%LOCALAPPDATA%\NFStudio`（默认）→ `<程序目录>/NFStudioData`（兜底）。
- `DataHome()`：解析 → 建 layout（`state/ data/ cache/ logs/ crashes/ backups/ tmp/ diagnostics/` + `layout.json`，schema `nfstudio-data-root/1`）；LocalAppData 受限时回退程序旁 portable 根（计划 §6 的降级）。
- 旧根 `%USERPROFILE%\NFStudio`：一次性迁移（`state/legacy-migrated.txt` marker；`legacy-migrated/` 副本；`logs/migration.ndjson`；`layout.json.migrated_from`；不删旧根）。
- 启动诊断：`logs/startup-*.ndjson`、`crashes/crash-*.json`（保留 20）、`state/startup-boots.json`（Recovery 触发）。

**这是全仓唯一认 `NFSTUDIO_HOME` 的解析器**。大量服务直接硬编码 `%USERPROFILE%/NFStudio`：`ProjectStore.cs:14`、`ExportPage.xaml.cs:30`、`TranslatePage.xaml.cs:27`、`SettingsPage.xaml.cs:39-40`，以及 Share/Backup/Board/RecipeStore/PackStore/StyleProfile/TranslationMemory。后果：设了 `NFSTUDIO_HOME` 的机器上，「工作台/IADE」与「资料库/Pack/备份/分享」散在两个根目录。

### 3.3 版本号

真源 `app/version.properties`（`0.4.0` + `preview.2`）以 `EmbeddedResource` 编入程序集（`NFStudio.App.csproj:26`），`BuildInfo` 解析后 `Display = 0.4.0-preview.2`（`BuildInfo.cs:9-11`）。另有两处手工副本：`app.manifest:3` 的 `0.4.0.0`、`DeliveryService.cs:45` 的硬编码。

### 3.4 多窗口

`New Window` → `App.OpenWindow()`（`MainWindow.xaml.cs:33`、`App.xaml.cs:33-38`）。共享静态服务单例（「同一草稿」跨窗口成立），但：①所有 picker 都拿 `App.MainWindow` 的 HWND（`ImportPage.xaml.cs:40-42` 等），第二窗的选择器会挂到第一窗；②`Windows` 列表只增不减（`App.xaml.cs:8,29,36`）；③主题只改第一窗（`SettingsPage.xaml.cs:49-55`）。

---

## 4. 壳层：导航、模式、可达性

### 4.1 窗口结构

两列 Grid：左列固定 180px `StackPanel`（品牌字、模式 ComboBox、模式说明、`New Window`、77 个导航 Button、版本号），右列 `Frame`（`MainWindow.xaml:21-106`）。没有 `NavigationView`、没有分组标题；2026-12-21 修补：侧栏已有 ScrollViewer。`Frame` 无缓存设置，页面每次导航重建。

### 4.2 三种模式（纯可见性裁剪，不阻断路由）

| 模式 | 可见导航 | 依据 |
|---|---|---|
| Quick | 常驻 10 项 + 写作主链（Library/Import/Editor/Reader/Outline/Blocks/Export/工作台/Settings/New Window） | 隐藏 `advanced` 与 `expertOnly`（`MainWindow.xaml.cs:60-65`） |
| Studio | 常驻 + `advanced` 10 项：Packs/Batch/Recipes/Search/Commands/Board/Perf/Style/Share/Backup | 同上 |
| Expert（默认） | 全部 + `expertOnly` 7 项：CCOS/IADE/Agent/Merge/Incremental/AI/Translate | 同上 |

补充：`Validate` 独立于三模式，只看 `AppSettings.ShowAuditSurface`（`MainWindow.xaml.cs:66-68`）；模式不持久化，每个新窗口回到 Expert；Ctrl+K 不受模式约束。所以模式是视觉收敛，不是权限边界。

### 4.3 页面可达性矩阵（33 页）

| 类别 | 页面 | 依据 |
|---|---|---|
| 直达（27） | Import、Library、Editor、Reader、Outline、Blocks、Export、Batch、Recipe、Pack、Workbench、Iade、Validation、Merge、Incremental、AI、Translate、Agent、Ccos、Board、Performance、Style、Share、Backup、Settings、Search、CommandPalette | `MainWindow.xaml:22-49` × `MainWindow.xaml.cs:25-85` |
| 间接（2） | ProjectDetail（Library 点击）、Review（ProjectDetail 按钮） | `LibraryPage.xaml.cs:20-24`、`ProjectDetailPage.xaml.cs:17-20` |
| **不可达（4）** | Security、Portable、Migration、Delivery | 有 handler（`MainWindow.xaml.cs:47,81-83`）但 XAML 无按钮，命令面板也无映射 |

四个不可达页面功能都写完了（Security 注入扫描/脱敏、Portable 便携包三向合并、Migration 计划/应用、Delivery 多格式交付包 + manifest），只是没有入口——当前最容易白丢能力的地方。

### 4.4 命令面板（Ctrl+K）

`StudioRoutes.All` 定义 28 条路由、9 个分组（`StudioRoute.cs:3-55`），但命令面板只映射 13 条真实页面；`share` 是死映射（`CommandPalettePage.xaml.cs:77`），其余落「尚未接页面」（`:81`）。面板还能：中英短句路由（`CommandSupport.cs:17-35`）、组合命令生成 `nf-agent-plan/1`（`CommandPlanCompiler`，只生成不执行）、计划校验调核心 `agent-plan-check`。历史只存内存 20 条（`CommandSupport.cs:3-13`）。

---

### 4.5 V6 后主导航（2026-12-21）

- MainWindow.xaml 现有 **77 个导航按钮**，MainWindow.xaml.cs 有 **76 个 ContentFrame.Navigate(typeof(...)) 目标**（原 28/27；2026-12-21 补 AssemblyViewNav）。XAML 的按钮按 x:Name/Click 可达，无 "不可达四页" 旧问题（Security/Portable/Migration/Delivery 已有按钮）。
- MainWindow.xaml.cs 的 ApplyMode 仍只裁剪原 advanced（10）与 expertOnly（11），**V6 新增的导航不参与 Quick/Studio/Expert 隐藏**；默认 Expert 模式下这些新按钮均可见。
- 导航新增的组（详见 §18）：生产单/装配视图、做法资产化与组合、同源多形投影、输入指纹与重建、受控 AI、任务中心/保护锁。
- 页面每次导航仍重建（仅 WorkbenchPage 设 NavigationCacheMode=Required），V6 新页未系统性加缓存；按需读页面状态。

---

## 5. 页面逐页全功能（12-13 基线 33 页；V6 新增 49 页见 §5.9/§18）

约定：每页一段「入口 / 主要控件 / 真正落到的服务与 op / 落盘 / 失败与缺口」。`WorkbenchPage`、`IadePage` 见 §6、§7。所有缺口给锚点，便于复核。

### 5.1 采集与资料

**Import（`Pages/ImportPage.xaml.cs`）：导入正文的入口页，也是首屏。** 控件：路径框、Browse、Load sample、Import、状态；整页 `AllowDrop`。行为：拖放取第一个 `StorageFile`（`:18-30`）；Browse 用 FileOpenPicker（md/txt/json/pdf/docx，只填路径不导入，`:32-48`）；Import → `ProductionWorkbench.Import` → `ProductionService.ImportFile` → core **`import`**（`ProductionService.cs:17-29`），成功取 `result.text` 与文件名标题（`ProductionWorkbench.cs:26-49`）。落盘：**Load sample 把 `sample.md` 写进 `AppContext.BaseDirectory`**（`:53-54`），安装目录只读时同步异常直接冒泡到全局崩溃日志。缺口：picker 给了 pdf/docx，但 `import` 明确不支持这两类（§0 第 4 条）；导入结果只在内存，切页重开即丢；无项目/草稿落盘。

**Library（`Pages/LibraryPage.xaml.cs`）：项目列表。** 读 `ProjectStore.List()`，扫 `%USERPROFILE%/NFStudio/projects/*.nfproject.json` 取 `id/title/status`，坏文件静默跳过（`ProjectStore.cs:77-98`）；列表项是拼串，点击时按同一拼串反查（`LibraryPage.xaml.cs:22,28-35`），再带路径导航到 ProjectDetail。落盘：只读。缺口：标题含 ` · ` 会错配；无新建/删除/重命名；不认 `NFSTUDIO_HOME`。

**ProjectDetail（`Pages/ProjectDetailPage.xaml.cs`）：只读项目详情。** `OnNavigatedTo` 取 path → `ProjectStore.Read` 取 `id/title/status/refs/history`，`AssetStore.List` 列同目录非项目文件（名称+大小），Review 按钮带路径去 ReviewPage（`:17-47`）。缺口：不显示 review 状态/评审人；资产不进子目录；history 只显示 digest 前 12 位。

**Search（`Pages/SearchPage.xaml.cs`）：项目/Pack 名称搜索。** `SearchService.Search` 只在 `ProjectStore.List()` 与 `PackStore.List()` 的 title/id 上做忽略大小写包含（`SearchService.cs:17-35`），结果项 `kind · title · id`。落盘：只读。缺口：**结果列表没有 ItemClick/SelectionChanged**（`SearchPage.xaml:8`），搜到点不进去；不搜正文/资产；不认 `NFSTUDIO_HOME`。

**Blocks（`Pages/BlocksPage.xaml.cs`）：只读块计数。** `BlockStore.Count(Markdown)` 数标题/列表/段落（`BlockStore.cs:8-23`），页面明写「只读分类；不伪造富块编辑」（`BlocksPage.xaml:8`）。无按钮、无 op、无落盘。缺口：不能编辑/跳转/按块选择；对引用与代码块不区分。

### 5.2 写作面

**Editor（`Pages/EditorPage.xaml.cs`）：正文编辑 + 查找替换 + 触发装配。** 构造时从 `Workbench.Title/Text` 填充（`:12-15`）；Preview 用 `FindReplaceService.Preview` 出「行号: 替换后整行」；Replace selected 按行号 `ReplaceAt`；Replace all 先统计再 `Replace`（`:26-66`）；Build 写回标题/正文后 `Workbench.Build()` → `draft-create` + `workbench-assemble-v2`（`ProductionService.cs:83-106`）。落盘：Build 只改内存，不写文件。缺口：XAML 没有 H1/H2/List/Quote/Code 按钮，但 code-behind 保留了 `OnH1/OnH2/OnList/OnQuote/OnCode` 与 `MarkdownBlocks.Insert`（`:46-55`）——**死代码**；查找替换直接改 TextBox，未同步 Workbench，直到 Build 才生效；离开不提示未保存。

**Reader（`Pages/ReaderPage.xaml.cs`）：阅读装配结果。** 构造时读 `Workbench.Markdown`（空则提示先装配），字号取 `StyleSettings.ReaderFontSize`，目录取所有 `#` 行（`:14-20`）；Filter 按行包含过滤；TOC 点击用「累计字符/60×24」估算滚动偏移（`:44-55`）；书签记录 `VerticalOffset`；Print preview 用 `PrintLayout(210,20,ActualWidth)` 算 A4 内容宽并改 `TextBlock.Width`（`:63-77`，`PrintLayoutService.cs:3-8`）。落盘：无，书签/标签/字号/夜间全不持久化。缺口：TOC 跳转是估算；打印预览**不是真打印**（只改宽度 + 一段说明）；无命中高亮。

**Outline（`Pages/OutlinePage.xaml.cs`）：大纲增删移并 + 预算 + 节奏分析。** 刷新读 `Workbench.Markdown` → `OutlineService.Headings` + `OutlineAnalyzer.Analyze`（`:17-26`）；Add/Delete/Up/Down/Merge/拖拽排序都走 `Apply`，而 `Apply` 是 `Workbench.SetText(action(Markdown))`（`:28-39`）；Generate 用 `AddGenerated`；Solve 用 `OutlineSolver.Solve`。算法全在 `OutlineService/OutlineSolver/OutlineStats`，**无 core op**。落盘：无。缺口：`Apply` 写 `Text` 而 `Refresh` 读 `Markdown`（`:19` vs `:31`），所以增删后列表与统计**不变**，必须再 Build；把已装配 Markdown 当正文再装配会重排结构。

### 5.3 装配与交付

**Export（`Pages/ExportPage.xaml.cs`）：导出与导出历史。** Preview 把 Markdown 原样塞进预览框并按 `#` 填章节（`:15-22`）；Export → `Workbench.Export` → core **`export`**（`ProductionService.cs:133-146`），随后写一条历史；Export all 循环 md/docx/zip/json 各导一次；Retry build 调 `Workbench.Build()`；Redo last 读历史回填目录与格式；Verify all 用 `ExportVerifier` 校验。落盘：核心写 `result.md/json/zip/docx`（`app/core/src/ops/export.rs:185,198,234,269`），历史写 `%USERPROFILE%/NFStudio/export-history.json`（`ExportHistory.cs:7-32`，上限 50）。缺口：**目录必须已存在**（§0 第 6 条）；**Verify all 永远缺失**（§0 第 5 条）；Export all 四条历史硬编码 `ok`（`:62-63`）；未 Build 也能「成功导出」空 `result.md`。

**Batch（`Pages/BatchPage.xaml.cs`）：整文件夹批处理。** FolderPicker 选目录 → 输出 `<选中目录>/nf-batch-out` → 收集顶层 md/txt/json → `BatchJobService.Run` 在 `Task.Run` 里跑（`:31-42`）。每项 **`import` → `draft-create`+`quick-assemble`（注意不是 v2）→ `export` md**，单项失败隔离（`BatchJobService.cs:35-71`）。Pause/Resume/Cancel 走 `BatchController`。Replay 从 manifest 重跑，输出到同级 `replay` 目录。落盘：`outDir/.nf-batch-manifest.json`（`schema=nf-batch-manifest/1`，含 budget、逐项 path/ok/sha256、events，`BatchJobService.cs:72-82`）。缺口：Replay 在 UI 线程同步跑；manifest 无失败项重跑标记；`BatchService` 是同类死代码。

**Board（`Pages/BoardPage.xaml.cs`）：job 台账。** 构造统计项目/Pack 数量并读 `JobStore`（`:20-28`）；Queue 收集输入目录顶层文件，构造 `JobRecord`，`BoardJobService.Run` 在 `Task.Run` 跑（内部仍是 `BatchJobService`：import/draft-create/quick-assemble/export）；Retry 按事件里失败文件名过滤重跑；Replay 新建 `(replay)` job（`:54-72`）。落盘：`%USERPROFILE%/NFStudio/jobs.json`（`JobStore.cs:29-33`）。缺口：**Retry/Replay 没有先 `Ensure()`**，`EnsureJobs()` 直接解引用 `AppServices.Workbench!.Client`（`:33`）——未先 Queue 就点会空引用；Retry/Replay 同步跑在 UI 线程；无删除 job。

**Delivery（`Pages/DeliveryPage.xaml.cs`，壳层不可达）：可复现交付包。** `DeliveryService.Create(title, Markdown, root, formats, cover)`：在 `<root>/deliveries/NF-<stamp>/` 对每种格式调 `ProductionService.Export` 到临时目录，拷产物并记 sha256，写 `manifest.json`（`schema=nf-delivery/1`），最后打 `NF-<stamp>.zip`（`DeliveryService.cs:16-59`）。落盘：`deliveries/` 目录 + zip。缺口：某格式导出失败被 `continue` 静默跳过，但 manifest 仍声明该 format，且恒返回 `Ok=true`（`:27-53`）；manifest 版本硬编码 `0.4.0-preview.2`（`:45`）；失败只显示「失败」不显示原因。

**Portable（`Pages/PortablePage.xaml.cs`，壳层不可达）：便携包与三向合并。** Export 复制除 `backups/` 外全部文件并写 `.nf-portable.json`（相对路径→sha256）再打 zip；Import 按 manifest 逐文件比对（不存在→复制、同 hash→跳过、不同→记冲突，勾选覆盖才写）；Merge 以 `.nf-sync-base.json` 为 base 做三向，双方都变时先备份到 `backups/portable/<stamp>/`（`PortableService.cs:15-89`）。落盘：zip、`.nf-sync-base.json`、备份目录。缺口：页面无 try/catch（异常冒泡）；临时目录建在 root 父级且**不删除**（`:91-97`）；无进度、无逐文件明细。

**Backup（`Pages/BackupPage.xaml.cs`）：整目录 zip 与恢复。** Create → `BackupService.Create(%USERPROFILE%/NFStudio)` 输出 `backups/NFStudio-<stamp>.zip`，跳过 `backups/` 子目录（`BackupService.cs:25-38`）；Restore 解到 zip 同级 `restore-<stamp>/`，带越界检查（`:8-23`）。落盘：`backups/*.zip`、`restore-*/`。缺口：无 manifest、不加密、不增量；**恢复不落回原位**；同步打包大目录会卡 UI。注意：这是**另一套备份**，与 IADE 页的 `iade-backup`（`nf-backup/1` manifest + tree 校验）不是一回事（§9.4）。

### 5.4 质量与治理

**Validation（`Pages/ValidationPage.xaml.cs`）：项目校验 + 文本分析/修复 + 风格指纹 + 可选 AI 评审。** Validate → `ProjectValidator.Validate` → **`project-validate`**（`:43-50`）；Analyze → `TextValidationService.Analyze`；Fix → `Fix(Markdown)` 后 `SetText`；Style → `StyleFingerprintService.Analyze`；AI review 需 `AiConfig.IsConfigured`，否则提示离线（`:27-34`）。落盘：Fix 只改内存。缺口：Fix 读 `Markdown` 写 `Text`（与 Outline 同类错位），修完必须 Build 才回到 Markdown；Validate 只接受手输路径；页面默认被审计开关隐藏。

**Review（`Pages/ReviewPage.xaml.cs`，间接可达）：项目评审写回。** Approve/Reject → `ProjectEditor.Review`：校验 reviewer/note、文件存在、JSON object → 调 **`canonical`** 取前像 digest → approve 时 `status=reviewed` 并写 `review{state,reviewer,note,subject_digest}` → 追加 `history{op:"review",at,digest}` → 调 **`project-validate`** → 临时文件 + `File.Move(overwrite)` 原子替换（`ProjectEditor.cs:14-75`）。落盘：原地覆盖 `<项目>.nfproject.json`。缺口：**reject 不改 `status`**（只写 `review.state=rejected`，`:41`），列表仍显示旧状态；写回前不备份前像。

**Ccos（`Pages/CcosPage.xaml.cs`）：CCOS 任务生成/结果导入/人审。** Build → `CcosService.BuildTask` → **`ccos-build-task`**（budget 固定 max_tokens=4000/max_chars=8000），成功后把 task 写到 `<项目目录>/ccos/tasks/<taskId>.json` 并记 `_taskPath`（`:43-50`）；Import 选 result JSON，推导 task 路径后调 **`ccos-import-result`**（`:14-27`）；Approve/Reject 给 result 加 `human_review` 后再校验，成功则原子覆盖 result 文件（`CcosService.cs:36-70`）。缺口：**Import 不设置 `_taskPath`**（`:23` 只算局部变量），所以「先导入结果再评审」必然提示「先导入任务/结果」（`:38`）；`created_at` 无格式校验。

**Security（`Pages/SecurityPage.xaml.cs`，壳层不可达）：注入扫描/脱敏/能力白名单。** `SecurityService.Scan/Redact/Allow` 全本地（`SecurityService.cs:10-34`）：扫描命中 `ignore previous`/`system prompt`/`忽略之前`/`curl https://` 等短语；脱敏邮箱/手机号/`api_key=`；白名单只对 8 个只读 op 返回 true，且 `networkRequested=true` 一律 false。落盘：无。缺口：**不可达**；白名单是核心能力表的硬编码副本，与 `nf-tools.json` 无生成关系；关键词表防不住变形注入；没有「脱敏结果写回正文」的入口。

**Merge（`Pages/MergePage.xaml.cs`）：两个 Markdown 行级合并。** 读左右文件 → `MergeService.Merge` → 写输出（`MergeService.cs:8-30`）。落盘：**直接覆盖目标文件**，无备份、无确认。缺口：朴素对齐（「同步前进直到再次相等」，`:15-26`），插入/删除会错位甚至大段冲突；路径手输；无 diff 预览。

**Incremental（`Pages/IncrementalPage.xaml.cs`）：两份 graph JSON 的增量。** `IncrementalService.Compare` 读两文件 → **`build-incremental`**（`out_dir` 非空才传）（`:13-18`、`IncrementalService.cs:14-34`）。落盘：核心按需写。缺口：路径手输；没有 graph 生成入口；结果原样 JSON，无可视 diff。

**Migration（`Pages/MigrationPage.xaml.cs`，壳层不可达）：schema 迁移。** Plan → **`migrate-plan`**；Apply 要求先有计划并勾选「不可逆」，读文档 JSON 调 **`migrate-apply`**（`:13-29`、`MigrationService.cs:13-35`）。落盘：页面不写。缺口：不可达；勾选框不构成二次确认；计划与文档没有绑定校验（可拿 A 计划套 B 文档）。

### 5.5 Pack 与配方

**Pack（`Pages/PackPage.xaml.cs`）：Pack 列表与安装。** `PackStore.List()` 扫 `%USERPROFILE%/NFStudio/packs/*/nf-pack.json`（`PackStore.cs:19-42`）；Install 选目录 → `PackInstaller.Install`：校验目录/`nf-pack.json`/id，拒绝同 id 已存在，调 **`pack-verify`**，复制到临时目录再 `Directory.Move` 成 `<packs>/<id>`（`PackInstaller.cs:14-54`）。落盘：`packs/<id>/`。缺口：无卸载/升级/详情/依赖/签名展示；XAML 注释还写着「安装/校验在下一阶段接」，与实现不符（`PackPage.xaml:12`）。

**Recipe（`Pages/RecipePage.xaml.cs`）：只读配方列表。** `RecipeStore.List()` 扫 `recipes/*.json` 取 id/title/version（`RecipeStore.cs:19-40`）。无 op、无执行、无详情。

### 5.6 AI 系（默认离线）

**AI（`Pages/AiPage.xaml.cs`）：行内建议。** 构造按 `AiConfig.IsConfigured` 显示模式（`:11-15`）；Generate 二选一 provider（`OpenAiCompatibleProvider` / `OfflineAiProvider`），上下文取 `Workbench.Text` 前 6000 字符（`:24-31`）；Apply 把建议**追加**到 `Workbench.Text`（`:39-45`）。落盘：无。缺口：无对话历史/选区/diff/撤销；AI 配置不持久化；`AiRouter`/`AiBudgetLedger` 未被 UI 引用（死代码）。

**Translate（`Pages/TranslatePage.xaml.cs`）：翻译/术语/双语对齐/翻译记忆。** 构造按 `#` 切节填块下拉（`:12-19`）；Translate 先查记忆再调 `TranslationService`，成功后 `Remember`（`:21-36`）；单节按 `SectionBox` 取；批量 `BatchTranslationService` 最多 8 节且**不写回**（`:58-67`）；Bilingual 用 `BilingualAligner.Analyze` 出对齐/风格/术语缺失（`:69-74`）。落盘：`translation-memory.json`（上限 500）。缺口：译文永不回写正文；**目标语言与术语提示被拼在同一个参数里**（`:31`：`target + new Glossary().Prompt(...)`）；批量截断无提示。

**Agent（`Pages/AgentPage.xaml.cs`）：计划校验/只读执行。** Check → **`agent-plan-check`**；Execute → **`agent-plan-execute`**（`max_steps=10`），结果 JSON 追加到状态栏（`:13-29`、`AgentService.cs:14-49`）。缺口：`ExecutePlan` **不传 grant**（`AgentService.cs:44-48`），执行边界完全由核心默认决定；页面说明写「不执行 agent」但按钮确实调执行 op，文案与行为不符（`AgentPage.xaml:13`）。

**Style（`Pages/StylePage.xaml.cs`）：阅读字号 + 风格档案 + 风格迁移。** Apply 写 `StyleSettings.ReaderFontSize`（内存，`:52-56`）；Extract/Save/Check 走 `StyleProfileService`，落 `style-profile.json`（`:17-41`、`StyleProfileService.cs:55-59`）；Transfer 需 AI，目标语言硬编码 `English`（`:43-50`）。落盘：仅档案。缺口：档案无 Load/列表/删除；字号 Slider 只影响之后新建的 Reader；`StyleSettings.Theme` 与 Settings 页主题是两套入口。

### 5.7 系统面

**Settings（`Pages/SettingsPage.xaml.cs`）：版本/核心、审计面开关、主题、AI 配置、打开数据目录。** 审计开关 → `AppSettings.SetShowAuditSurface`（写 `settings.json` 并触发导航重排，`:23-24`）；Apply AI 只写静态 `AiConfig`（不落盘，`:26-35`）；Open data folder 用 explorer 打开 `%USERPROFILE%/NFStudio`（`:37-43`）；主题写 `StyleSettings.Theme` 并只改第一窗（`:45-56`）；Refresh 显示核心路径与 ABI（`:58-67`）。缺口：主题不持久化；API Key 无清除/测试；打开目录与 `NFSTUDIO_HOME` 不一致；「隐藏审计面但门禁后台静默跑」在页面代码里**没有对应的后台校验调用**。

**Performance（`Pages/PerformancePage.xaml.cs`）：P0 计时。** 临时目录写 200 段 `input.md`，用现有 client 新建 `ProductionWorkbench` 依次 Import/Build/Export md，`Stopwatch` 计时（`:15-29`）。落盘：`%TEMP%/nf-perf-<guid>/` 与 `out/result.md`，**不清理**。缺口：不重复采样、不分冷热、不输出分位、不可导出对比；失败只显示 `xxx fail`。

**Share（`Pages/SharePage.xaml.cs`）：复制/存 md/本地 SVG 卡。** Copy 写剪贴板（`:51-60`）；Save .md 写 `share/share-<stamp>.md`（`:15-25`）；Save card 调 `ShareCardService.Render`（1080×1080、28 行上限、1200 字截断、可选脱敏/水印）写 `card-<stamp>.svg`（`ShareCardService.cs:11-31`）；Undo 删本会话最后一张。缺口：撤销栈只在内存；SVG 单行 `<text>`，中文不换行会溢出；无 PNG/预览。

### 5.8 页面级横切（所有页面共享的模式）

1. **错误呈现统一为状态栏文本**：`NF-E-xxx: message` 原样拼进 `TextBlock`，无对话框、无「复制详情」、无重试；所有 `async void` 处理器都无 try/catch，异常只进 `workbench-crash.log`（`App.xaml.cs:14-22`）。
2. **偏好几乎都不落盘**：AI 配置、主题、字号、书签、标签、命令历史、分享撤销栈都是内存（`AiProvider.cs:9-16`、`StyleSettings.cs:5-7`、`CommandSupport.cs:3-13`）。真正落盘的只有 `settings.json`（审计开关）、`workbench-layout*.json`、`agent-policy.json`、`agent-runs/last.json`、`export-history.json`、`jobs.json`、`translation-memory.json`、`style-profile.json`。
3. **数据根分裂**：见 §3.2。页面越多，分裂越明显。
4. **页面默认不缓存，唯独工作台例外**：`WorkbenchPage` 已设 `NavigationCacheMode=Required` 且把回滚栈/检查点/选中文档落 `workbench-session.json`；`IadePage` 与其它页仍每次新建，选中项切页即失。

---

### 5.9 V6 新增页面（49 页；全表与分组见 §18）

> §5.1–§5.8 是 12-13 基线 33 页的逐页状态，不是当前页面的全部。V6 新增 **49 个页面**（33→82）在 §18.3 逐页列出：生产单 Orders/OrderDetail、装配视图、组合工作台、域包向导、引用影响、离线包源、对象建模、数据槽位、输入映射、可复算数字、要点、长度预算、陈旧标记、变量声明、样例→做法（Induction）、录制（Recording）、产出回槽（Reflow）、交付形态、同源投影、图文卡片、长文问答、形态一致性、形态模板、形态起步、形态预览、形态投影声明、输入指纹锁、重建验证、影响面、环境指纹、回归集、diff、槽位任务、候选区、AI 动作、上下文、约束包、供应商、本地模型、AI 史料、离线任务包、读集路由、证据缺口、人工确认、统一任务中心、可携带包、我的动作、保护锁。

## 6. IADE 主工作台 `WorkbenchPage`（全量）

位置：`app/windows/src/NFStudio.App/Pages/WorkbenchPage.xaml`（436 行）+ `.xaml.cs`（2,211 行）。支撑类：`WorkbenchLayoutStore`（135 行）、`AgentPolicy`（176 行）、`ProductionWorkbench`（105 行）、`ProductionService`（150 行）、`WorkbenchCodeOps`（45 行）、`AgentService`/`CcosService`。入口：Expert 模式的「工作台」按钮（`MainWindow.xaml:35`），不在 `StudioRoutes` 里（命令面板敲不到）。

页面结构是**三车道 + 顶栏**（`LaneGrid`：左 260 / 分隔 / 中 * / 分隔 / 右 360，`WorkbenchPage.xaml:120-126`）：左「工作区」（导入/搜索/文档/块），中「画布/文档」（模块卡、块正文、标注、claim、装配、结果），右「Agent/检查器」（策略、Agent、计划/运行、ADE 图、证据开关）。三条车道都可浮出为独立窗口。

### 6.1 生命周期与状态

`OnLoaded` 的固定顺序（`WorkbenchPage.xaml.cs:70-93`）：作用域选「全局」→ 读 `workbench-layout.json` → 恢复卡片密度 → 读 `agent-policy.json` → `ApplyLayout()` → `_layoutReady=true` → `ApplyPolicy()` → `Ensure()`（失败只写状态栏并 return）→ 读搜索历史 → 读 `last-asset.txt` → `Refresh()`（文档+统计）→ 若存在 `agent-runs/last.json` 自动恢复上次 Agent 运行 → 若环境变量 `NF_WORKBENCH_CODE_SMOKE=1` 则塞一段 JSON 进 code 模式（冒烟开关）。

状态栏由 `SetStatus` 同时写三处（`LeftStatus`/`CenterStatusBottom`/`RightStatus`，`:103-108`），所以任何一处的文案都等于全局状态。页面**没有** OnNavigatedFrom 钩子，也不把页内状态写盘；唯一跨实例的恢复点是 `agent-runs/last.json`、`last-asset.txt`、搜索历史与布局文件。

### 6.2 布局系统（预设 / 作用域 / 钳制 / 主题 / 原子写）

| 能力 | 行为 | 锚点 |
|---|---|---|
| 三预设 | Simple（左右都折叠、宽度取下限）/ Studio（260+360）/ ADE（240+360），切换即保存 | `WorkbenchLayoutStore.cs:47-69`、`WorkbenchPage.xaml.cs:157-167` |
| 作用域 | `全局` / `项目-<docId>` / `任务-<taskId>`，落 `workbench-layout.json` 或 `workbench-layout-<scope>.json`（scope 只保留字母数字与 `-_`） | `WorkbenchPage.xaml.cs:142-155`、`WorkbenchLayoutStore.cs:73-92` |
| 宽度钳制 | 左 220–320、右 300–480；拖动分隔条实时 clamp，松手保存 | `WorkbenchLayoutStore.cs:30-33,119-127`、`WorkbenchPage.xaml.cs:448-462` |
| 主题 | 页面级 `RequestedTheme`，不写全局、不影响其它页 | `WorkbenchPage.xaml.cs:117` |
| 持久化 | schema `nf-workbench-layout/1`，snake_case + 枚举字符串；tmp 写 + `File.Move(overwrite)`；坏文件/坏 schema/越界一律回退 Studio 默认 | `WorkbenchLayoutStore.cs:94-134` |
| 预设语义 | 只改左右宽度与折叠，不改中间内容；切换立刻 `SaveLayout` | `WorkbenchPage.xaml.cs:161-167` |

### 6.3 卡片形态与密度

`CardFormBox` 四形态：对象带 / 卡片 / 括号带 / 层叠块（`WorkbenchPage.xaml:102-106`）。实现是**同一份内容换四套容器**：四个 Band 只显示一个；切换时改 `CornerRadius/BorderThickness/Padding/MaxWidth/Alignment`（`WorkbenchPage.xaml.cs:204-248`）。`CardDensityBox` 两档（舒适/紧凑）改 Padding 与四个标题字号（`:250-270`）。两种选择都进布局文件（`CompactCards` 字段）。

注意：四形态是**视觉模板**，不是四套交互；四者的「编辑 / 拖给 agent」回调同一对占位方法（`:1036-1055`），点击只写一句「W3/W5 接入…当前不伪造保存/运行」。

### 6.4 三车道浮出（各自行为不同）

| 浮出 | 内容 | 与主的联动 | 关闭行为 |
|---|---|---|---|
| 左（工作区） | 文档 ListView + 刷新 | 选中即改主 `DocList.SelectedIndex`（触发主页面加载该文档） | 恢复宽度与展开 |
| 中（画布） | 可编辑 TextBox（初值 = 当前块正文）+「同步回主编辑器」 | 同步按钮把文本写回 `BlockText`，**仍需主界面「保存块」才落库** | 停靠回中列 |
| 右（Agent/检查器） | 目标输入 + 生成计划 + 生成报告 + 500ms 定时刷新状态/plan/结果预览 | 直接调用主页面同一批方法（`OnAgentPlan`/`OnAgentReport`） | 停靠回右列 |

`Esc` 统一关闭三个浮窗（`:2291-2298`）。浮窗是程序化构造的 `Window`（`new Window{Content=...}`），没有 XAML 资源，主题跟随不到页面。

### 6.5 工作区与导入

| 按钮 | 行为 | 锚点 |
|---|---|---|
| 导入 | FileOpenPicker（md/markdown/txt/json/yaml/yml/csv/html/htm/docx/epub/pdf）→ `iade-import-file` → `Refresh` + 选中新文档 | `:464-481` |
| 文件夹 | `iade-import-folder`，**写死 `recursive:false`**，无递归复选框（IADE 页有） | `:483-499` |
| 示例 | 导入一段 Q3 假数据文本，提示「本地 demo，不是真实研究」 | `:501-511` |
| 分页样本 | 生成 60 段 `NEEDLE paragraph i` 的 md 并导入，用于验证搜索三页 | `:734-750` |
| 三源 demo | 在 `<home>/three-source-demo` 写最小 PDF（`MinimalPdf`，`:844-862`）+ md + html，逐个导入，各建 1 条标注 + 1 条 claim（evidence_refs=block），最后刷新；异常写 `<home>/workbench-error.log` | `:794-840` |
| 修复 | `iade-repair`，读 `rebuilt_blocks`/`missing_objects`/`orphan_annotations`（数组取 Count），刷新后再写状态（顺序为了不被 Refresh 覆盖） | `:515-525` |
| 导出资产 | 输出 `<home>/assets/<yyyyMMdd-HHmmss>`，manifest 路径记到 `last-asset.txt`，manifest 的 sha256 作为 `asset-export` artifact 进 ADE 图；`manifest` 取 `path` 或 `manifest_path` | `:752-779` |
| 验证资产 | 只验 `last-asset.txt` 里记住的那份（不存在就提示先导出） | `:781-792` |

注意：工作台**没有删除文档**入口（删除只在 IADE 页，`IadePage.xaml.cs:202-219`）。

### 6.6 搜索（分页 / 过滤 / 排序 / 历史 / 高亮 / 命中定位）

| 维度 | 行为 | 锚点 |
|---|---|---|
| 每页条数 | 20（`SearchPageSize`），IADE 页是 50 | `:18` |
| 过滤字段 | 全部 / 标题 / 正文 → `field=all/title/text` | `:655` |
| 排序 | 默认 / 标题 → `sort=default/title` | `:656` |
| 历史 | 最多 20 条、去重、最新在前，落 `<home>/search-history.json`；可点选重放、删一条、清空（同时删文件） | `:605-643` |
| 高亮 | 命中项用 `RichTextBlock` 逐段拼接，命中片段加粗 + 金色前景（`HitView`，`:677-705`） | `:668` |
| 上/下一个 | 当前页内循环；到边界自动翻页（下一页取第 0 条，上一页取最后一条） | `:555-579` |
| 命中定位 | 选中命中 → 切文档/块 → 在 `BlockText` 里 `IndexOf` 后 `SelectionStart/Length` 选中 | `:707-726` |
| 回车搜索 | `SearchBox.KeyDown` 直接触发 | `:538-543` |
| 清空 | 清框 + 清游标 + 清列表 | `:527-536` |

### 6.7 块编辑与标注

块：选中 → `BlockText` 显示正文、`BlockMetaText` 显示 blockId（`:973-978`）；保存 → **`iade-update-block`** → 成功后重新 `OnDocSelected` 刷新（`:980-988`）。工作台没有块级撤销/版本。

标注：输入框 + 「添加标注」→ **`iade-annotate`**（默认 `kind=evidence`）→ 清框 + 刷新（`:990-1002`）；列表项显示 `review_status · text`；选中回填输入框（`:1004-1008`）。**更新/删除/人审标注只在 IADE 页**（`iade-update-annotation`/`iade-delete-annotation`/`iade-review-annotation`）。

### 6.8 Claim（工作台特有）

Claim = 「一条可被证据支撑的主张」，与 annotate 分开：

| 操作 | 行为 | 锚点 |
|---|---|---|
| 创建 | 文本优先取 `BlockText` 当前选区；无选区取标注框；再退块正文。证据优先取 `ClaimEvidenceList` 多选（block id），否则解析逗号/分号/空格分隔的 id，再退当前块。→ **`iade-claim-create`** | `:1065-1086` |
| 列表 | 文档级 `iade-claim-list`，显示 `status · text` | `:912-922` |
| 接受/拒绝 | `iade-claim-update`，status = `supported` / `rejected` | `:1136-1147` |
| 语义锚点 | 选中 claim 时用 `span` 或 `sentence_span` 在 `BlockText` 中高亮预览（金色加粗） | `:1095-1120` |
| 选句 | 按 span 选中正文，提示「可继续创建子 claim」 | `:1122-1134` |
| 证据层开关 | 关：隐藏 claim 预览；开：重投影模块图（`include_evidence=true`），并提示「W4 接入 claim 回指」 | `:1057-1063` |

### 6.9 模块卡与图投影

工作台中间有两类模块卡：**文档结构模块**（`ModuleBand`，标题固定「文档结构模块」，元信息「document · N 块 · M 标注」，`:934-935`）与**正式模块**（`FormalModuleBand`，默认内建 `SampleModuleJson` 的 `mod-brief`（`:63`），可「载入模块」换成真实 `nf-module/1` 文件，`:1010-1034`）。

图投影：`RefreshFormalModule` 调 **`iade-workbench-graph`**（参数 `modules`、`include_evidence`、`artifacts`），取 `graph.nodes` 统计总数/annotation 数/claim 数，写进元信息与四形态标题；`claimCount>0` 时状态 `verified · n`，否则 `candidate`（`:941-971`）。图返回的 `graph.digest` 存为 `_adeGraphDigest`，是 ADE 任务 stale 判据（§6.10）。

**未接的是真编辑**：`OnEditModule` 只把焦点移到正文并提示「正式 nf-module 卡片在 W2 接入」；`OnEditFormalModule` 提示「W3 接入 plan/2 后编辑槽位/资产；当前不伪造保存」；两个「拖给 agent」只写「W5 接入计划/执行」（`:1036-1055`）。四形态目前是**同一份只读元数据的展示层**。

### 6.10 ADE（图 / 任务 / 多步 / apply / rollback）

这是 Windows 端最接近「ADE」的部分，全在 `WorkbenchPage`，**没有独立 ADE 引擎**：状态机在 C#，落盘是 trace JSON，真正改数据仍走 IADE op。

**图列表**：`FillAdeNodes` 把 `graph.nodes` 映射成 `AdeNode(NodeId,Type,Label,Ref,Digest)`，列表显示 `type · label`，默认选第一个 `block`（`:1544-1563`）。选中 `artifact/code/dataset/table` 且 `Ref` 文件在 `<home>` 内时，直接读进编辑器并按扩展名进 code 模式（`:1622-1650`）；路径不在 home 下或文件不存在则只显示状态。

**任务**：`OnAdeTask` 生成 `nf-artifact-task/1`：`graph_id=ag_workbench`、`revision=0`、`granularity=block`、`selection=[{node_id,type}]`、`plan=[{op:patch,effect:write,risk:R1}]`，落 `<home>/ade/tasks/<taskId>.json`（`SaveAdeTrace`，`:1889-1933`）。

**多步**：`OnAdeAddTaskStep` 把当前节点 + 当前 `BlockText` 作为一步追加（`:1935-1953`）；`OnAdeApply` 先做 **stale 校验**（任务创建时的 `graph.digest` 与当前不同 → 拒绝并清空任务，`:1958-1964`），再按步序执行：artifact 写文件、claim 走 `iade-claim-update`、block 走 `iade-update-block`；每步 `DiffLines` 入回滚栈；最后把全部 diff 打到 `AdeDiffText`（`:1965-2012`）。

**单步 apply**：artifact → 路径必须在 `<home>` 且存在，直接覆盖文件并压栈；claim → `iade-claim-update` 压栈；block → 生成 `nf-artifact-patch/1`（`base_revision=0`、`base_graph_digest`、`ops=[replace-block]`、`before_digest`、对 patch 整体 sha256 作 `digest`），落 `<home>/ade/patches/<id>.json`，再 `iade-update-block`（`:2013-2080`）；`code/dataset` 节点明确「当前 W6 只对 block/claim 应用 patch」（`:2048`）。

**回滚**：内存 `Stack<AdeRollback>`，逐条 Pop：artifact 写回 before、claim `iade-claim-update`、block `iade-update-block`；栈空提示无可回滚（`:2082-2109`）。**栈不落盘**，切页即失；多步 apply 与单步 apply 共用同一个栈。

**代码面**（同页）：`SetCodeMode` 切 `RichEditBox` + 行号列 + 语言标签 + 「检查」「格式化 JSON」按钮（`:1652-1688`）；RichEditBox 内做关键词/字符串/注释/数字着色（`:1724-1781`），下方 `CodePreview` 另做一份同样的着色（`:1794-1849`）——两套实现同一规则；`HookCodeScroll` 用 `VisualTreeHelper` 找内部 `ScrollViewer` 同步行号滚动（`:1692-1711`）；`OnCheckCode` 走 `WorkbenchCodeOps.Check`（JSON 解析或括号平衡，`WorkbenchCodeOps.cs:30-44`）；`OnFormatCode` 只对合法 JSON 缩进（`:1866-1887`）。

### 6.11 Agent 车道（四级策略 + 计划/执行/断点）

**策略解析**（`AgentPolicyStore.Resolve`，`AgentPolicy.cs:91-126`）：

| 档 | readOnly | granted | denied | 备注 |
|---|---|---|---|---|
| Safe（默认） | 是 | — | run/export/import/edit/audit/ccos/network/system/host/credentials/publish | 审计强制 Off |
| Balanced | 否 | run/export/import/edit/audit/ccos | network/system/host/credentials/publish | — |
| Power | 否 | `*` | — | 需免责声明 |
| Custom | 否 | 自定义清单 | 自定义清单 | 需免责声明 |

危险档未勾免责声明 → 一律**回退 Safe**（`:94-96`）；`ToGrant` 序列化成 `nf-capability-grant/1`（session=`workbench-agent`、actor=`ai/ccos`、`read_only`）。策略落 `agent-policy.json`（tmp + move，`:83-89`）。

**计划**（`OnAgentPlan`，`:1205-1301`）：目标来自右栏输入；上下文取**全部块的文本**拼接（空则退当前块）；`mode` 由策略决定（Safe → `suggest`，其余 `co_pilot`）。若已有手工步骤，就按步骤拼 `nf-agent-plan/1` 并只做 `agent-plan-check`；否则内置单步 `fulltext-search`（R0/read，budget 3/2000/30）。校验通过才启用「执行/执行一步/取消/重试」。

**执行**：`OnAgentExecute` 整计划 → **`agent-plan-execute`**（带 `ToGrant(policy)`），显示 verdict 与事件列表（`:1523-1542`）；`OnAgentStep` 把计划裁成单步、`max_steps=1` 后执行，游标 +1（`:1435-1456`）；取消/继续只切本地开关（`:1458-1521`）。

**断点**：`SaveAgentRun` 写 `<home>/agent-runs/last.json`（plan + cursor + cancelled + saved_at），`OnLoaded` 时自动恢复（`:87`），也可「恢复上次」（`:1469-1490`）。

**自动编排**：`OnAgentAutoPlan` 先清步骤，加 `fulltext-search`，目标里出现「质量/检查/review」时再加 `quality-lite`（`:1363-1391`）。这是关键词启发式，不是规划器。

**手工步骤**：工具下拉 7 个（`fulltext-search/quality-lite/draft-create/graph-validate/canonical/assemble/export`），参数框按 JSON 解析；`assemble/export` 判 `write`/R1，其余 `read`/R0（`:1393-1418`）。

**报告**：`OnAgentReport` 走 `ProductionService.AgentReport` → `draft-create` + **`agent-report-v2`**（带 policy、当前模块、非只读时给 `out_dir`），结果写回 `ResultBox` 与 `PlanList`（`:1338-1361`）。这是「报告写路径」，不是通用自主执行。

**导出结果**：构造一个 `tool=export`、R1 的单步计划，走 `agent-plan-execute`（`:1303-1336`）。

**拖拽**：模块卡 `CanDrag` + `DragStarting` 设 `module_id/module_title` 文本（`:412-417`）；右栏 `AllowDrop`，Drop 后填目标、弹 ContentDialog 确认，再触发报告（`:424-446`）。

### 6.12 装配与交付

`RunAssemble(allSources)`（`:2114-2191`）是工作台的收口：

1. 证据层开时先 `iade-claim-list` 取全部 claims；
2. 文本来源：单文档 = 当前块列表；`三源合并装配` = 遍历所有文档逐个 `iade-open` 取块；
3. `Workbench.Title/SetText` → `Build(claims)` → `draft-create` + **`workbench-assemble-v2`**（`ProductionService.cs:83-106`）；
4. 结果 Markdown 进 `ResultBox`；`LastPlan.steps` 进 `PlanList`（`id · stage · executor · module`）；
5. 若同时有 plan 与 spec，调 **`validate`（L0）**，通过则 `PlanStatus` 显示「plan 版本 · 步数 · 模块数 · 槽位数 · L0 通过 · md digest 前 12 位」，失败显示错误码；
6. `AssembleStatus` 显示「装配 N 字符；未导出」+ 未定位 claim 数。

**检查点**：`运行检查点` 把 `LastPlan` 交给 **`assemble-run`**，`run_dir=<home>/runs/<stamp>`，显示 status 与 next（`:2193-2206`）；`恢复/回滚检查点` 用 `_lastRunDir` 调 **`assemble-resume` / `assemble-rollback`**（`:2208-2224`）。`_lastRunDir` 只是实例字段，切页后「恢复」会提示先运行检查点。

**导出**：格式下拉 md/docx/zip/json；`Workbench.Export` → **`export`**；输出 `<home>/exports/<stamp>`（先 `CreateDirectory`，不踩 §0 第 6 条）；成功后把产物首文件 sha256 作为 `result-export` artifact 重投影图（`:2226-2253`）。

### 6.13 CCOS 派单与结果

`CCOS 派单` → `iade-ccos-task`（文档 + 可选当前块，输出 `<home>/ccos/<stamp>`），只显示任务路径（`:1593-1605`）；`导入 CCOS` → `iade-ccos-import-result`，成功刷新文档（`:1607-1620`）。候选落成标注（`candidate`），人审仍在 IADE 页或工作台的 claim 面完成。

### 6.14 快捷键与顶栏命令

| 键 | 动作 | 锚点 |
|---|---|---|
| Ctrl+S | 保存块 | `WorkbenchPage.xaml:7` |
| Ctrl+Enter | 装配并校验 | `:8` |
| Ctrl+E | 导出 | `:9` |
| Ctrl+F | 聚焦搜索 | `:11` |
| F3 / Shift+F3 | 下一个 / 上一个命中 | `:12-13` |
| Ctrl+Shift+T / A / Z | ADE 任务 / 应用 / 回滚 | `:14-16` |
| F5 | 刷新（历史 + last-asset + 列表 + Agent 运行 + code 冒烟） | `:10`、`:2318-2330` |
| Esc | 关闭浮出 | `:17` |
| Alt+T/A/Z | 顶栏 ADE 按钮访问键 | `:110-112` |

顶栏「命令」按钮是**占位**：`OnCommand` 只写「命令面板在 W1 仅保留入口；W2 接入对象命令」（`:2349-2352`）。「快捷键」按钮弹 ContentDialog 列出全部键（`:2332-2347`）。

---

## 7. IADE 资料页 `IadePage`（全量）

位置：`Pages/IadePage.xaml`（83 行）+ `.xaml.cs`（535 行）。入口：Expert 模式「IADE」。定位：**资料/证据子集**（导入→块→标注→搜索→备份/同步/资产/CCOS/回执），没有装配与交付。

### 7.1 顶栏 16 个按钮（逐条）

| 按钮 | 调用 | 参数要点 | 返回/提示 |
|---|---|---|---|
| 导入文件… | `iade-import-file` | FileOpenPicker 12 种扩展名 | 选中新文档并提示文件名（`:36-51`） |
| 导入文件夹… | `iade-import-folder` | `dir` + `recursive` 复选框 | 「新增/跳过/失败」三数（`:53-69`） |
| 载入示例 | `iade-import-text` | 内建 Q3 文本 | 提示「本地 demo，不是真实研究」（`:71-80`） |
| 刷新 | `iade-list` + `iade-stats` | — | 文档/块/标注（候选/接受/拒绝）（`:96-124`） |
| 修复工作区 | `iade-repair` | — | 「重建 N 块缓存，缺失对象 X，孤儿标注 Y」（`:84-94`） |
| 备份… | `iade-backup` | FileSavePicker `.zip` | 写入所选路径（`:299-313`） |
| 恢复… | `iade-restore` | 选 zip + **ContentDialog 确认** | 「已恢复：文件名」（`:315-337`） |
| 导出同步… | `iade-sync-export` | 存 `.json` | 写入路径（`:445-456`） |
| 导入同步… | `iade-sync-import` | 选 `.json`；默认 `conflict=skip` | 冲突时三选：覆盖冲突 / 保留本地 / 取消（`:458-494`） |
| 导出标注… | `iade-export-annotations` | 存 `.csv`，可限定当前文档 | 写入路径（`:432-443`） |
| 导出资产… | `iade-asset-create` | FolderPicker + 可选当前块 | 显示 `path`（`:401-417`） |
| 校验资产… | `iade-asset-verify` | 选 manifest `.json` | 「资产校验通过」或错误码（`:419-430`） |
| 导出资产目录… | `iade-catalog-export` | 存 `.json` | 写入路径（`:370-381`） |
| 校验资产目录… | `iade-catalog-verify` | 选 `.json` | 「校验通过：N 项」（`:357-368`） |
| 导出 CCOS 任务… | `iade-ccos-task` | FolderPicker + 可选当前块 | 显示任务 `path`（`:383-399`） |
| 导入 CCOS 结果… | `iade-ccos-import-result` | 选 `.json` | 「候选 x/y，冲突 z；均需人审」（`:339-355`） |

### 7.2 三栏与回执

左栏：文档列表（`name · id`）+「删除文档」+ 语义块列表（`[kind] 正文前 120 字`）。中栏：块正文编辑 + 保存块（`iade-update-block`）+ 标注框 + 添加/删除/更新/接受/拒绝（`iade-annotate`/`-delete-annotation`/`-update-annotation`/`-review-annotation`）+ 标注列表 + 搜索（`iade-search`，每页 50，下一页）+ 命中列表（点回文档/块）。

底部 Expander「回执（本机签名）」：`subject_digest`（64 hex，核心校验）+ `operation` + `actor` → 「Create receipt」→ **`iade-receipt-create`**；「Verify receipt…」选 JSON → **`iade-receipt-verify`**。文案明确「本机 Ed25519 签名；不是第三方身份」（`IadePage.xaml:68-80`）。

### 7.3 两页能力对照

| 能力 | WorkbenchPage | IadePage |
|---|---|---|
| 搜索每页 | 20 | 50 |
| 文件夹递归导入 | 固定 false | 复选框 |
| 删除文档 | — | 有（ContentDialog 确认） |
| 修复工作区 | 有 | 有 |
| 标注更新/删除/人审 | — | 有 |
| claim 创建/接受/拒绝/span 预览 | 有 | — |
| 备份/恢复 | — | 有（核心 `iade-backup/restore`） |
| 同步导出/导入 + 冲突弹窗 | — | 有 |
| 资产导出/校验/目录 | 默认目录导出 + 验证最近 manifest | 文件夹选择 + 任意 manifest/目录 |
| CCOS 派单/导入 | 有 | 有 |
| 回执创建/验签 | — | 有 |
| 装配/plan/2/L0/检查点/导出 | 有 | — |
| ADE 图/任务/apply/rollback | 有 | — |
| Agent 策略/计划/执行/报告 | 有 | — |
| 三源 demo / 分页样本 | 有 | — |

结论：**「完整 IADE 功能」在 Windows 上被拆成两页**，任何单页都不能代表 IADE；`app/docs/IADE.md` 的「当前原生 v0」表描述的是 IadePage 这一半，W1–W6 的工作台能力在 `WorkbenchPage`（证据：`results/app/2026-12-12_iade-workbench-w1-w6.md:6-13`）。

---

## 8. 应用服务层（`NFStudio.App.Core`）

### 8.1 服务清单（职责 / op / 落盘 / 使用者）

| 服务 | 职责 | core op | 落盘 | 使用者 |
|---|---|---|---|---|
| `ProductionService` | 唯一直接持有 client 的生产链封装 | `import`/`draft-create`/`quick-assemble`/`workbench-assemble-v2`/`assemble-run`/`-resume`/`-rollback`/`validate`/`agent-report-v2`/`export` | 无（由 out_dir/run_dir 决定） | 几乎所有页面 |
| `ProductionWorkbench` | 窗口级状态机（Title/Text/Markdown/LastPlan/Spec/Meta/Uncited） | 经 `ProductionService` | 无，纯内存单例 | Editor/Import/Outline/Export/Workbench |
| `IadeWorkspaceService` | IADE 数据面编排，统一补 `home` 与 `created_at` | 31 个 `iade-*` + `iade-workbench-graph` | 由 op 决定 | IadePage/WorkbenchPage |
| `IadeReceiptService` + `IadeSigningService` | C# 自实现的回执（BouncyCastle Ed25519） | 无（纯本地） | `<home>/iade/receipts/*.json`、`keys/*` | 只有冒烟测试（§11） |
| `AgentService` | 计划校验/执行 | `agent-plan-check`/`agent-plan-execute` | 无 | AgentPage/WorkbenchPage/CommandPalette |
| `AgentPolicyStore` | 四级策略落盘与解析 | 无 | `agent-policy.json` | WorkbenchPage |
| `CcosService` | CCOS 任务/结果/人审 | `ccos-build-task`/`ccos-import-result` | `<项目>/ccos/tasks/*.json`、原地改 result | CcosPage |
| `ProjectEditor` | 评审写回 | `canonical`/`project-validate` | 原子覆盖 `<项目>.nfproject.json` | ReviewPage |
| `ProjectValidator` | 只读项目校验 | `project-validate` | 无 | ValidationPage |
| `ProjectStore`/`AssetStore` | 读项目与同级资产 | 无 | 只读 | Library/ProjectDetail/Search/Board |
| `PackInstaller`/`PackStore` | 安装/列表 | `pack-verify` | `packs/<id>/` | PackPage |
| `RecipeStore` | 配方列表 | 无 | 只读 | RecipePage |
| `JobStore`/`BoardJobService` | job 台账与执行 | 经 `BatchJobService` | `jobs.json` | BoardPage |
| `BatchJobService` | 批处理（可暂停/取消） | `import`/`draft-create`/`quick-assemble`/`export` | `<outDir>/.nf-batch-manifest.json` | BatchPage/BoardPage |
| `DeliveryService` | 交付包 + manifest + zip | 经 `export` | `deliveries/NF-<stamp>/` + zip | DeliveryPage |
| `PortableService` | 便携包/导入/三向合并 | 无（纯 C# 文件操作） | zip、`.nf-portable.json`、`.nf-sync-base.json`、备份 | PortablePage |
| `BackupService` | 整目录 zip / 解到新目录 | 无 | `backups/*.zip`、`restore-*/` | BackupPage |
| `MigrationService` | 迁移计划/应用 | `migrate-plan`/`migrate-apply` | 由 op 决定 | MigrationPage |
| `IncrementalService` | 图增量 | `build-incremental` | 由 out_dir 决定 | IncrementalPage |
| `ExportHistory`/`ExportVerifier` | 导出历史与产物校验 | 无 | `export-history.json` | ExportPage |
| `TranslationMemory`/`TranslationService`/`BatchTranslationService`/`BilingualAligner`/`Glossary` | 翻译与记忆 | 无（直接 HTTP 到 OpenAI-compatible） | `translation-memory.json` | TranslatePage |
| `StyleProfileService`/`StyleFingerprintService` | 风格档案/指纹 | 无 | `style-profile.json` | StylePage/ValidationPage |
| `SearchService` | 项目/Pack 名称搜索 | 无 | 只读 | SearchPage |
| `OutlineService`/`OutlineSolver`/`OutlineStats` | 大纲重排/预算/节奏 | 无 | 无 | OutlinePage |
| `FindReplaceService`/`MarkdownBlocks`/`BlockStore` | 本地文本编辑与计数 | 无 | 无 | Editor/Blocks |
| `MergeService` | 行级合并 | 无 | 由页面写 | MergePage |
| `SecurityService` | 注入扫描/脱敏/白名单 | 无 | 无 | SecurityPage |
| `CommandSupport`/`CommandPlanCompiler` | 短句路由/组合计划 | `agent-plan-check` | 无（历史在内存） | CommandPalette |
| `StudioRoute`/`StudioWorkspace` | 28 条路由与 9 组 | 无 | 无 | CommandPalette（`StudioWorkspace` 基本未用） |
| `HomePaths` | 唯一数据根解析 | 无 | — | AppServices/Workbench/IADE |
| `WorkbenchLayoutStore` | 布局持久化 | 无 | `workbench-layout*.json` | WorkbenchPage |
| `FeatureRegistry` | 三平台目标矩阵（生成物） | 无 | 无 | 无人引用 |
| `AiProvider`/`AiRouter` | 离线/在线 provider 与预算路由 | 无 | 无 | AiPage/Translate/Style（`AiRouter` 未引用） |
| `ShareCardService` | SVG 分享卡 | 无 | 由页面写 | SharePage |
| `PrintLayoutService` | A4→mm→DIP 尺寸 | 无 | 无 | ReaderPage |
| `StyleSettings`/`AppSettings` | 内存偏好 / 审计面开关 | 无 | `settings.json`（仅审计开关） | 全局 |

### 8.2 死代码与未接线（静态证据）

| 对象 | 事实 | 锚点 |
|---|---|---|
| `IadeReceiptService`/`IadeSigningService` | `AppServices` 构造了，但没有任何页面调用；只有 `NFStudio.App.Core.Smoke` 用 | `AppServices.cs:41`；`tests/NFStudio.App.Core.Smoke/Program.cs:36,75` |
| `BatchService` | 与 `BatchJobService` 同类，UI 未用 | `Core/BatchService.cs` |
| `AiRouter`/`AiBudgetLedger` | 无引用 | `Core/AiRouter.cs` |
| `FeatureRegistry` | 无引用 | `Core/FeatureRegistry.g.cs` |
| `StudioWorkspace` | 只在命令面板构造时 `new`，tabs/back/close 未用 | `StudioWorkspace.cs`；`CommandPalettePage.xaml.cs:11-16` |
| `MarkdownBlocks` + Editor 的块插入处理器 | XAML 无按钮，方法在 | `EditorPage.xaml.cs:46-55` |
| `SecurityService` 白名单 | 与核心能力表无生成关系 | `SecurityService.cs:10-34` |

---

## 9. 与 Rust core 的契约（进程内 C ABI）

### 9.1 三个导出与信封

| 导出 | 签名 | 语义 |
|---|---|---|
| `nf_app_core_abi_version` | `const char* (void)` | 返回静态 `nf-app-core/1`；不分配、不可 free（`ffi.rs:12-15`） |
| `nf_app_core_call` | `char* (const char*)` | 正常/业务错误都返回堆 JSON；`NULL` 只在 panic 兜底或 CString 内嵌 NUL（`ffi.rs:72-97`） |
| `nf_app_core_free` | `void (char*)` | `CString::from_raw` 回收，`NULL` 安全（`ffi.rs:99-107`） |

请求 `{"op": "...", "in": {...}}`；`in` 必须是 object，否则 `NF-E-003`（`ffi.rs:45-53`）。响应 = 信封 + 顶层 `op`：成功 `{ok:true, exit:0, result:{…}, error:null, op}`；失败 `{ok:false, exit:N, result:null|report, error:{code,message,fix,path?}, op}`（`error.rs:99-149`）。CLI 响应不带 `op`，这是两面唯一差异（`cli.rs:38-46`、`app/docs/CLI.md:180`）。

canonical：UTF-8 无 BOM、键序固定、禁浮点；跨边界传 canonical 字节，所以 C# 不关心字段顺序（`app/docs/CONTRACT.md:51-57`）。`CoreResponse.Parse` 只按名字取值，缺 `ok` 默认 false、缺 `exit` 默认 1（`CoreClient.cs:16-27`）。

退出码：0 成功（含 warn）；1 校验失败（必须带 `nf-validate-report/1`）；2 用法/IO；3 拒绝（策略/未知/超限/版本，fail-closed）；4 环境缺失（含 `NF-E-005`、`NF-VAL-005` L2 不可用、`NF-EXP-004` PDF）。`CONTRACT.md:70-80` 是冻结源。

一处会让端壳误判：`exit=N≠0,1` 且 `result` 非空时，信封是 `ok:false, error:null`（`ops/mod.rs:362-368`），C# 只能显示「核心返回失败（exit=N）」（`ProductionWorkbench.cs:103-104`）。

### 9.2 op 面（12-13 快照 164 名，按域；现 855 名）

| 域 | op（去重计数） | Windows 是否调用 |
|---|---|---|
| 导入/嗅探/切片 | `import`、`import-sniff`、`map-suggest`、`zero-slice`、`layout-import`、`sdir-import/-validate/-diff/-merge/-fuse/-repair/-export/-load`（13） | 只用 `import`（且不含 docx/pdf/epub/html） |
| 草稿/块/编辑 | `draft-create`、`draft-block-op`、`draft-diff`、`draft-to-spec`、`suggestion-apply`、`outline-suggest/-apply`、`variant-build`、`draft-merge`、`quality-lite`、`reader-render`、`block-plan`、`block-incremental`、`edit-append`、`edit-replay`（15） | `draft-create` |
| IADE 数据面 | `iade-*` 32 个（导入 3、列表/打开/统计 3、块 2、标注 5、claim 3、搜索 1、备份/恢复 2、同步 2、回执 2、资产/目录 4、CCOS 2、repair 1、workbench-graph 1；另有 `iade-annotations` 未被 Windows 调用） | 31 个 |
| 搜索/召回 | `iade-search`、`fulltext-search`、`module-recall`、`reuse-index`、`reuse-impact`（5） | `iade-search` |
| 装配/图/协议 | `assemble`、`quick-assemble`、`workbench-assemble-v2`、`assemble-run/-resume/-rollback/-inspect`、`graph-validate/-compile/-typecheck`、`recipe-compile/-validate`、`protocol-validate/-render`、`spec-validate`、`prompt-compile`、`fragment-validate`、`compose-validate/-render/-run`、`contract-compile/-solve/-explain`、`plan-solve/-explain/-replace`（24） | `quick-assemble`、`workbench-assemble-v2`、`assemble-run/-resume/-rollback` |
| 门/治理 | `validate`、`project-validate`、`budget-check`、`migrate-plan/-apply`、`report-fidelity/-a11y`、`extension-list/-verify/-apply`、`preset-list/-apply`、`capability-list`、`cap-check`、`agent-policy-resolve`、`macro-validate/-plan`、`source-add/-verify/-chain-build/-chain-verify`（20） | `validate`、`project-validate`、`migrate-plan/-apply` |
| 导出/构建 | `export`、`export-preset`、`export-profile`、`export-accessible`、`build-plan/-run/-incremental/-journal/-why`、`series-plan`（10） | `export`、`build-incremental` |
| Agent | `agent-plan-check/-execute`、`agent-trace-check`、`ai-plan`、`ai-run-verify`、`agent-report-v2`（6） | 前三个 + `agent-report-v2` |
| CCOS | `ccos-build-task`、`ccos-import-result`（2） | 两个都用 |
| 签名/证据/信任 | `canonical`、`pack-hash/-verify`、`evidence-*`（6）、`trust-root-*`（4）、`license-verify`、`pack-release-create/-verify/-freeze`、`audit-append/-verify`、`claim-add/-verify`（21） | `canonical`、`pack-verify` |
| Pack/更新/同步/便携 | `pack-diff/-merge/-update/-resolve/-lock-verify`、`overlay-apply`、`sync-status/-export/-merge/-apply`、`portable-export/-import/-exit`（14） | 无 |
| 其它 | `template-induce/-migrate`、`schema-induce`（3） | 无 |

Windows 实际调用的 431 个（去重，`\bCall("`；12-13 快照为 51 个。以下旧清单仅留作对照）：`agent-plan-check`、`agent-plan-execute`、`agent-report-v2`、`assemble-resume`、`assemble-rollback`、`assemble-run`、`build-incremental`、`canonical`、`ccos-build-task`、`ccos-import-result`、`draft-create`、`export`、`import`、`migrate-apply`、`migrate-plan`、`pack-verify`、`project-validate`、`quick-assemble`、`validate`、`workbench-assemble-v2`，以及 31 个 `iade-*`（annotate/asset-create/asset-verify/backup/catalog-export/catalog-verify/ccos-import-result/ccos-task/claim-create/claim-list/claim-update/delete-annotation/delete-document/export-annotations/import-file/import-folder/import-text/list/open/receipt-create/receipt-verify/repair/restore/review-annotation/search/stats/sync-export/sync-import/update-annotation/update-block/workbench-graph）。

登记口径：`python scripts/nf_tools.py --check` 报告一致（op **167** / digest `4a77cbf60ae8…`，2026-12-13 实跑）。登记器的 `parse_dispatch` 原先只认 `"a" =>` 单名 arm，`"iade-workbench-graph" | "workbench-graph" =>` 这种别名对整条被跳过；**2026-12-13 已扩成按 arm 收全部名字**，并把两者显式归入 `READ_OPS`（`side_effect=none`，unknown=0）。该文件被 `include_str!` 作为 `graph/2` 的 operation 白名单（`ops/graph.rs:17-33`），所以此前用别名写 plan/2 会判 `NF-ASM-007`；现在别名在册。

### 9.3 Windows 相关实现事实

| 能力 | 实现 | 外部进程 | 锚点 |
|---|---|---|---|
| DOCX 导入（纯文本） | zip 解包 + 正则抽 `<w:p>/<w:t>` | 无 | `app/core/src/iade.rs:296-322` |
| EPUB 导入 | zip 内 xhtml/html 去标签 | 无 | `iade.rs:324-344,278-294` |
| PDF 导入 | 手写解析：`stream…endstream`、ASCII85/ASCIIHex/Flate、ToUnicode CMap、`( )` 与 `< >` 字串；无 OCR | 无 | `iade.rs:501-653` |
| DOCX 导出 | 自写 OOXML（document/styles/sectPr/theme/numbering/页眉页脚）+ zip 固定时间戳 | 无 | `docx.rs`、`ops/export.rs:241-275` |
| PDF 导出 | 不实现，`NF-EXP-004` exit 4，提示走平台打印 | — | `ops/export.rs:106-110` |
| 打印 | 未实现；只有 A4 尺寸计算与预览改宽度 | — | `PrintLayoutService.cs:3-8`、`ReaderPage.xaml.cs:63-77` |
| EPUB 导出 | 单章 XHTML + nav + OPF；图片一律 1×1 PNG | 无 | `build_plan_render.rs:550-602` |
| 位图/图片 | 只有 1×1 占位常量；无位图生成、docx 不嵌图 | 无 | `build_plan_render.rs:6,577` |
| 路径安全 | `\`→`/` 归一；Windows 特有 reparse point/硬链/设备属性判定 | 无 | `fsutil/path_guard.rs`、`iade.rs:30,705` |
| L2 校验 | 唯一外部进程：`NF_APP_L2_CMD`，stdin JSON/stdout issues | 是 | `ops/assemble/validate.rs:75-127` |

块切分规则（决定「IADE 里一段 = 什么」）：按空行（连续两个换行）切；`#` 开头为 heading（1–6 级），三反引号为 code，`>` 为 quote，`- ` 或 `* ` 为 list，其余 paragraph；id = `b_<docid8>-<ordinal>`；改块会把整篇按空行重新拼（原始缩进被规范化）（`iade.rs:145-223`）。

### 9.4 端壳与核心的三处认知分叉（本件最重要的架构风险）

1. 导入能力分叉：`import` 的 `UNSUPPORTED = [html, docx, pdf, ocr, epub, xlsx, pptx]`（`import_ops/sniff.rs:12`、`extract.rs:124-126`），而 ImportPage 的 picker 给了 pdf/docx（§0 第 4 条）；IADE 页走 `iade-import-file` 却能进。同一台机器上「导入 pdf」在三个入口里有两种结论。
2. 产物命名分叉：核心 `result.*`（`export.rs:185,198,234,269`）vs C# `export-<fmt>.<fmt>`（`ExportHistory.cs:43`）；「导出校验」这一层因此是失效的。
3. 能力登记分叉：`nf-tools.json` 不等于 dispatch（缺两个 op），而该清单又是 plan/2 白名单（`ops/graph.rs:17-33`）；Windows 面完全不在 `app_ops.py` 的漂移检查里（`app_ops.py:29-34`）。

附带两处「同名不同义」：备份（IADE 的 `iade-backup` 有 `nf-backup/1` manifest + tree 校验，`BackupService` 只是整目录 zip）与搜索（`iade-search` 是块级全文，`SearchService` 只匹配项目/Pack 的 title/id）。

---

## 10. 数据面与落盘布局

`<home>` = `HomePaths.DataHome()`（§3.2）。IADE 与工作台写在这里：

```
<home>/
  iade/
    workspace.json              # nf-iade-workspace/1：文档/块索引（不复制正文）
    objects/<sha>.txt           # 正文对象（内容寻址）
    blocks/<doc>.json           # 语义块缓存（可重建，iade-repair 的对象）
    keys/                       # 本机 Ed25519 私钥(PKCS8)/公钥(X.509)
    receipts/<id>.json          # 回执（C# 版；核心版也在同一目录）
    assets/<id>/                # 签名资产（content + manifest）
    ccos/tasks/<id>.json        # IADE CCOS 任务
    reviews.json                # 标注人审状态（候选/接受/拒绝）
    claims.json                 # claim 台账（span/sentence_span/evidence_refs）
  workbench-layout.json         # 全局布局；项目/任务作用域为 workbench-layout-<scope>.json
  agent-policy.json             # 四级策略 + 免责 + 自定义清单
  agent-runs/last.json          # Agent 断点（plan/cursor/cancelled/saved_at）
  ade/tasks/<id>.json           # nf-artifact-task/1 trace
  ade/patches/<id>.json         # nf-artifact-patch/1 trace
  search-history.json           # 最多 20 条
  last-asset.txt                # 最近一次导出的资产 manifest 路径
  runs/<stamp>/                 # assemble-run 检查点目录
  exports/<stamp>/              # 工作台导出产物（result.*）
  assets/<stamp>/               # 工作台「导出资产」默认目录
  artifacts/                    # 「挂 artifact」复制的文件
  three-source-demo/            # 三源 demo 的临时输入（pdf/md/html）
  workbench-error.log           # 三源 demo 异常
  workbench-crash.log           # 全局未捕获异常
  settings.json                 # 仅 ShowAuditSurface
```

另一套（硬编码 `%USERPROFILE%/NFStudio`，不认 `NFSTUDIO_HOME`）：`projects/`、`packs/`、`recipes/`、`jobs.json`、`export-history.json`、`translation-memory.json`、`style-profile.json`、`share/`、`backups/`、`deliveries/`、`.nf-sync-base.json`。这是 §15 P1 的双根问题。

### 10.1 schema 一览（谁写、谁读）

| schema | 写者 | 读者 |
|---|---|---|
| `nf-iade-workspace/1` | 核心 `iade.rs` | 核心 / IADE 页 |
| `nf-iade-annotation/1` | 核心（只在返回体，不污染简化索引） | IADE 页 / 工作台 |
| `nf-iade-asset/1` | 核心 `iade-asset-create` | `iade-asset-verify` / 工作台验证 |
| `nf-iade-receipt/1` | 核心 `iade-receipt-create` | `iade-receipt-verify` |
| `nf-artifact-task/1`、`nf-artifact-patch/1` | 工作台（C# 构造，写 `ade/`） | 工作台 apply/回滚 |
| `nf-backup/1` | 核心 `iade-backup` | `iade-restore` |
| `nf-iade-sync/1` | 核心 `iade-sync-export` | `iade-sync-import`（skip/overwrite） |
| `nf-workbench-layout/1` | 工作台 | 工作台 |
| `nf-agent-policy/1`、`nf-capability-grant/1` | 工作台（C#） | `agent-plan-execute` 的 grant |
| `nf-agent-plan/1` | 工作台（内置/手工/自动编排/命令面板） | `agent-plan-check`/`-execute` |
| `nf-batch-manifest/1` | `BatchJobService` | 批处理 Replay / 人看 |
| `nf-delivery/1` | `DeliveryService` | 人看（无校验入口） |
| `nf-portable/1` | `PortableService` | Import/Merge |
| `nf-project/1`（`.nfproject.json`） | `ProjectEditor` 写回 | Library/ProjectDetail/Review |

### 10.2 原子性与确定性

- IADE 内部统一 tmp + rename（`iade.rs:55-62`），`iade-restore` 用目录 rename 换根（`iade.rs:1346-1355`）——在 Windows 上对杀软/句柄占用敏感。
- 通用 `write_bytes` 是裸 `fs::write`（`fsutil/pack_io.rs:119-126`），导出/备份走这条；布局/策略/历史用 C# 的 tmp + move。
- 读侧没有统一校验：`iade-asset-verify` 用 `parent.join(path)` 直接读（`iade.rs:1883-1891`），恶意 manifest 可让核心读任意路径（只影响摘要比较，不写）。

---

## 11. 证据与信任面

### 11.1 两套回执（并存但只有一套在跑）

| 维度 | 核心版（在用） | C# 版（未用） |
|---|---|---|
| op/类 | `iade-receipt-create` / `iade-receipt-verify`（`iade.rs:1572-1700`） | `IadeReceiptService`/`IadeSigningService` |
| 密钥 | `<home>/iade/keys` | 同一目录（`IadeSigningService.cs:23-25`） |
| id | `r_` + sha256(subject+op+actor+at) 前 32 位 | `r_` + `Guid`（`IadeReceiptService.cs:30`） |
| 签名文本 | 核心定义 | 7 字段换行拼接（`:47-54`） |
| 失败码 | `NF-IADE-007` exit 3 | `NF-E-003` exit 2（`:69-74`） |
| 私钥保护 | 只在 Unix `chmod 0600`（`iade.rs:1592-1596`）；Windows 上继承默认 ACL | Windows ACL 收紧到当前用户（`IadeSigningService.cs:94-113`，失败静默） |

页面只调核心版（`IadePage.xaml.cs:520,532`）；C# 版只在 `NFStudio.App.Core.Smoke` 里被跑（`Program.cs:36,75`）。两套共用同一目录意味着谁先生成密钥，另一套就用它；目前不会冲突，因为 C# 版从未被页面触发。风险是「有人把 C# 版接上 UI」时会变成两套签名与两套错误码。

### 11.2 资产与目录

- `iade-asset-create`：选中块 → 资产目录 + `content` + `manifest`（`nf-iade-asset/1`，含公钥、`license_status=needs-review`）；`iade-asset-verify` 逐文件摘要 + 内嵌公钥验签。
- `iade-catalog-export/-verify`：资产目录逐项验签（实证：414 bytes 的空目录也能通过，显示「0 项」，`results/app/2026-12-12_iade-native-core.md:132`）。
- `evidence-*`/`trust-root-*`/`audit-*`/`pack-release-*` 这批更强的证据链存在，但 Windows 页面完全没接（§9.2）。

### 11.3 边界（必须写死的三句）

1. 资产签名/目录签名/公钥指纹都是本机公钥，不是第三方身份背书（`app/docs/IADE.md:81`）。
2. 许可字段由用户声明，不做法律审查（`license` 仍是 `needs-review`）。
3. PDF 只做文本层抽取；扫描件明确失败，不伪造 OCR（`iade.rs:596-598`）。

---

## 12. 能力台账三方校准（读者该信哪一份）

### 12.1 三份台账其实回答三个不同问题

| 台账 | 生成方式 | 它回答的问题 | 能不能当现状 |
|---|---|---|---|
| `app/fixtures/app/features.json` → `APP_FEATURES.md` | 作者/协作者手写格子状态，脚本只做汇总渲染 | 「这个模块的 MVP/V1/V2 做到哪一档」 | 只能当**声明**；`done` 才表示有探针 |
| `app/fixtures/app/platforms.json` → `PLATFORM_MATRIX.md` | `app/scripts/app_platforms.py` 由 features.json + native.json + native_full.json 生成 | 「每格三端当前状态 + 加权分」 | 可以当**现状上界**：`full` 的判据只是 evidence 路径存在（`:64-76`） |
| 同上 → `FeatureRegistry.g.cs`（C#） | `app/scripts/gen_native_registry.py` 取 `target` 字段 | 「三端的目标形态」 | **不能**当现状 |

关键机制（`app/scripts/app_platforms.py:77-93`）：`target` 是**写死的**——`windows: full`、`macos: full`、`android: full if current_android != none`、`cli: partial`。所以 `FeatureRegistry.g.cs` 里 38 个模块的 Windows 列全是 `full`，这不是证据，是愿望。

当前状态的真实算法（`:56-76`）：先看 `native_full.json` 里该模块该级别是否列了**存在**的证据文件 → `full`；否则看 `native.json` → `partial`；否则 `none`。分数按 `MVP=1 / V1=2 / V2=4` 加权（`:96-106`，满分 266），`full_count` 要求三个级别都 `full`（`:109-110`）。

### 12.2 三个数字的对齐结果

| 口径 | 数字 | 含义 |
|---|---|---|
| `APP_FEATURES.md:10` | 38 模块 / 114 格：done 15、code 92、author 7 | 手工声明的格子状态 |
| `PLATFORM_MATRIX.md:49-54` | Windows 分 **191.5**；Win 全 `full` 模块 **16/38**；上限 266 | evidence 路径算出来的加权分 |
| `FeatureRegistry.g.cs:11-48` | Windows 38/38 `full` | 硬编码目标，不是现状 |
| 本件 §5–§7 的代码清点 | 33 页、51 op、2 个 IADE 页 | 静态实现面 |

结论：**引用 Windows 现状时，用 `PLATFORM_MATRIX` 的 16/38 与 191.5，并注明「上界」**；引 `FeatureRegistry` 等于把目标当成绩。191.5 本身也偏乐观——它的判据是「证据文件存在」，而 §5 里大量页面只是有代码（例如 `PortablePage` 有实现但壳层不可达，仍被 `native_full.json` 计为证据）。

### 12.3 与其它文档的冲突（逐条裁决）

| 文档说法 | 代码/证据 | 裁决 |
|---|---|---|
| `app/docs/IADE.md:35-37`：plan/2、assemble、门、交付、资产回库「在 IADE 内未接入」 | `WorkbenchPage` 已接 `workbench-assemble-v2` → plan/2 → `validate L0` → `assemble-run` → `export`（§6.12），2026-12-12 W3 记录 | **文档落后**：装配/门/交付已接在工作台，未接的是「统一视图/粒度/模块精细编辑/资产回库到装配链」 |
| `app/docs/PARITY.md:11`：原生 WinUI 骨架「未构建验证」 | 2026-12-12 MSBuild Release 生成成功 + 发布目录启动 PASS + WorkbenchSmoke 多模式 PASS（`results/app/2026-12-12_iade-native-core.md:117-142`、`2026-12-12_iade-p2-check.md`） | **文档落后**：应改为「原生已构建/点验，未签名」 |
| `app/docs/PARITY.md:11`：MSI 0.4.0 未签名 | MSI 来自 `app/desktop`（Compose），不是原生链（`2026-12-12_iade-win-mac-finish.md:36-38`） | **口径混淆**：MSI 只能证明 Compose 参考包，不是原生发布面 |
| `app/windows/README.md:3`：未安装 .NET SDK、WinUI 未验证 | 仓库有 `bin/obj`、`dist/win-x64` 74 文件、8 个测试工程、`publish.ps1` | **文档过期** |
| `app/core/README.md`：op 数量与「docx/pdf 未实现」 | docx 导出、docx/epub/pdf 导入均已实现（§9.3） | **文档过期** |
| `app/docs/APP_FEATURES.md:3`：三端 `platforms` 仍为 unknown | `platforms.json` 已有 android/windows/macos/cli 四列 | **文档过期**（或指另一字段） |
| `results/app/IADE_LEDGER.md:21,24`：N2「三项点验待」、N4「自包含待部署」 | `2026-12-12_iade-p2-check.md:5` 已记三项 PASS（资产导出为默认目录，不是选择器）；自包含仍崩 | **台账不同步**：N2 该改成「选择器仍红，其余 PASS」；N4 仍准确 |

---

## 13. 验证入口（测试、冒烟、脚本、门禁）

### 13.1 八个测试工程

| 工程 | 类型 | 覆盖 | 可复跑 | 已知状态 |
|---|---|---|---|---|
| `NFStudio.CoreClient.Tests` | xUnit | 信封解析（ok/err）2 条 | `dotnet test app/windows/tests/NFStudio.CoreClient.Tests` | 工程内**只有** 2 条断言；本机 testhost 起不来（`Win32Exception(5) 拒绝访问` 于 `OpenProcess`，2026-12-13 复核），同两条断言由 `CoreClientSmoke` 本地覆盖 |
| `CoreClientSmoke` | 控制台 | ABI 非空 + `capability-list` | `dotnet run --project …` | 需 core dll；CI 跑 |
| `NFStudio.App.Core.Tests` | 控制台 | 布局 clamp/roundtrip、Agent 策略 | 同上 | 纯托管；不进 CI；`AssemblyName` 与 Smoke 同名，会互相覆盖 bin |
| `NFStudio.App.Core.Smoke` | 控制台 | 布局、策略、C# 回执验签（含跨 home 验签失败） | 同上 | 纯托管；CI 跑但**不设 `NF_CORE_DLL`**，core 段整段跳过（`.github/workflows/app-native.yml:50-51`） |
| `NFStudio.AiSmoke` | 控制台 | 离线 provider / 路由 | 同上 | 不联网 |
| `NFStudio.UiSmoke` | UIA 驱动 | 27 个导航项 + 页面标记 + shell/导入/装配，失败即 exit 3（83 个 Check 调用位点） | 需真实桌面 + 已构建 exe | 2026-12-13 重写：路径按仓库根解析、`NF_UI_EXE/NF_UI_CONFIG/NF_CORE_DLL` 可覆盖；本机 Release 52 项全 ok |
| `NFStudio.WorkbenchSmoke` | UIA 驱动（**新 Workbench**） | 五种模式：`minimal`、`core`（W1–W5）、`code`、`agent`、`p2` | 需真实桌面 + Debug exe + core dll | 断言见 §13.2；不进 CI；p2 的修复判据过弱（重建 0 也 PASS，`NFStudio.WorkbenchSmoke/Program.cs:165`） |
| `NFStudio.IadeSmoke` | UIA 驱动（**旧 IadePage**，Release/x64） | 文件/文件夹选择器、修复、搜索下一页 | 需真实桌面 | 2026-12-13 09:39 四项全 FAIL（`.nf-logs/iade-smoke/run.log:56,60,62,106`）；README 自认未跑通（`:5`） |

### 13.2 WorkbenchSmoke 的断言（可直接当验收清单）

`dotnet run --project app/windows/tests/NFStudio.WorkbenchSmoke -- <mode>`：

| 模式 | 断言 | 退出码 |
|---|---|---|
| `minimal` | 打开「工作台」，`WorkspaceTitle` 出现 | 3 = 标题缺失 |
| 默认（无参） | 示例导入 → `FormalModuleMeta` 含 `mod-brief`；加 claim；证据开关后元信息含 `claim`；Agent 生成计划/执行；装配后 `AssembleStatus` 含「装配」且 `PlanStatus` 含 `L0`；三预设标题依次正确；三源 demo 状态含「三源 demo」 | 4/5/6/9/10/11/12/13/14 |
| `core` | 上面跑到装配即停（`PASS core: W1-W5`） | 同上 |
| `code` | 设 `NF_WORKBENCH_CODE_SMOKE=1` 启动，2.5 秒后进程仍存活即 PASS | 40 = 崩溃 |
| `agent` | 目标 + JSON 参数 → 加一步 → 生成计划（状态含「计划已校验」）→ 执行（含「执行 pass」） | 30 |
| `p2` | 分页样本 → 搜索 NEEDLE → 三页文案 `1-20/21-40/41-60` 且末页含「末页」；删块缓存后修复含「修复：重建」；导出资产含「资产已导出」；验证含「资产验证通过」 | 20/21/22/23 |
| `print` | 打开 Reader → 点 Print… → 等系统打印窗口（标题含「打印」）→ 读 `print-trace.log`，要求含 `paginate pages=` 与 `paginate-event` | 40/41/42/43 |

环境变量：`NF_WORKBENCH_EXE`（缺省按 `bin/x64/Debug` → `bin/x64/Release` → `bin/Debug` 顺序取第一个存在的 exe，避免误跑旧产物）、`NF_CORE_DLL`（默认 `app/core/target/release/nf_app_core.dll`）、`NFSTUDIO_HOME`（每次删掉重建 `.nf-logs/workbench-smoke-home`）。

判据强度提醒：p2 的「修复」只要求状态含「修复：重建」，「重建 0 个」也会 PASS（`NFStudio.WorkbenchSmoke/Program.cs:165`）；2026-12-13 09:59 那份日志就是重建 0 仍 PASS（`.nf-logs/iade-smoke/p2-2026-12-13-0959.log:7-9`）。引用 p2 时请连同「资产导出走默认目录、不是文件夹选择器」一起写。

### 13.3 复跑脚本

```powershell
# 全量工作台冒烟（core + code + agent + p2 + minimal）
powershell -File scripts/verify_workbench_full.ps1   # 无 pwsh 也可；有 pwsh 等价
# 只跑 P2（分页/修复/默认目录资产 + manifest 校验）
powershell -File scripts/verify_p2_iade.ps1
# 单跑某一个模式
dotnet run --project app/windows/tests/NFStudio.WorkbenchSmoke -- p2
powershell -File app/windows/publish.ps1       # 出 app/windows/dist/win-x64
```

历史证据：`scripts/verify_workbench_full.ps1` 在 2026-12-13 记录 PASS；`verify_p2_iade.ps1` 记录 PASS 并复核 manifest（`results/app/2026-12-12_iade-p2-check.md:9-17,62-67`）。**2026-12-13 复跑**：`powershell -File scripts/verify_workbench_full.ps1` → core/code/agent/p2/minimal 五段全 PASS（minimal 用的是 `bin/x64/Debug` 当前构建）。

### 13.4 与仓库门禁的关系（重要）

- `verify.sh` 中 **0 处**引用 `app/windows`（唯一含 `app/` 的命中是 check13 的一句注释）；`app/gates` 只在白名单里提到 `app/scripts/sign_windows.ps1`；`app/tests` 无任何 Windows 用例。也就是说：**Windows 原生面没有 verify.sh 级的门禁**，常驻验证只有 CI 的 `app-native.yml`。
- CI（`.github/workflows/app-native.yml`）只跑 4 个：`NFStudio.CoreClient.Tests`、`CoreClientSmoke`（显式给 `NF_CORE_DLL`，`:44-47`）、`NFStudio.AiSmoke`、`NFStudio.App.Core.Smoke`（**不给** `NF_CORE_DLL`，`:50-51`，所以后 140 行 core 集成断言在 CI 永不执行），再 MSBuild 构建 + `package_winui_msix.py` 打未签名 MSIX 上传。`IadeSmoke`/`UiSmoke`/`WorkbenchSmoke`/`App.Core.Tests` 完全不进 CI。
- `app/scripts/app_ops.py` 产出的是**移动端可达面**（只扫 android/desktop/cli，`app_ops.py:29-34`），不覆盖 Windows；Windows 的 op 漂移改由 `app/tests/test_windows_ops_registered.py` 覆盖（扫 `app/windows/src/**/*.cs` 的 `Call("op")`，要求全部在 `nf-tools.json`）。**2026-12-13 新增**：51 个 op 全部已登记。
- **`app/docs` 与文档门禁的关系**（本件实测）：`doc_markers` 不在 `verify.sh` 里，而是 `nf release-gate` 经 `verify_report` 调 `doc_hygiene.check_markers`，只检查固定清单（`REQUIRED_DOCS` 46 件、`INSTRUCTION_DOCS` 35 件，`doc_hygiene.py:93-167`）；清单里没有任何 `app/` 路径。check20/27/34/53/57/40 的扫描面也都不含 `app/docs`。**唯一会管到本件的是 check33 子扫描 9「编码卫生」**（FAIL 级、全仓仓库件：UTF-8 无 BOM、LF、JSON 无重复键、无隐形同形字符、无禁用外部平台名，`text_hygiene.py:199-268`）。
- 门禁现状（本件只读复核，未跑全量 `verify.sh`）：`python scripts/nf.py approve --verify` → exit 1，唯一红项是 `protocol/conformance_report.json` 的批准已失效；`protocol/verification_report.json` 的 `built_for_date` 仍是 2026-11-15（`:2`），而当前 `workflow_policy.scan` 已有 22 条未钉 SHA 的 issue（`app-native.yml` 占 8 条）。所以「机器门禁全绿」这句话现在不成立，本件也不这么写。

---

## 14. 构建、分发与发布状态

### 14.1 工程与构建事实

- `NFStudio.sln` 只含 `CoreClient`、`App`、`CoreClient.Tests` 三个工程（`NFStudio.sln:5-10`）；`App.Core` 与 7 个冒烟工程都不在 sln 里，只能单独 `dotnet run`。
- `App` 目标 `net8.0-windows10.0.19041.0`，最低 `10.0.17763.0`，`UseWinUI=true`、`WindowsPackageType=None`、`AppxGeneratePriEnabled=false`（`NFStudio.App.csproj:4-11`）。
- 构建后 `CopyCoreNative` 在 `app/core/target/release/nf_app_core.dll` 存在时复制到输出目录（`:22-24`）；`publish` 目标不会跑 AfterBuild，所以 `publish.ps1` 手动补拷（`publish.ps1:67-77`）。
- 版本号以 `EmbeddedResource` 嵌入（`:26`）。

### 14.2 发布命令（唯一已验证路径）

```powershell
cd app/core; cargo build --release --offline      # 先产 nf_app_core.dll
powershell -File app/windows/publish.ps1          # 输出 app/windows/dist/win-x64（框架依赖）
# CI 的另一条：打未签名 MSIX（package_winui_msix.py + makeappx pack /o）
python app/scripts/package_winui_msix.py --app-dir app/windows/src/NFStudio.App/bin/x64/Release/net8.0-windows10.0.19041.0 --out app/windows/build/NFStudio-0.4.0.msix --version 0.4.0.0 --core app/core/target/release/nf_app_core.dll
# 产物清单与闸
python app/scripts/release_artifacts.py --dir app/windows/dist/win-x64 --out app/windows/dist/RELEASE-ARTIFACTS-win-x64.json
python app/scripts/release_gate.py --manifest app/windows/dist/RELEASE-ARTIFACTS-win-x64.json --allow-unsigned
```

三个「为什么」（都写在 `publish.ps1:3-11`，是踩过的坑）：

1. WinUI 3 不支持单文件自解包，发布物只能是可整目录拷走的文件夹；
2. 不能用 `dotnet publish -r win-x64`：会触发 MrtCore PRI 生成，依赖 VS 的 `Microsoft.Build.AppxPackage.dll`，dotnet SDK 缺任务直接 MSB4062；必须用 VS 的 MSBuild `-t:Publish`；
3. 自包含（`-SelfContained`）形态启动即崩（0xC000027B / Microsoft.UI.Xaml.dll），默认关闭，发框架依赖形态，目标机需已装 Windows App Runtime 1.7。

发布目录必须手工补两类文件，否则启动即崩：`nf_app_core.dll`，以及 `*.xbf`（含 `Pages/*.xbf`）——编译后的 XAML 只在 bin 里，publish 不带（`publish.ps1:67-77`）。

### 14.3 当前分发物

`app/windows/dist/win-x64`：74 文件 / 52.4 MB，框架依赖。主要构成：`Microsoft.Windows.SDK.NET.dll` 24.9 MB、`nf_app_core.dll` 9.8 MB、`Microsoft.WinUI.dll` 7.3 MB、`BouncyCastle.Cryptography.dll` 7.1 MB、`Microsoft.WindowsAppRuntime.Bootstrap.dll`、`WebView2` 相关、`NFStudio.App.Core.dll`。有 Bootstrap 说明是框架依赖而非自包含。

两个必须知道的事实：①`app/windows/dist/` 被 `.gitignore` 的 `dist/` 覆盖，**不入仓**（`git ls-files app/windows/dist` = 0）；②2026-12-14 已用 `publish.ps1` 把 `dist/win-x64` 重发为 **82 文件 / 77.1 MB**（含 33 个 `Pages/*.xbf` 与 `ocr/nf-ocr.exe`），不再指向旧 UI。发布物是框架依赖形态，目标机需 Windows App Runtime 1.7。

**2026-12-13/14 重发（新落点，不动 dist）**：`powershell -File app/windows/publish.ps1 -OutDir .nf-logs/publish-current` → **82 文件 / 77.1 MB**（含 `ocr/nf-ocr.exe` 与依赖），`Pages/` 33 个 xbf（含 `WorkbenchPage.xbf`）、`nf_app_core.dll`；`WorkbenchSmoke -- minimal` 对发布目录 PASS；`release_artifacts.py --dir` + `release_gate.py --allow-unsigned` → `ok:true / signature:unsigned`。脚本在 PS 5.1 可执行（ASCII 注释、`-restore`）。

### 14.4 签名与打包

- `publish.ps1` **不出 MSIX**；MSIX 由 `app/scripts/package_winui_msix.py` 自造 AppxManifest + 三张单色 PNG + `makeappx pack /o`，末尾明确打印 `unsigned`（`package_winui_msix.py:52-96`），CI 把它作为 artifact 上传（`app-native.yml:55-61`）。盘上现在**没有** `.msix` 留存。
- `sign_windows.ps1` 是占位闸门：没有 `signtool` 或证书就 `exit 4` 并打印 OPEN-EXTERNAL，不生成假签名（`app/scripts/sign_windows.ps1:12-21`）。历史自签名 MSIX 的 `Add-AppxPackage` 失败（`0x800B0109` 证书链不受信任；`-AllowUnsigned` 为 `0x80073D2C`），只有 Developer Mode 的 loose register 成功（`results/app/NATIVE_SCAFFOLD-2026-12-09.md:102-130`）。
- `release_artifacts.py` + `release_gate.py --allow-unsigned` 在 2026-12-12 对发布目录跑过（`results/app/2026-12-12_iade-native-core.md:139-142`），结论是「产物哈希对、签名为 unsigned」。
- 仓库里的 `NFStudio-0.4.0.msi`（103,856,070 bytes）来自 `app/desktop` 的 Compose 打包链（`2026-12-12_iade-win-mac-finish.md:36-39`），与 `app/windows` 无关。把它当原生发布证据属于口径混淆。

---

## 15. 缺口与风险（按影响排序）

### P0 · 用户可见的必然失败（2026-12-13 已全部修复，见 §17）

| # | 问题 | 证据 | 影响 |
|---|---|---|---|
| 1 | 导入页选 pdf/docx 必报错（`import` 拒绝），IADE 页同文件可进 | `ImportPage.xaml.cs:38-39` vs `import_ops/sniff.rs:12` | 首屏动手就失败 |
| 2 | 导出目录必须预先存在，页面不建也不给选择器 | `fsutil/pack_io.rs:133-141`、`ExportPage.xaml.cs:71` | 第一次导出必报 out_dir 不存在 |
| 3 | Verify all 永远报缺失（文件名假设错） | `ExportHistory.cs:43` vs `export.rs:185` | 校验面失效 |
| 4 | Export all 无论成败都记 ok | `ExportPage.xaml.cs:62-63` | 台账造假 |
| 5 | CCOS 先导入结果再评审必然提示先导入任务 | `CcosPage.xaml.cs:23,38` | 评审入口半废 |
| 6 | Board 未 Queue 就点 Retry/Replay 会空引用 | `BoardPage.xaml.cs:30-34,59,69` | 崩溃（进全局日志） |
| 7 | Outline/Validation 的应用/修复写 `Text`、刷新读 `Markdown` | `OutlinePage.xaml.cs:19,31`、`ValidationPage.xaml.cs:23` | 点了没反应 |
| 8 | Delivery 某格式失败被 continue，manifest 仍声明该格式且恒返回 Ok | `DeliveryService.cs:27-53` | 交付包内容与声明不一致 |

### P1 · 架构与治理（2026-12-13 修了数据根 / ABI / 不可达页三项，其余仍开）

| # | 问题 | 证据 |
|---|---|---|
| 1 | 两套回执实现（核心在用 / C# 未用，共用密钥目录） | §11.1 |
| 2 | 两套数据根（`HomePaths` vs 硬编码 `%USERPROFILE%`） | §3.2 |
| 3 | 两套备份、两套搜索，同名不同义 | §9.4 |
| 4 | ABI 只展示不校验，版本错配不 fail-fast | `CoreClient.cs:50-57` |
| 5 | 页面不缓存 + 工作台状态无持久层（回滚栈/游标/浮窗/run 目录切页即失） | §5.8（2026-12-13：工作台跨导航+跨进程恢复；其它页与搜索游标/浮窗仍不保） |
| 6 | `nf-tools` 按主名登记、别名不在白名单；Windows 不在 `app_ops.py` 扫描面 | §9.2（2026-12-13 已修：别名入册 167 + Windows 专用 pytest） |
| 7 | Windows 无仓库级门禁（verify.sh/app gates/pytest 均无引用） | §13.4 |
| 8 | 4 个页面不可达（Security/Portable/Migration/Delivery），命令面板 13/28 | §4.3/§4.4 |
| 9 | 多窗口：picker 绑第一窗、主题只改第一窗、窗口列表不清理、Changed 不退订 | §3.4（picker/主题/列表 2026-12-13 已修；Changed 不退订仍开） |
| 10 | `async void` 处理器普遍无 try/catch，错误只剩崩溃日志 | §5.8 |
| 11 | 版本号三处（version.properties / manifest / DeliveryService） | §3.3 |
| 12 | 翻译把术语提示拼进目标语言参数 | `TranslatePage.xaml.cs:31` |
| 13 | 盘上 `dist/` 是 12-12 19:47 旧快照且不入仓（缺 `WorkbenchPage.xbf`，32 vs 33） | §14.3（2026-12-14 已重发 `dist/win-x64`：82 文件 / 77.1 MB、含 `WorkbenchPage.xbf` 与 `ocr/`、启动 PASS） |
| 14 | CI 只盖 8 个项目里的 4 个；`App.Core.Smoke` 在 CI 不给 `NF_CORE_DLL`，core 段永不执行 | §13.4 |
| 15 | `IadeSmoke` 四项全 FAIL，旧 IadePage 的选择器路径长期红 | §13.1 |
| 16 | `UiSmoke` 无真实判据（页面缺失也 `return 0`），`exportSkipped` 是常量 | §13.1（2026-12-13 已重写为 52 项真判据） |
| 17 | `App.Core.Tests` 与 `App.Core.Smoke` 程序集同名，两个工程的 bin 互相覆盖 | §13.1 |

### P2 · 能力缺口（不是 bug，是没做）

- PDF 已内置：核心 `pdf.rs` 生成文本版式 PDF（A4、分页、STSong-Light/UniGB-UCS2-H 预定义 CJK 字体，不嵌字体、无图片），`export --format pdf` 产 `result.pdf`；查看器需支持 Adobe CJK 预定义字体（Edge/Chrome/Acrobat 可用）。Windows Reader 另有**系统打印**（UIA 实跑到打印对话框，trace 证明分页/预览回调；落纸未点验）。OCR 默认用 Windows 自带 `Windows.Media.Ocr`。
- EPUB/HTML 导出已进 `export`：markdown → `sdir-import`（固定 created_at）→ `render_one`，确定性输出 `result.epub`/`result.html`；图片仍是 1×1 PNG 占位。
- L1 门已有入口（工作台「L1 校验」调 `validate` level=L1）；L2 仍依赖外部进程 `NF_APP_L2_CMD`，未配置时 fail-closed（NF-VAL-005）。
- ADE 对 block/claim/artifact/code/dataset 都可 apply（文件类走同一路径守卫）；回滚栈已随 `WorkbenchSessionStore` 落盘（20 层）。
- Agent 只有报告写路径 + 只读/R1 步骤，不是通用自主执行；`AgentPage` 执行时不传 grant。
- claims 引用是块级 + 句 span，`include_evidence` 只影响图投影；没有跨文档 claim 图。
- 统一视图：`iade-workbench-graph` 增 workspace 根、自动模块（# 标题 / 【模块A】）、资产节点（derived_from 回连来源文档）、`granularity` 参数（workspace/artifact/module/block/evidence/asset，digest 仍锚全图）；工作台粒度下拉加 workspace/evidence/asset。缩放式嵌套、文档改名仍未实现。
- 模块精细编辑：正式模块 JSON 对话框保存到 `<home>/iade/modules/<id>.json`（nf-module/1 校验）；文档结构模块编辑标题块走 `iade-update-block` 并重新识别。拖给 agent 后运行/回滚（W5）仍未接。
- 资产回库 provenance：装配成功把 slot→asset(id, sha256 前 12) 写进 `plan.asset_provenance` 与 `<home>/workbench-provenance.json`（不再只留状态栏）。
- `iade-receipt-verify` 名为只读，私钥不存在时会生成并落盘一套新密钥（`iade.rs:1587-1596`）。**已修（2026-12-13）**：改为只读派生公钥，缺密钥报 `NF-IADE-007` 且不落盘；新增 core 测试 `receipt_verify_without_keys_does_not_create_them`。
- `iade-asset-verify` 读侧路径未做相对路径校验（`iade.rs:1883-1891`）。
- IADE 数据面服务（`IadeWorkspaceService`）与 `WorkbenchPage` 在 `app/windows/tests` 里 0 引用，全部靠 UIA；UI provider 一超时就是零覆盖（`2026-12-12_iade-workbench-w1-w6.md:32`）。
- 核心的 Ed25519 私钥在 Windows 上只有默认 ACL：`receipt_keypair` 的 0600 只在 `#[cfg(unix)]` 生效（`iade.rs:1592-1596`）。

### P3 · 文档漂移（本件顺带校准）

- `app/docs/IADE.md:35-37`：装配/门/交付「未接入」已不成立（工作台已接）。
- `app/docs/PARITY.md:11`：原生「未构建验证」已不成立；MSI 一行是 Compose 口径。
- `app/windows/README.md:3`：「未安装 .NET SDK / 未验证」过期。
- `app/core/README.md`：op 数量与「docx/pdf 未实现」过期。
- `app/docs/CLI.md`：`iade-search` 的 `field/sort`、`agent-plan-execute` 的 `grant` 未登记（Windows 正在用）。
- `results/app/IADE_LEDGER.md:21,24`：N2 仍写「选择器/搜索下一页/修复三项点验待」，N4 仍写「自包含形态待部署工程」，未随 2026-12-13 的 p2 PASS 更新（且 p2 只证明默认目录路径）。
- `RELEASE_CHECKLIST.md:33-37`：W1 写「CMP Desktop 构建」、W2 写 MSIX，未纳入 `publish.ps1` + `release_artifacts.py --dir` + `release_gate.py --allow-unsigned` 这条原生发布线。

---

## 16. 附录

### 16.1 关键文件 → 职责

| 文件 | 职责 |
|---|---|
| `app/windows/src/NFStudio.App/App.xaml.cs` | 进程入口、全局异常日志、多窗口 |
| `…/MainWindow.xaml(.cs)` | 两列壳、77 个导航按钮、模式裁剪、Ctrl+K |
| `…/AppServices.cs` | 核心 dll 定位与 62 个服务对象装配 |
| `…/BuildInfo.cs` | 从嵌入资源读版本 |
| `…/Pages/WorkbenchPage.xaml(.cs)` | IADE 主工作台（§6） |
| `…/Pages/IadePage.xaml(.cs)` | IADE 资料页（§7） |
| `…/Pages/*.xaml(.cs)` | 其余 49 页（§18.3） |
| `…/NFStudio.App.Core/ProductionService.cs` | 生产链 op 封装 |
| `…/NFStudio.App.Core/ProductionWorkbench.cs` | 窗口级状态机 |
| `…/NFStudio.App.Core/IadeWorkspaceService.cs` | 31 个 iade op 的编排 |
| `…/NFStudio.App.Core/AgentPolicy.cs` | 四级策略与 grant |
| `…/NFStudio.App.Core/WorkbenchLayoutStore.cs` | 布局持久化 |
| `…/NFStudio.App.Core/WorkbenchCodeOps.cs` | 行级 diff、JSON/括号检查 |
| `…/NFStudio.App.Core/HomePaths.cs` | 数据根解析 |
| `…/NFStudio.CoreClient/CoreClient.cs` | P/Invoke + 信封 |
| `app/core/src/ffi.rs` | C ABI 三导出 |
| `app/core/src/ops/mod.rs` | op 分派（855 名） |
| `app/core/src/iade.rs` | IADE 数据面全部语义（95 KB） |
| `app/core/src/docx.rs`、`build_plan_render.rs` | DOCX / EPUB 渲染 |
| `app/core/src/fsutil/path_guard.rs` | 路径包含性判据 |
| `app/windows/publish.ps1` | 原生发布（唯一已验证路径） |
| `scripts/verify_workbench_full.ps1`、`scripts/verify_p2_iade.ps1` | 冒烟复跑入口 |
| `app/windows/tests/NFStudio.WorkbenchSmoke/Program.cs` | 工作台验收断言（§13.2） |

### 16.2 Windows 调用的 op → 调用点

| 调用点 | op |
|---|---|
| `ProductionService` | `import`、`draft-create`、`quick-assemble`、`workbench-assemble-v2`、`assemble-run`、`assemble-resume`、`assemble-rollback`、`validate`、`agent-report-v2`、`export` |
| `IadeWorkspaceService` | `iade-import-file`、`iade-import-folder`、`iade-import-text`、`iade-list`、`iade-open`、`iade-repair`、`iade-stats`、`iade-annotate`、`iade-update-annotation`、`iade-delete-annotation`、`iade-review-annotation`、`iade-export-annotations`、`iade-update-block`、`iade-delete-document`、`iade-search`、`iade-backup`、`iade-restore`、`iade-sync-export`、`iade-sync-import`、`iade-receipt-create`、`iade-receipt-verify`、`iade-asset-create`、`iade-asset-verify`、`iade-catalog-export`、`iade-catalog-verify`、`iade-ccos-task`、`iade-ccos-import-result`、`iade-claim-create`、`iade-claim-list`、`iade-claim-update`、`iade-workbench-graph` |
| `AgentService` | `agent-plan-check`、`agent-plan-execute` |
| `CcosService` | `ccos-build-task`、`ccos-import-result` |
| `ProjectEditor` | `canonical`、`project-validate` |
| `ProjectValidator` | `project-validate` |
| `PackInstaller` | `pack-verify` |
| `MigrationService` | `migrate-plan`、`migrate-apply` |
| `IncrementalService` | `build-incremental` |

### 16.3 术语

| 术语 | 本件含义 |
|---|---|
| IADE | NF Studio 内 IDE+ADE 统一工作台；Windows 上由 WorkbenchPage + IadePage 两页共同构成 |
| ADE | 产物图/任务/patch/apply/rollback 这一层；本件只描述工作台内的 C# 状态机 + trace JSON |
| claim | 可被证据支撑的主张，带 `span`/`sentence_span`/`evidence_refs` |
| annotate | 块级标注/待核，走 `iade-annotate` |
| grant | `nf-capability-grant/1`，由策略解析出的能力授权 |
| trace | 工作台写到 `ade/` 下的任务/patch JSON，不是核心审计链 |
| 框架依赖 | 目标机需预装 Windows App Runtime 1.7 的发布形态（当前唯一可跑） |

### 16.4 本件取证命令（可复跑）

```powershell
Get-ChildItem app/windows/src/NFStudio.App/Pages -Filter *.xaml | Measure-Object
Get-ChildItem app/windows/dist/win-x64 -Recurse -File | Measure-Object Length -Sum
Select-String -Path app/windows/src/**/*.cs -Pattern Call -AllMatches
Select-String -Path app/core/src/ops/mod.rs -Pattern ops- -AllMatches
powershell -File scripts/verify_workbench_full.ps1   # 无 pwsh 也可；有 pwsh 等价
powershell -File scripts/verify_p2_iade.ps1
```

---

> 本件只记录现状与证据，不构成发布承诺。任何「已通过」结论的复跑入口在 §13；任何「未实现」项在 §15。修改代码后请同步更新对应章节的锚点，而不是只改结论。

---

## 17. 修复记录（2026-12-13，技术债第一批）

本批按 §15 逐条清债，只动 Windows 端与一处核心只读语义；每条都有可复跑的判据。

| 债 | 改动 | 判据 |
|---|---|---|
| P0-1 导入 picker 与 `import` 白名单矛盾 | `ImportPage` picker 去掉 pdf/docx/epub/html；拖放与手输也先拦并提示去 IADE 页 | MSBuild 0 error；文件：`ImportPage.xaml.cs` |
| P0-2 导出目录不存在必失败 | `OnExport`/`OnExportAll` 先校验空路径并 `Directory.CreateDirectory` | 同页；导出前目录不存在也可写 |
| P0-3 Verify all 永远缺失 | `ExportVerifier` 改找 `result.<fmt>`，`ExportVerify` 带 `Path` | `App.Core.Tests` 新增 `verifier finds result.md` / `verifier missing docx`，PASS |
| P0-4 Export all 台账造假 | 逐格式记录真实 `ok/failed` 与错误消息，不再硬编码 | `ExportPage.xaml.cs`；失败会写进状态栏与历史 |
| P0-5 CCOS 先导入结果不能评审 | `OnImport` 回填 `_taskPath` | `CcosPage.xaml.cs`；评审不再必然提示「先导入任务/结果」 |
| P0-6 Board Retry/Replay 空引用 + 卡 UI | 先 `Ensure()`；改 `async` + `Task.Run` | `BoardPage.xaml.cs`；构建通过 |
| P0-7 Outline/Validation 写错状态 | 新增 `ProductionWorkbench.SetMarkdown`；两页改「读装配结果、写装配结果」并提示重装配会覆盖 | `App.Core.Tests` 新增 `set markdown`，PASS |
| P0-8 Delivery manifest 声明未产出的格式 | manifest 增加 `delivered`/`missing`；`Ok = missing.Count==0`；版本号由调用方传 `BuildInfo.Display` | `DeliveryService.cs`、`DeliveryPage.xaml.cs`；`App.Core.Smoke` 交付段 PASS |
| P1-2 两套数据根 | `ProjectStore`/`PackStore`/`RecipeStore` 默认根改 `HomePaths.DataHome()`；Share/Translate/Style/Backup/Settings/Export/Board/Delivery/Portable 页面同步 | `App.Core.Tests` 新增 project/pack/recipe root 断言 + `NFSTUDIO_HOME honored`，PASS |
| P1-4 ABI 只展示不校验 | `AppServices.Ensure` 比对 `nf_app_core/1`，不匹配即释放句柄并给出可执行错误 | `AppServices.cs`；CoreClientSmoke 仍 PASS |
| 发布物刷新 | `publish.ps1` 重发 `dist/win-x64`：82 文件 / 77.1 MB（含 `Pages/*.xbf` 33 个与 `ocr/nf-ocr.exe`）；minimal 启动 PASS | §14.3 |
| P1-9 多窗口 picker/主题/窗口列表 | 新增 `WindowInterop`（按 `XamlRoot.ContentIslandEnvironment.AppWindowId` 取 HWND）替换 24 处 `App.MainWindow`；`App.ApplyTheme` 逐窗应用；窗口 Closed 时移出列表 | 构建 0 error；`grep GetWindowHandle(App.MainWindow)` = 0 |
| P1-8 四页不可达 + 面板死路由 | MainWindow 增加 Security/Portable/Migration/Delivery 按钮（Expert 组）；`StudioRoute` 增三条路由；面板补 4 条映射、删死键 `share` | `MainWindow.xaml(.cs)`、`CommandPalettePage.xaml.cs`；构建通过 |
| P2 回执验签会写密钥 | 核心 `iade-receipt-verify` 改只读派生公钥；缺密钥报 `NF-IADE-007` 且不落盘 | `cargo test --offline --test iade` → **24 passed / 0 failed**（含新增测试） |
| P2 资产校验读侧无路径校验 | `verify_asset_manifest` 先 `validate_rel_path`，越界路径报 `NF-IADE-008` | core 新增 `asset_verify_rejects_path_escape`；`ops_export` 23 passed |
| 能力表漏登记 24 个写 op（IADE/工作台） | `protocol/capabilities.json` 补 `iade-*`/`agent-report-v2`/`workbench-assemble-v2` 的最小能力名（edit/import/export/ccos/evidence/run） | `pytest test_capabilities_map.py` 4 项全过；`test_tool_spec/test_creator_pack` 等 31 项工具面测试通过 |
| `sample-pack-v2` 清单漂移（pack 更新链必红） | 同 `sample-pack`：core `pack-hash` 重算并回填 tree/items | `pack-verify` 两份均 `verdict: pass`；`pytest test_v3_contracts.py` 18 passed |
| 生成物链陈旧（agent-tools / app ops / Android 注册表） | 依次 `nf_tools --write` → `app_ops --write` → `agent_tools --write`，让 `source_sha256` 与 op 数一致 | `app_ops --check` 通过；`test_agent_tools`/`test_app_ops` 通过 |
| xUnit 在本机跑不起来 | 定位为 testhost 对父进程 `OpenProcess` 被拒（环境限制，非用例失败）；不伪造通过，同两条信封断言由 `CoreClientSmoke` 本地覆盖并在 §13.1 注明 | `dotnet test` 仍报 Win32Exception(5)；`CoreClientSmoke` PASS |
| 发布脚本在 PS 5.1 不可执行 | 注释 ASCII 化（UTF-8 无 BOM 被 ANSI 解码会破坏 param 块）+ 补 `-restore`（RID 资产缺失会 NETSDK1047） | `powershell -File publish.ps1 -OutDir .nf-logs/publish-current` → 75 文件 / 52.7 MB；发布目录 minimal PASS；gate ok/unsigned |
| 工作台状态跨进程不保 | 新增 `WorkbenchSessionStore`：选中文档 / 检查点目录 / ADE 回滚栈（20 层上限、坏文件回退、tmp+move）；`OnNavigatedFrom` 与 apply/rollback/checkpoint 时落盘 | `App.Core.Tests` 新增 5 条会话断言 PASS；UI `-- core` PASS |
| IO 密集 handler 无局部兜底 | Share 保存/卡片、Portable 导入/合并、Pack 安装、Workbench 挂 artifact 加 try/catch，失败写状态栏 | 构建 0 warning；UI core/minimal PASS |
| 能力：EPUB/HTML 导出缺失 | `export` 支持 html/epub：markdown → SDIR（固定 created_at）→ `render_one`，写 `result.html`/`result.epub`；schema enum 与 CLI/Windows 导出 UI、Delivery 一并放开 | core ops_export 24 passed（含 zip 结构与两遍一致）；App.Core.Smoke 交付段用 md/json/html/epub 全 ok |
| 能力：L1 门无入口 | 工作台加「L1 校验」按钮，调 `validate` level=L1 并回显结果 | WorkbenchSmoke core 断言 `l1=L1 校验通过（error 0）` |
| 能力：ADE code/dataset 不能 apply | apply/多步 apply 的类型判断扩展到 code/dataset，复用 artifact 的路径守卫与回滚栈 | 构建 0 error；UI core PASS |
| 负面夹具随 schema enum 失效 | `inv-format-unknown.json` 的 `format` 从 `html` 改为 `htmlx`（html 已合法） | schema 正反 + v3 契约 599 passed |
| 收尾：release_gate | 按当前产物重生成 `results/app/RELEASE_ARTIFACTS-2026-12-14.json`（APK/AAB/MSI/dist 四项） | `release_gate --allow-unsigned` → exit 0（unsigned 内部 RC；官方签名仍属作者发布链） |
| 收尾：Android 核心 | 下载 NDK r26d（腾讯镜像）+ rustup 两个 target，用 `build_core_android.sh` 重编 jniLibs；旧 .so 隔离保留 | freshness 1 passed；两 ABI 均 16KB 对齐 |
| 收尾：夹具/守卫 | goldens 用 `bless_golden.py --bless` 按仓库内 fixtures 重算（8 case）；`protocol/check_reads.json` 重生成；Android `AdeLocalScreen` 中文文案迁入 `strings.xml` | golden 16 passed；check_reads 2 passed；ui_strings 1 passed |
| 能力：PDF 产出 | 核心新增 `pdf.rs`：markdown → 文本版式 PDF（A4/分页/STSong-Light，不嵌字体），`export` 支持 pdf；schema/CLI/Windows 导出与交付同步 | `ops_export` 24 passed（PDF 头/页/字体/两遍一致）；生成的 PDF 经 Windows.Data.Pdf 渲染 + `nf-ocr` 识别回「交付验证/这是中文 PDF 渲染测试」，证明中文可渲染 |
| 能力：打印缺失 | Reader 加「Print…」：`PrintPaginator` 分页 → `Microsoft.UI.Xaml.Printing.PrintDocument` + `PrintManagerInterop` 交系统打印栈（含 Microsoft Print to PDF）；保留独立 Preview 按钮 | **UIA 实跑**：`WorkbenchSmoke -- print` 打开「NF Studio - 打印」，trace 记录 `paginate pages=1 / paginate-event / preview page=1`；分页有托管测试。实际落纸/PDF 文件未点验 |
| 能力：OCR 缺失 | 核心 `iade-import-file` 增外部 OCR 适配（png/jpg、PDF 无文本回退）；**默认实现** `app/windows/tools/NFStudio.Ocr`（Windows.Media.Ocr，图片/PDF≤20 页），发布进 `ocr/` 并由 App 自动设 `NF_APP_OCR_CMD` | core iade 25 passed；`nf-ocr.exe` 对生成 PNG 输出 `N F OCR TEST 123`；核心用该 helper 导入同一 PNG 成功；发布 82 文件含 `ocr/` |
| 能力：资产回库 | 工作台「资产入槽」：`AssetLibrary` 扫 `<home>/iade/assets`，核心验签后把正文填进指定槽位，装配经 `inputs` 生效 | core `ops_quick` 11 passed（显式 inputs 渲染出 ASSET BODY）；App.Core.Tests 资产库 2 条；UI core PASS |
| 能力：统一视图/粒度 | 工作台 ADE 图加粒度下拉（9 类）并按 contains/annotates/derived_from 计算深度做嵌套缩进；过滤与排序不改数据 | 构建 0 error；UI core PASS；跨对象统一编辑/缩放未做 |
| CLI 文档缺字段（Windows 正在用） | `CLI.md` 的 `iade-search` 补 `field?/sort?`、`agent-plan-execute` 补 `grant?`；重生成 `nf-tools`（digest 更新）并级联 `app_ops`/`agent_tools` | `nf-tools --check` 一致；工具面 pytest 22 passed |
| `app/core/README.md` 陈旧（20 op / 165 断言 / docx-pdf 未实现 / XML 不解析 / 重复行） | 按当前 dispatch（167 op）、测试面、docx/epub/pdf 导入路径与 export 支持面重写相关段落；删重复的 `project-validate` 行 | 文档与 `nf-tools`/`core/src` 对齐；无残留计数 |
| `app_ops.py` 注释写死 127 op 且未说明 Windows 不在扫描面 | 改为「数量以生成物为准」并注明 Windows 由专用 pytest 覆盖 | 注释与实现一致 |
| `IadeSmoke` README 停留在 12-12 | 改成 12-13 复核：四项 FAIL、失败机理、替代证据（WorkbenchSmoke p2 的默认目录路径）与「选择器仍无自动化证据」 | 文档与 `.nf-logs/iade-smoke/run.log` 一致 |
| 剩余 async void 无逐处兜底（约 30 个） | **策略决定**：全局 `UnhandledException` 显示可见对话框 + 日志（不静默、不拦重入），仅对 IO 热点做局部 catch；不为「每处都 try/catch」而包裹会吞错的空 catch | `App.xaml.cs`；UI core/minimal PASS |
| 测试工程同名互覆盖 | 去掉 `NFStudio.App.Core.Tests.csproj` 的 `AssemblyName=NFStudio.App.Core.Smoke`；两个工程 bin 不再互踩 | 两个工程各自产出 `.Tests.*` / `.Smoke.*`；`dotnet build` 0 warning |
| 冒烟路径写死本机 | UiSmoke 按仓库根解析 exe 并支持 `NF_UI_EXE/NF_UI_CONFIG/NF_CORE_DLL`；IadeSmoke 支持 `NF_IADE_EXE/NF_CORE_DLL`；WorkbenchSmoke 缺省按 x64/Debug→x64/Release→Debug 取当前构建 | 三工程 `dotnet build` 通过；WorkbenchSmoke 复跑 minimal 指向 `bin/x64/Debug` |
| `UiSmoke` 无判据 | 重写为 52 项判定（26 导航 + 26 页面标记 + shell/导入/装配，Validate 默认隐藏也断言） | Release 实跑 52 项全 ok；失败会 exit 3 |
| `pwsh` 在本机不存在，文档命令不可执行 | README/架构文档的 `pwsh -File` 改为 `powershell -File`（有 pwsh 等价） | 本机用 `powershell.exe -File scripts/verify_workbench_full.ps1` 复跑 PASS |
| 台账/清单与证据脱节 | `IADE_LEDGER` N2/N4 改记 p2 PASS 与未签名状态；`app/scripts/RELEASE_CHECKLIST.md` 增 W0 原生绿色目录行 | 两份文档与 `2026-12-12_iade-p2-check.md` 对齐 |
| 治理-op 漂移：Windows 无覆盖、别名不入册 | `nf_tools.parse_dispatch` 扩成按 arm 收全部名字；两个图投影别名显式归 `READ_OPS`；新增 `app/tests/test_windows_ops_registered.py` 扫 C# `Call("op")` | `nf-tools --check` 167 op / unknown=0；`pytest test_nf_tools.py` 7 passed；`pytest test_windows_ops_registered.py` 1 passed；core `ops_graph`/`ops_graph_v2`/`ops_asm` 14/13/22 passed |
| 页内状态跨导航丢失 | WorkbenchPage 设 `NavigationCacheMode=Required`，`OnLoaded` 加一次性初始化守卫，`OnNavigatedTo` 只刷新数据列表 | `WorkbenchSmoke -- minimal` PASS；`-- core` PASS（W1–W5） |
| 未处理异常只落日志、应用直接崩 | `App.UnhandledException` 记录后显示 ContentDialog（写入 `workbench-crash.log`），重入时不拦截，避免死循环 | `App.xaml.cs`；构建 0 error；UI 冒烟可启动 |
| `AppSettings.Changed` 订阅不退订 | 存字段、`Closed` 时退订 | `MainWindow.xaml.cs`；构建通过 |
| 附带：`sample-pack` 清单漂移 | `app/schema/nf-doc.schema.json`、`app/schema/nf-protocol-pack.schema.json` 已改但 hashes 未重算；用 core `pack-hash` 重算并回填 tree/items | `pack-verify` → `verdict: pass`；`App.Core.Smoke` 从「pack install failed」恢复到 `studio-core-smoke: ok` |

### 17.1 本批验证输出（本机实跑）

```text
MSBuild NFStudio.App（Debug x64）           → 0 error / 0 warning
dotnet run NFStudio.App.Core.Tests          → PASS: … + session store（20 层/坏文件回退）+ PrintPaginator（字符/行双上限、不丢行）
dotnet run NFStudio.App.Core.Smoke（带 DLL） → studio-p0-smoke: import→assemble→export ok / studio-core-smoke: ok
dotnet run CoreClientSmoke（带 DLL）         → core-client-ffi: nf-app-core/1 capability-list=ok
dotnet run NFStudio.AiSmoke                 → ai-smoke: ok
cargo test --offline --test iade            → 25 passed; 0 failed（回执只读/资产路径/OCR 适配）
cargo test --offline --test ops_export      → 24 passed; 0 failed（含 html/epub/pdf 导出与确定性）
nf-ocr 读回核心生成的 PDF                 → 交付验证 / 这是中文 PDF 渲染测试。（Windows.Data.Pdf 渲染 + OCR）
cargo build --release --offline             → nf_app_core.dll 9,943,298 bytes
cargo test --offline --test ops_graph       → 14 passed；ops_graph_v2 13 passed；ops_asm 22 passed
python -m pytest app/tests/test_nf_tools.py → 7 passed
python -m pytest app/tests/test_windows_ops_registered.py → 1 passed
python -m pytest 工具面 5 件（nf_tools/app_ops/agent_tools/windows_ops/caps）→ 22 passed
python -m pytest test_capabilities_map / test_agent_tools / test_app_ops → 22 passed
python -m pytest test_v3_contracts.py       → 18 passed
python -m pytest 工具面 8 件（tools/ops/caps/spec/creator）→ 31 passed
仓库编码卫生（text_hygiene.scan）        → 0 issues（8,751 文件 / 0 BOM / 0 CRLF）
verify.sh --checks-only                   → PASS=102 / WARN=3 / FAIL=0（本机无 bash 的 PATH，用 C:/comfyui/Git/bin/bash.exe 跑）
desktop/tests                            → 部分收口：修掉 terminal self_check 识别（子包 re-export）与 248/114→223/110 计数漂移；其余红含仓内缺失的内部档案（docs/完整版样本_叙事样本流P03.md 等），按基线另账
pytest app/tests 全量                    → 1761 passed（Android .so 用下载的 NDK r26d 重编后，native_lib_freshness 转 pass）
Android .so 重编                         → arm64 7.6MB / x86_64 8.3MB，LOAD 对齐 0x4000（16KB），脚本 app/scripts/build_core_android.sh
WorkbenchSmoke -- minimal                   → PASS（IADE · Studio）
WorkbenchSmoke -- core                      → PASS（装配 77 字符 / plan/2 / L0 通过）
WorkbenchSmoke -- code / -- agent           → PASS（内联高亮 / 计划已校验+执行 pass）
WorkbenchSmoke -- p2                        → PASS（1-20/21-40/41-60、重建 1、资产导出+验证）
powershell -File scripts/verify_workbench_full.ps1 → PASS（core/code/agent/p2/minimal 五段）
powershell -File app/windows/publish.ps1 -OutDir .nf-logs/publish-current → 75 文件 / 52.7 MB（含 WorkbenchPage.xbf）
WorkbenchSmoke -- minimal（发布目录）          → PASS
WorkbenchSmoke -- print                        → PASS（printDialog=NF Studio - 打印；trace: paginate pages=1 / paginate-event / preview page=1）
nf-ocr.exe（Windows.Media.Ocr）对生成 PNG      → `N F OCR TEST 123`（exit 0）
nf-app-core iade-import-file + NF_APP_OCR_CMD   → 文档块文本 `N F OCR TEST 123`（exit 0）
release_gate --allow-unsigned（目录 manifest） → ok:true / hashes_ok:true / unsigned
NFStudio.UiSmoke（Release）                  → ui-smoke: ok（26 nav, 26 pages；52 项）
```

### 17.2 本批未修（仍在 §15/§17.3 挂账）

- UI 级（bounded）：约 30 个 `async void` handler 不逐处 try/catch——这是策略选择（全局可见化兜底 + IO 热点局部 catch），不是遗漏；若要逐处状态栏提示，是体验增强而非债。Workbench 的选中文档/回滚栈/检查点目录已跨进程恢复；搜索游标与浮窗仍只在实例内。
- 治理级：`app_ops.py` 仍是移动端可达面（Windows 由专用 pytest 覆盖）；`dist/` 已重发但按设计不入仓。
- 能力级（P2，不是「债」）：PDF 导出/打印/OCR、统一视图/粒度、资产回库。
- 环境级：未在干净目标机（只装 Windows App Runtime 1.7）跑发布目录；未签名；`IadeSmoke` 的旧页选择器自动化仍红。

> 本节的「已修」以 §17.1 的输出为准；没有输出的一律不算修完。

## 18. V6 功能增量（2026-12-15–18）：33 → 82 页

**取证**：git log --stat af341b914..e8472a6ea -- app/windows = **43 commits / 162 files / +28,793 行**（删除 9 行）。本节是功能增量总览：以 commit subject（V6-01–V6-62）+ 当前源码文件/页面 XAML 标题为据，**不是逐项 UIA 实测**；可运行判据仍以 tests 与 §13/§17 为准，V6 新增的功能单点实测哪些尚未复核，本文不写成「已通过」。

### 18.1 规模与结构变化（2026-12-21 重算）

| 项 | 12-13 快照 | 当前 |
|---|---|---|
| 页面 | 33 | **82（+49）** |
| 主窗口按钮 / Navigate 目标 | 28 / 27 | **77 / 76** |
| C# 行 / .cs | 8,123 / 93 | **34,920 / 199**（修补后 34,689 / 202） |
| App.Core 顶层 .cs | — | **111**（新增 51 个 service 类） |
| C# 唯一调用 op | 51 | **431** |
| nf-tools op | 164/167（文档两口径） | **855** |
| Rust .rs | 90 | **173** |

### 18.2 V6 功能分组（commit subject 逐条归纳）

| 组 | V6 编号 | 功能（commit 原词） | 主要新页面/服务 |
|---|---|---|---|
| A 生产单与解释 | V6-01–07、V6-62 | 跨域生产单、装配干跑、装配解释、可满足性预检、从目标倒推生产单、对象地址（稳定链接）、装配视图 | OrdersPage、OrderDetailPage、AssemblyViewPage；ProductionOrderService、AssemblyViewService |
| B 做法资产化与组合 | V6-08–27 | 做法卡、参数表、一键复现包、做法资产化、内容对象与质量预检、数字/对象/数据集/导出接 quantity、参数化域包向导、离线包源、引用影响面、对象建模、数据槽位、输入映射、可复算数字、要点单元、长度预算、陈旧标记、变量声明、样例→做法、录制、产出回槽 | ComboWorkbenchPage、DomainPackWizardPage、PackageSourcePage、ReferenceImpactPage、ObjectModelerPage、DatasetPage、MappingPage、NumberPage、PointPage、LengthPage、StalePage、VariablesPage、InductionPage、RecordingPage、ReflowPage |
| C 同源多形投影 | V6-29–37 | 交付形态注册表、同源多形投影、长文→图文卡片、长文→问答、形态间一致性、形态模板与样例、按形态起步、形态专用预览、形态投影声明 | DeliveryFormPage、ProjectionPage、CardPage、QaPage、ConsistencyPage、FormTemplatePage、StartPage、FormPreviewPage、ProjectionSpecPage |
| D 输入到产物的确定性 | V6-38–44 | 输入指纹锁、重建验证、输入→产物影响面、环境指纹、样例回归集、产物 diff、可变项声明 | InputLockPage、RebuildPage、ImpactPage、EnvironmentPage、RegressionPage、DiffPage、VariablesPage |
| E 受控 AI / CCOS | V6-45–56 | 槽位任务合同、候选区与真源隔离、AI 类型化动作（5 类白名单）、上下文装配单、约束包、供应商能力卡/模型无关路由、本地模型接入、AI 运行史料、CCOS 离线任务包、最小读集路由、证据缺口提示、人工确认点（恒真） | SlotTasksPage、CandidatesPage、AiActionsPage、ContextPage、ConstraintPage、ProviderPage、LocalModelPage、AiLedgerPage、OfflineTaskPackagePage、ReadingSetPage、EvidenceGapPage、HumanConfirmPage |
| F 任务中心/打包/动作/锁 | V6-58–62 | 统一任务中心（持久化/进度/取消/重试/日志/产物/重启恢复）、工作区可携带包、我的动作、保护锁（路径/字段/块/槽锁定）、装配视图（五段链聚合） | TaskCenterPage、WorkspaceBundlePage、MyActionsPage、ProtectionLockPage、AssemblyViewPage |

> 注：V6-57 在这批 Windows 提交里没有独立可见的 commit subject（日志跨度可能由其他域提交），未臆造。V6-01–62 的编号以 commit 为准。

### 18.3 V6 新增 49 页（逐个；页面标题来自 XAML）
- **AiActionsPage** — AI 类型化动作（5 类白名单 / preview / apply / undo / redo / journal 回放）
- **AiLedgerPage** — AI 运行史料（对象为中心 provenance / 追源 / JSON+CSV）
- **AssemblyViewPage** — 装配视图（生产单五段链：输入槽 → 做法 → 运行 → 产物 → 交付）
- **CandidatesPage** — 候选区与真源隔离（candidate batch / diff / accept-reject）
- **CardPage** — 长文→图文卡片（规则切片 / 每卡来源）
- **ComboWorkbenchPage** — 组合工作台（跨域自由组合）
- **ConsistencyPage** — 形态间一致性检查
- **ConstraintPage** — 约束包
- **ContextPage** — 上下文装配单
- **DatasetPage** — 数据槽位
- **DeliveryFormPage** — 交付形态注册表
- **DiffPage** — 产物 diff / 两次装配对照
- **DomainPackWizardPage** — 域包制作向导
- **EnvironmentPage** — 环境指纹
- **EvidenceGapPage** — 证据缺口提示
- **FormPreviewPage** — 形态专用预览
- **FormTemplatePage** — 形态模板与样例
- **HumanConfirmPage** — 人工确认点（恒真）
- **ImpactPage** — 输入→产物影响面
- **InductionPage** — 样例→做法反推向导（V6-12）
- **InputLockPage** — 输入指纹锁
- **LengthPage** — 长度预算
- **LocalModelPage** — 本地模型接入
- **MappingPage** — 数据输入映射表（V6-28）
- **MyActionsPage** — 我的动作
- **NumberPage** — 可复算数字（V6-23）
- **ObjectModelerPage** — 对象类型建模器
- **OfflineTaskPackagePage** — CCOS 离线任务包
- **OrderDetailPage** — 生产单详情
- **OrdersPage** — 生产单
- **PackageSourcePage** — 离线包源（V6-20）
- **PointPage** — 要点单元
- **ProjectionPage** — 同源多形投影
- **ProjectionSpecPage** — 形态投影声明
- **ProtectionLockPage** — 保护锁（锁定槽位）
- **ProviderPage** — 供应商能力卡 / 模型无关路由
- **QaPage** — 长文问答
- **ReadingSetPage** — 最小读集路由
- **RebuildPage** — 一键重建验证（隔离重建）
- **RecordingPage** — 录制为做法（V6-13）
- **ReferenceImpactPage** — 引用影响面 · 谁在用（V6-19）
- **ReflowPage** — 产出→做法回槽向导（V6-11）
- **RegressionPage** — 样例回归集
- **SlotTasksPage** — 槽位任务合同
- **StalePage** — 数据陈旧标记
- **StartPage** — 按形态起步（三步）
- **TaskCenterPage** — 统一任务中心
- **VariablesPage** — 可变项声明
- **WorkspaceBundlePage** — 工作区可携带包

### 18.4 V6 新增的 App.Core 服务（51 个 .cs）
AiActionsService、AiLedgerService、AssemblyViewService、CandidatesService、CapabilityCatalog、CardService、ComboWorkbenchService、ConsistencyService、ConstraintService、ContextService、DataStaleService、DatasetService、DeliveryFormService、DiffService、DomainPackWizardService、EnvironmentService、EvidenceGapService、FormPreviewService、FormTemplateService、HumanConfirmationService、ImpactService、InductionService、InputLockService、LengthService、LocalModelService、MappingService、MyActionsService、NumberService、ObjectTypeService、OfflineTaskPackageService、PackageSourceService、PointService、ProductionOrderService、ProjectionService、ProjectionSpecService、ProtectionLockService、ProviderService、QaService、ReadingSetService、RebuildService、RecipeCardService、RecipeUpgradeService、RecordingService、ReferenceImpactService、ReflowService、RegressionService、SlotTasksService、StartService、TaskCenterService、VariablesService、WorkspaceBundleService。

### 18.5 本次更新没有做的事（不伪造）
- 没有逐页 UIA 跑 V6 的 49 页；本节的「有页面 / 有 service」不等于「已实测通过」。需重跑 NFStudio.UiSmoke / 新 page smoke 才可升级为 A 档。
- §4.1 的导航结构、§5.1–5.8 的 33 页细节、§6/§7、§9.2 的 op 分域表是 12-13 的基线，未在本次逐段重写；V6 增量以 §18 与 §0 的重算数为准。
- dist/win-x64 未重发；V6 后的发布包尚需按 §14.2 重做并复验。