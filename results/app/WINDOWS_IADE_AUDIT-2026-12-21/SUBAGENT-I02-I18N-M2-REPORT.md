# SUBAGENT I-02 I18N-M2 报告 · Orders / Migration / Import / Validation / Settings / Review / Delivery / Export 等页及 Domain/Ui 文案迁入 resw

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：lead 指定的 25 个 App 文件（OrdersPage、MigrationPage、ImportPage、WorkbenchPage.Code、ValidationPage、SettingsPage、ReviewPage、PageUi、DeliveryPage、StalePage.States、SlotTasksPage.States、RebuildPage.States、ProjectDetailPage、MergePage、LibraryPage、ExportPage、ConstraintPage.States、AssemblyViewPage、AppServices、TaskCenterPage、SecurityPage、SearchPage、BlocksPage、AiPage、AgentPage）及对应 Domain UI 文案 `Domain/Ui/PageCopy.cs`、`Domain/Ui/PageStateView.cs`。
- 未 commit；未改 lint 脚本 / lint baseline（文件仍 128，未 `--write`）/ `app/results/GATES.json` / `app/results/SELF_AUDIT.json` / `conftest.py` / 任何 XAML / Rust / CLI。开始前已有的 `GATES.json`、`SELF_AUDIT.json`、`projection_graph.rs`、`test_v6_30_e2e.py` 修改与 untracked 文件未触碰。
- 并发：`i02-i18n-m1` 同时迁其分片；双方约定共享 `.ptc-tmp/i02_g_resw.lock`（O_CREAT|O_EXCL 自旋），锁内重读磁盘、只追加自己的 key / MIGRATED 行 / 自己的测试函数、原子 `os.replace`、保持 LF。最终 resw 与 `test_windows_ux_i18n.py` 为两方合并结果；本报告只登记本人贡献。

## 做了什么

### 1) 计数页面 CJK 字面量 50 → 0（lint 实测 −50）

| 文件 | 迁移前 | 迁移后 | 新增 key |
|---|---:|---:|---:|
| `Pages/OrdersPage.xaml.cs` | 4 | 0 | 3（+ 复用 PageUi_TryAgainLater） |
| `Pages/MigrationPage.xaml.cs` | 4 | 0 | 4 |
| `Pages/ImportPage.xaml.cs` | 4 | 0 | 3 |
| `Pages/ValidationPage.xaml.cs` | 7 | 0 | 8（含 2 个 prompt + 2 个分隔符） |
| `Pages/SettingsPage.xaml.cs` | 3 | 0 | 3 |
| `Pages/ReviewPage.xaml.cs` | 3 | 0 | 2（读取失败复用 PageUi 键） |
| `Pages/DeliveryPage.xaml.cs` | 3 | 0 | 3 |
| `Pages/ExportPage.xaml.cs` | 11 | 0 | 7 |
| `Pages/ProjectDetailPage.xaml.cs` | 2 | 0 | 1 |
| `Pages/MergePage.xaml.cs` | 2 | 0 | 2 |
| `Pages/LibraryPage.xaml.cs` | 2 | 0 | 2 |
| `Pages/AgentPage.xaml.cs` | 2 | 0 | 2 |
| `Pages/SecurityPage.xaml.cs` | 1 | 0 | 1 |
| `Pages/SearchPage.xaml.cs` | 1 | 0 | 1 |
| `Pages/BlocksPage.xaml.cs` | 1 | 0 | 1 |
| **合计** | **50** | **0** | 见下 |

页面走 `UxText.Get` / `UxText.Format`。zh-CN 值逐字沿用旧字面量与拼接顺序（含全角标点、空格、`…`、`·`、`→`、真实换行）；en-US 为手写译文（无 CJK、非空、与 zh 不同、占位符编号一致）。生成文本走整句/片段模板：`Orders_CoreNotReadyFormat`、`Import_SelectedFormat`、`Delivery_GeneratedFormat`/`IncompleteFormat`/`HistoryFormat`、`Export_ExportedFormatsFormat`（`{2}` 为失败格式后缀）、`Blocks_SummaryFormat` 等。

### 2) lint 统计之外但指定的文件也全部清零

| 文件 | 迁移前 CJK 字面量 | 迁移后 | 迁移方式 |
|---|---:|---:|---|
| `Pages/WorkbenchPage.Code.cs` | 3 | 0 | `UxText.Get/Format`，`UxCode_WorkbenchCode_*` |
| `Pages/PageUi.cs` | 3（`Err` 模板） | 0 | `UxText.Format("UxCode_PageUi_ErrorFormat", code, message, fix)` + fallback/检查输入键；旧输出逐字保持 |
| `Pages/StalePage.States.cs` | 2 | 0 | `UxText.Format("UxCode_Stale_ServiceNotReadyFormat", …)` |
| `Pages/SlotTasksPage.States.cs` | 2 | 0 | `UxCode_SlotTasks_ServiceNotReadyFormat` |
| `Pages/RebuildPage.States.cs` | 2 | 0 | `UxCode_Rebuild_ServiceNotReadyFormat` |
| `Pages/ConstraintPage.States.cs` | 2 | 0 | `UxCode_Constraint_ServiceNotReadyFormat` |
| `AppServices.cs` | 6 个片段 | 0 | 改走 **`CoreUxText`**（Core.Tests 链接编译 AppServices.cs，上下文无 App 层 `UxText`）；4 个 `UxCode_AppServices_*` 键 |

- 4 个 `.States.cs` 的 `_svc.Error ?? "请稍后重试"` 统一复用 `UxCode_PageUi_TryAgainLater`。
- `AppServices.cs` 的错误文案：加载核心失败、找不到 dll（含可选尝试路径片段）、ABI 不匹配均整句模板；`Next.Error` 的英文输出一致切换。另把 `Trim('"')` 改为等价的 `Trim((char)34)`，避免 lint 的字面量 regex 被字符字面量错配（行为不变，无测试依赖该写法）。
- `Pages/AssemblyViewPage.xaml.cs`、`Pages/TaskCenterPage.xaml.cs`、`Pages/AiPage.xaml.cs` 原有 CJK 仅在注释，无字面量需要迁，未改。

### 3) 对应 Domain UI 文案（`Domain/Ui`）

| 文件 | 迁移前 CJK 字面量 | 迁移后 | 新增 key |
|---|---:|---:|---:|
| `Domain/Ui/PageCopy.cs` | 6 | 0 | 6（`UxCode_PageCopy_DeliveryTitle/BackupTitle/LibraryTitle/MergeTitle/SearchTitle/SettingsTitle`） |
| `Domain/Ui/PageStateView.cs` | 116 | 0 | 104（`UxCode_PageState_*`），并复用已有 `UxCode_PageState_CoreNotLoaded` 等 17 键 |

- `PageCopy` 6 个属性名/类型不变，改为 `CoreUxText.Get(...)`；运行态由 App 启动时的 `CoreUxText.Lookup = UxText.Get` 提供 zh/en；en 值与旧 `Localization.IsEnglish` 英文逐字一致（`BackupTitle` 保留供 m1 的 BackupPage 使用）。
- `PageStates` 全部工厂文案（OrderDetail / Library / Search / ProjectUnreadable / Rebuild / InputLock / Regression / Stale / Constraint / Reflow / Induction / SlotTasks / DomainPack 草案）改为 `CoreUxText.Get` 的整句 key；`string.IsNullOrWhiteSpace(detail) ? 旧默认句 : detail` 结构、`retry/action` 语义与控件/调用面完全不变。共享重复句复用键（如 `CoreNotLoaded`、`InputLockBindInputsAction`、`ValidationResultMessageFallback`、`DraftMessageFallback`）。
- zh 值逐字保留旧文案（全角标点/空格/英文混排一致）；en 手写译文。

### 4) resw 双语同步（本人 +170 key）

- 追加前 zh/en 各 4318 条 `<data>`；追加后各 4488 条；`UxCode_` 2332 → 2502。
- 新增前缀分布：Orders 3、Migration 4、Import 3、WorkbenchCode 3、Validation 8、Settings 3、Review 2、Delivery 3、ProjectDetail 1、Merge 2、Library 2、Export 7、Search 1、Security 1、Blocks 1、Agent 2、PageUi 6、AppServices 4、Stale 1、SlotTasks +1、Rebuild +1、Constraint +1、PageCopy 6、PageState 104（合计 170）。
- zh/en key 集合相等、无重复 key、不删改既有条目；本任务 170 key 逐条 zh/en 等于键表，en 无 CJK、en ≠ zh、占位符 parity 通过。
- 收尾（m1 也落盘后）全仓：各 4650 条 `<data>`、`UxCode_` 2664，`_ux_code_keys() == _code_refs()` 为 2664 == 2664；本人 170 key 仍全部被引用且双语有效。

### 5) 测试锚点改读 zh resw（未放松断言）

- `app/tests/test_windows_ux_states.py`：新增 `_resw(lang)`；`test_shared_state_model_is_single_source_of_copy` 的 3 条 `Empty("…")` 旧中文锚点改为「工厂体含 `CoreUxText.Get(key)` + zh resw 值逐字等于旧文案」；`test_first_batch_h1_is_user_language_at_runtime` 的 PageCopy 旧中文/英文/`Localization.IsEnglish` 锚点改为 6 个 key 的源码路由 + zh/en resw 逐字断言；第二批 11 条 `Empty("…")` 锚点改为 key 路由 + zh resw 值逐字断言。旧中文字符串与断言数不减。
- `app/tests/test_windows_ux_p2_illustration.py`：LibraryEmpty/SearchInitial/SearchNoHits 三条旧中文锚点改为工厂体 key 路由 + zh resw 逐字值断言。
- `app/tests/test_windows_ux_i18n.py`：`MIGRATED` 追加本人 21 个文件名（15 个计数页面 + WorkbenchPage.Code、PageUi、4 个 States）；尾部新增 `test_migrated_orders_migration_import_validation_settings_review_delivery_copy_routes_through_ux_text`：逐文件资源路由、AppServices/Domain Ui 路由与旧中文不再在源码、AppServices/PageStateView/PageCopy `LITERAL` CJK 0、本人 20 个前缀 key 数量下限 + zh/en 非空/无 CJK/已翻译/占位符 parity。
- 未删除/弱化既有断言；`test_windows_ux_states.py`、`test_windows_ux_p2_illustration.py`、`test_windows_ux_i18n.py` 全部通过。
- Core 测试：`UxStatesTests.Run` 首行原本已有 `CoreUxTextTestCatalog.InstallZh()`（`Program.cs` 顶部也全局安装）；UxStatesTests 的旧 zh 逐字期望（`回到资料库`、`加载`、`未就绪`、`怎么办` 等）经真实 zh resw 校验全部通过，未改 Core 测试文件。

## 验证证据（本机 2026-12-26，最终工作区）

| 检查 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_i18n_lint.py --check`（本人落盘后、m1 落盘前） | `{"ok": true, "xaml_untagged": 0, "cjk_code_literals": 76, "baseline_cjk_code_literals": 128}`，exit 0；本人计数页面 50 → 0，实测 −50（126 → 76）。 |
| lint 收尾快照（m1 全部落盘后） | `{"ok": true, "xaml_untagged": 0, "cjk_code_literals": 1, "baseline_cjk_code_literals": 128}`，exit 0。最后 1 条在 `PerformancePage.xaml.cs`（非本人分片、未触碰）。 |
| `scripts/windows_internal_quality_ratchet.py --check` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`，exit 0。 |
| VS 2022 Community MSBuild Release x64（`NFStudio.App.csproj`，最终一次） | **exit 0，0 警告 / 0 错误**（7.12s 增量；`-p:NuGetAudit=false`；日志 `.ptc-tmp/i02_m2_msbuild.log`）。 |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0 / PASS**，末行 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`（日志 `.ptc-tmp/i02_m2_core_tests.log`）。 |
| 本人直接相关测试 | `test_windows_ux_i18n.py` + `test_windows_ux_states.py` + `test_windows_ux_p2_illustration.py` 40 passed（本人落盘后）。 |
| 31 个 Windows/UX/i18n/v6 typed 静态门文件（20 个 K1/L1 同清单 + orders/slottasks/rebuild/constraint/stale/taskcenter/assemblyview/workbench typed + ux_p2_appearance/ux_p2_illustration/ux_home） | **3628 passed** in 33.11s（m1 落盘后的重跑；日志 `.ptc-tmp/i02_m2_pytest_gates.log`）。 |
| `git diff --check` | 无输出，exit 0。 |
| 收尾回读 | 本人 21 个迁移 `.cs` + PageStateView/PageCopy/AppServices `LITERAL` CJK 0；resw 各 4650 `<data>`、zh/en key 集合相等、UxCode 2664 == refs 2664；本人 170 key 全部被引用且 parity 0 bad。 |

过程如实：构建曾遇 `NU1900`（离线无法取 NuGet 漏洞索引，共享 `project.assets.json` 里被先前还原记为 Error，被 TreatWarningsAsErrors 放大）。用 `-t:Restore -p:NuGetAudit=false -p:RestoreIgnoreFailedSources=true` 刷新 assets（无仓库配置改动），再以 `-p:NuGetAudit=false` 构建成功；期间一次与 m1 并发 MSBuild 撞 `obj\...\StateView.xaml` 访问被拒绝（WMC9999），等其构建退出后重试通过。`i02-i18n-m1` 指出 `Core.Tests` 把 `AppServices.cs` 原样链接编译、该上下文无 App 层 `UxText`，已把 AppServices 全部改走 `CoreUxText`（App 启动已装 `CoreUxText.Lookup = UxText.Get`），MSBuild/Core tests 均通过。

## 遗留 / 设计偏差

- **未迁**：本人页面直接展示的业务服务层错误/状态文案仍为中文（沿用前几轮「对应 Domain」只含 Domain 文案类、`Domain/Ui` 本轮的约定）：`MigrationService`、`TextValidationService`、`ProjectValidator`、`ProjectEditor`、`SecurityService`（3 条 UI 短语；3 个注入检测模式按安全语义保留）、`DeliveryService`、`ProductionWorkbench`、`ProductionService`、`AgentService`、`AgentPolicy`、`WorkbenchCodeOps`、`AiProvider`/`AiRouter`。例外：`StyleFingerprintService`、`ShareSafeText` 由 m1 本轮迁。因此 en-US 下这些 result/error 文案仍可能显示中文；`OrderPageText`（OrderDetailPage 用）同理。
- **未迁**：`Pages/OrderDetail*`、`OrdersPage.ListUx.cs`、`OrdersPage.Screenshot.cs`、`ImportPage.Home.cs` 及 `Domain/Orders/*`（ Orders 领域大量 UI 文案）不在本人分片文件清单内，留待后续。
- 未做真实 WinUI 运行态逐页/切 en 实机走查与读屏器；en-US 为手写译文未经母语审校。
- 未跑 `app/tests` 全量、`test_windows_ux_a11y_global.py` 之外的全量 a11y、v6 e2e（m1 报告提到 `v6_61` e2e 有 2 个与 i18n 无关的 surface-matrix 失败；本人未复跑/未处置）。
- lint baseline 文件仍 128（lead 提到 126；文件与实测起始 126 不一致，未改）；本人未 `--write`，由 lead 收口统一更新。
- 设计偏差：无接口/行为变更。`ValidationPage` 的 AI prompt 有 2 条中文进入 resw（与 L1 AiPage 的 prompt 处理一致），随界面语言切换；`PageCopy` 不再引用 `Localization.IsEnglish`（改由 resw 运行时查表，en 逐字同旧值）。`AppServices.Trim('"')` → `Trim((char)34)` 仅等价的 char 表达，避免 lint regex 错配。

## 本轮触及文件（本人改动）

- 计数页面 15：`app/windows/src/NFStudio.App/Pages/OrdersPage.xaml.cs`、`MigrationPage.xaml.cs`、`ImportPage.xaml.cs`、`ValidationPage.xaml.cs`、`SettingsPage.xaml.cs`、`ReviewPage.xaml.cs`、`DeliveryPage.xaml.cs`、`ProjectDetailPage.xaml.cs`、`MergePage.xaml.cs`、`LibraryPage.xaml.cs`、`ExportPage.xaml.cs`、`SecurityPage.xaml.cs`、`SearchPage.xaml.cs`、`BlocksPage.xaml.cs`、`AgentPage.xaml.cs`
- 非计数但清零的指定页面文件 7：`Pages/WorkbenchPage.Code.cs`、`Pages/PageUi.cs`、`Pages/StalePage.States.cs`、`Pages/SlotTasksPage.States.cs`、`Pages/RebuildPage.States.cs`、`Pages/ConstraintPage.States.cs`、`app/windows/src/NFStudio.App/AppServices.cs`
- Domain/Ui 2：`app/windows/src/NFStudio.App.Core/Domain/Ui/PageCopy.cs`、`PageStateView.cs`
- resw 2：`app/windows/src/NFStudio.App/Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw`（共享追加；本人各 +170 条 / +336 行，最终与 m1 合并各 4650 条）
- 测试 3：`app/tests/test_windows_ux_i18n.py`、`test_windows_ux_states.py`、`test_windows_ux_p2_illustration.py`
- 报告：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-I02-I18N-M2-REPORT.md`
- 未改：lint 脚本、lint baseline、`GATES.json`、`SELF_AUDIT.json`、`conftest.py`、XAML、任何 Rust/CLI 契约、Core 测试文件。
