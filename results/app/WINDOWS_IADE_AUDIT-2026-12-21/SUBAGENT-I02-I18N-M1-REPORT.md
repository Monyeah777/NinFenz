# SUBAGENT I-02 I18N-M1 报告 · ProtectionLock/Style/Portable/Reader/Board/Editor/Ccos/Batch/Backup/Pack/Outline 及对应 Core 文案迁入 resw

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：`ProtectionLockPage.xaml.cs`、`MainWindow.Screenshot.cs`、`StylePage.xaml.cs`、`PortablePage.xaml.cs`、`MainWindow.Responsive.cs`、`ReaderPage.xaml.cs`、`BoardPage.xaml.cs`、`App.xaml.cs`、`EditorPage.xaml.cs`、`CcosPage.xaml.cs`、`BatchPage.xaml.cs`、`BackupPage.xaml.cs`、`PackPage.xaml.cs`、`OutlinePage.xaml.cs`；对应 Domain/Core 文案：`Domain/ProtectionLock/ProtectionLockText.cs`、`StyleProfileService.cs`、`StyleFingerprintService.cs`、`PortableService.cs`、`SafeZip.cs`、`MarkdownBlocks.cs`、`CcosService.cs`、`BatchJobService.cs`、`JobStore.cs`（含 `BoardJobService`）、`PackInstaller.cs`、`OutlineSolver.cs`、`OutlineService.cs`、`OutlineStats.cs`（含 `OutlineAnalyzer`）、`Sharing/ShareSafeText.cs`。
- 未 commit；未改 lint 脚本 / lint baseline / `app/results/GATES.json` / `app/results/SELF_AUDIT.json` / `conftest.py` / 任何 XAML。开始前已有的 `GATES.json`、`SELF_AUDIT.json` 修改与 untracked 文件未触碰。共享 resw 与 `app/tests/test_windows_ux_i18n.py` 均在 `.ptc-tmp/i02_g_resw.lock` 互斥锁内重读磁盘、只追加、临时文件 `os.replace`，未覆盖 m2 并发改动。

## 做了什么

### 1) 11 个 Pages 文件 CJK 字面量 75 → 0（lint 实际下降 75）

| 文件 | 迁移前 | 迁移后 | 本文件引用 key |
|---|---:|---:|---:|
| `Pages/ProtectionLockPage.xaml.cs` | 10 | 0 | 10 |
| `Pages/StylePage.xaml.cs` | 9 | 0 | 8 |
| `Pages/PortablePage.xaml.cs` | 9 | 0 | 9 |
| `Pages/ReaderPage.xaml.cs` | 7 | 0 | 7 |
| `Pages/BoardPage.xaml.cs` | 7 | 0 | 5 |
| `Pages/EditorPage.xaml.cs` | 6 | 0 | 4 |
| `Pages/CcosPage.xaml.cs` | 6 | 0 | 6 |
| `Pages/BatchPage.xaml.cs` | 5 | 0 | 4 |
| `Pages/BackupPage.xaml.cs` | 5 | 0 | 5 |
| `Pages/PackPage.xaml.cs` | 4 | 0 | 4 |
| `Pages/OutlinePage.xaml.cs` | 7 | 0 | 7 |

- 页面走 `UxText.Get` / `UxText.Format`；zh-CN 值逐字沿用旧字面量（含全角标点、空格、`…`、`·`、`→`、真实换行），en-US 为手写整句译文。原拼接顺序、条件分支、handler/控件/服务调用未改。
- 页面外（不计入 lint 的 `Pages/*.xaml.cs` glob）：`MainWindow.Screenshot.cs` 10 → 0（`UxCode_MainWindowShot_*`）、`MainWindow.Responsive.cs` 8 → 0（原 `Localization.T("shell.*", zh)` 改为 `UxText.Get`，en 值与 `Localization.En` 原英文一致；`Localization.cs` 未改）、`App.xaml.cs` 10 → 0（`UxCode_App_*`）。三者均经 `UxText` 路由，不在 `MIGRATED`，由新增测试单独校验。

### 2) 对应 Domain / Core UI 文案走 CoreUxText

| 文件 | 迁移前 CJK 字面量 | 迁移后 | 新增 key |
|---|---:|---:|---:|
| `Domain/ProtectionLock/ProtectionLockText.cs` | 12 | 0 | 11 |
| `StyleProfileService.cs` | 9 | 5（均为非 UI：2 条模型 prompt、1 条正则、prompt 内 2 条分隔符字面量） | 5 |
| `StyleFingerprintService.cs` | 6 | 2（均为非 UI 正则 `我|我们|本人` / `被|受到|予以`） | 4 |
| `PortableService.cs` | 5 | 0 | 4 |
| `SafeZip.cs` | 5 | 0 | 5 |
| `MarkdownBlocks.cs` | 4 | 0 | 3 |
| `CcosService.cs` | 14 | 0 | 8 |
| `BatchJobService.cs` | 1 | 0 | 1 |
| `JobStore.cs`（含 `BoardJobService`） | 4 | 0 | 4 |
| `PackInstaller.cs` | 13 | 0 | 12 |
| `OutlineSolver.cs` | 7 | 0 | 7 |
| `OutlineService.cs` | 1 | 0 | 1（与 OutlineStats 共用） |
| `OutlineStats.cs`（含 `OutlineAnalyzer`） | 2 | 0 | 1 + 共用 1 |
| `Sharing/ShareSafeText.cs` | 1（`Hidden` const） | 0 | 1 |

- `ProtectionLockPageText` 的 11 个片段 key（含 ` · STALE(锁外已改)`、` · 已释放 by `、` 原因:`、` · 原因:`、` · 锁定人:`、`保护锁 total=`、`锁 `、` 记录保留:`、`] 锁 `、` · 路径:`、` · 修复:`）逐字保留旧 zh 输出。
- `StyleProfileService` / `StyleFingerprintService` 的 CJK 字面量只剩**非 UI 数据**（模型 prompt、正则模式），未迁、未改写；其余 UI 文案全部 `CoreUxText`。
- `ShareSafeText.Hidden` 由 `const` 改为 `public static string Hidden => CoreUxText.Get("UxCode_MainWindowShot_HiddenPlaceholder")`；全仓 `ShareSafeText.Hidden` 只在运行时取值（无 const 上下文），`ScreenshotModeTests` 仍通过。
- `MarkdownBlocks` 默认插入内容（标题/条目/引用）、`Outline*` 生成的章节标题/论点模板/预算/节奏理由、`PackInstaller` 的 CoreError 文案与 fix 一并资源化。

### 3) resw 双语同步（本轮 +162 key）

- 前缀分布：`UxCode_ProtectionLock_*` 21、`UxCode_MainWindowShot_*` 11（含 `HiddenPlaceholder`）、`UxCode_MainWindowResponsive_*` 8、`UxCode_Style_*` 17、`UxCode_Portable_*` 18（含 SafeZip 5）、`UxCode_Reader_*` 7、`UxCode_Board_*` 9（含 JobStore 4）、`UxCode_App_*` 8、`UxCode_Editor_*` 7（含 MarkdownBlocks 3）、`UxCode_Ccos_*` 14、`UxCode_Batch_*` 5、`UxCode_Backup_*` 5、`UxCode_Pack_*` 16、`UxCode_Outline_*` 16。
- 在共享锁内读取时 zh/en 各 4488 条（m2 已追加），写入后各 4650 条；zh/en key 集合相等；无重复 key；未删改既有条目；回读 162 key 的 zh/en 逐条等于键表（bad 0）、占位符 parity 通过、en 无 CJK、en ≠ zh。
- 全部 162 个新 key 都被 `UxText.Get/Format` 或 `CoreUxText.Get/Format` 字面引用（静态核对 0 missing / 0 extra；`test_ux_code_keys_exist_in_both_languages_and_are_all_referenced` 通过）。

### 4) 测试锚点改读 zh resw / 新增路由断言（未放松断言）

- `app/tests/test_windows_protectionlock_typed_view.py`：加 `ET` 导入、`_zh_resw()`、`_zh_protectionlock()`；`ProtectionLockText` 与 `ProtectionLockPage` 的旧中文锚点改为「源码 + 真实 zh-CN resw UxCode_ProtectionLock_* 值」命中；锚点清单一条未删，行为/结构断言不变。
- `app/tests/test_windows_ux_i18n.py`：`MIGRATED` 追加 11 个 Page 文件名；尾部新增 `test_migrated_last_round_pages_and_shared_shell_copy_routes_through_ux_text`：校验 11 Page + 3 壳层/App 文件零 CJK 字面量、`UxText.` 路由、Core 12 文件零 CJK 字面量 + `CoreUxText` 路由（StyleProfileService/StyleFingerprintService 只断言旧 UI 文案不在源码且 key 已路由）、各文件逐 key 路由锚点、14 个前缀的双语非空/无 CJK/已翻译/占位符 parity。测试的 162 个 key 引用与 resw 对应。
- Core 测试 `app/windows/tests/NFStudio.App.Core.Tests/ProtectionLockViewTests.cs`：`Run` 的 try 首行加 `CoreUxTextTestCatalog.InstallZh();`，原有逐字 zh 期望值不改（经真实 zh-CN resw 校验）。
- 修改后的 31 个 .cs/.py 文件均 UTF-8 无 BOM、LF、末尾换行。

## 验证证据（本机 2026-12-26，最终工作区）

| 检查 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_i18n_lint.py --json` | 开始 `{"ok":true,"xaml_untagged":0,"cjk_code_literals":126,"baseline_cjk_code_literals":128}` → 最终 **`{"ok":true,"xaml_untagged":0,"cjk_code_literals":1,"baseline_cjk_code_literals":128}`**，exit 0；**实测 126 → 1**（m2 并发迁移共同贡献；本批 11 个 Page 占 −75，剩余 1 在 `Pages/PerformancePage.xaml.cs`，不在本批及 m2 范围）。baseline 文件未改。 |
| VS 2022 Community `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal -clp:Summary` | **exit 0；0 个警告 / 0 个错误**（34.93s；日志 `.ptc-tmp/i02_m1_msbuild.log`）。 |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0 / PASS**（末行 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`；日志 `.ptc-tmp/i02_m1_core_tests.log`）。 |
| `pytest` 目标 i18n/ProtectionLock 4 文件（`test_windows_ux_i18n.py`、`test_windows_i18n_lint.py`、`test_windows_i18n_resources.py`、`test_windows_protectionlock_typed_view.py`） | **41 passed**（2.44s）。 |
| 相关 Windows/i18n/UX/v6 静态门 22 文件（K1 的 20 文件 + `test_windows_a04_blocks1_split.py`、`test_windows_a05_cancellation.py`） | **3566 passed**（33.02s；日志 `.ptc-tmp/i02_m1_pytest_gates.log`）。 |
| `test_v6_61_e2e.py`（ProtectionLock 相关 e2e） | **12 passed, 2 failed**；两项失败均为与 i18n 无关的 surface-matrix 生成物漂移（`scripts/nf_surface_matrix.py --check` 报 op 行与真实面清单不一致，如 `order-proposal-edit`/`run-lock-upgrades`；`ops_total` 856≠855）；ProtectionLock 静态断言段已通过。见「遗留」。 |
| `git diff --check` | 无输出，exit 0。 |
| 最终回读 | 11 Page + `MainWindow.Screenshot.cs` + `MainWindow.Responsive.cs` + `App.xaml.cs` 的 CJK 字面量 0；`ProtectionLockText` 与其余 11 个 Core 文件 0；`StyleProfileService`/`StyleFingerprintService` 只剩非 UI 正则/prompt；resw zh/en 各 4650 `<data>`、key 集合相等、`UxCode_` 2664；本批 162 key 全在 zh/en 且逐条等于键表。 |

## 遗留 / 设计偏差

- 未做真实 WinUI 运行态逐页/切 en-US 走查或读屏器验证；en-US 为手写译文，未经母语人工审校。
- **lint baseline 仍未更新**（文件值 128，脚本 --write 未跑，同前几轮 subagent 约定由 lead 收口）。最终实测 1（剩余在 `Pages/PerformancePage.xaml.cs`，不在 m1/m2 范围），待 lead 在 m1+m2 合并后统一 `--write` 收紧；不得调松。
- `test_v6_61_e2e.py` 的 2 项失败（`test_01_...` 的 `nf_surface_matrix.py --check` 段、`test_14_...` 的 `ops_total == 855`）是 surface-matrix 生成物与真实面清单不一致，与 i18n 改动无关；工作区另有他人并发修改（如 `app/core/src/projection_graph.rs`）。未改动生成物/基线，留 lead 处理。
- 未跑 `app/tests` 全量、其余 v6 e2e；仅跑了上表静态门与 v6_61 e2e。
- 范围边界：未迁 `MainWindow.ActionHistory.cs`（仍用 `ShareSafeText.Sanitize`，其内无 CJK 字面量）、`Localization.cs` 的 `shell.*` 字典条目（保留，MainWindow.Responsive 不再调用）；未改 `AiProvider/SecurityService/AiRouter` 等其它链；`PageCopy.BackupTitle` 由 m2 负责（属性 API 保留，BackupPage 仍调用）。
- 设计偏差：无接口/行为改动。`ShareSafeText.Hidden` 从 `const` 变 `static` 属性（唯一签名面变化，仍为 string，运行时读取 resw）；`Localization.T` 的 nav 文案改由 resw 提供，英文值与原词典一致。
- 共享锁写入期间观察到 m2 并发改动 `AppServices.cs`（中途 Core 构建曾因其中 `UxText` 失败，m2 改为 `CoreUxText` 后最终 Core tests / MSBuild 均通过）；最终工作区改动以各文件 git diff 为准，本报告只列本批触及文件。

## 本轮触及文件（本人改动）

- 页面：`app/windows/src/NFStudio.App/Pages/{ProtectionLockPage,StylePage,PortablePage,ReaderPage,BoardPage,EditorPage,CcosPage,BatchPage,BackupPage,PackPage,OutlinePage}.xaml.cs`
- 壳层/App：`app/windows/src/NFStudio.App/{MainWindow.Screenshot.cs,MainWindow.Responsive.cs,App.xaml.cs}`
- Core：`app/windows/src/NFStudio.App.Core/{Domain/ProtectionLock/ProtectionLockText.cs,StyleProfileService.cs,StyleFingerprintService.cs,PortableService.cs,SafeZip.cs,MarkdownBlocks.cs,CcosService.cs,BatchJobService.cs,JobStore.cs,PackInstaller.cs,OutlineSolver.cs,OutlineService.cs,OutlineStats.cs,Sharing/ShareSafeText.cs}`
- 共享 resw：`app/windows/src/NFStudio.App/Strings/{zh-CN,en-US}/Resources.resw`（各 +162 条 `<data>`；未触碰 m2 条目）
- 测试：`app/tests/test_windows_protectionlock_typed_view.py`、`app/tests/test_windows_ux_i18n.py`（MIGRATED +11 + 新测试函数）、`app/windows/tests/NFStudio.App.Core.Tests/ProtectionLockViewTests.cs`（+1 行 `CoreUxTextTestCatalog.InstallZh();`）
- 未改：lint 脚本、lint baseline、`GATES.json`、`SELF_AUDIT.json`、`conftest.py`、XAML、任何 Rust/CLI 契约。
