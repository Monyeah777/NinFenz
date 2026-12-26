# SUBAGENT I-02 I18N-K1 报告 · Point / MainWindow / Translate 及 Point Domain 文案迁入 resw

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：`Pages/PointPage.xaml.cs`、`MainWindow.xaml.cs`、`Pages/TranslatePage.xaml.cs`；对应 Domain/UI 文案：`Domain/Point/PointText.cs`、`Domain/Point/PointPageViewModel.cs`，以及翻译链路里 UI 可见的错误/术语提示（`TranslationService.cs`、`BatchTranslationService.cs`、`BilingualAligner.cs`）。
- 未 commit；未改 lint 脚本 / lint baseline / `app/results/GATES.json` / `app/results/SELF_AUDIT.json` / `conftest.py` / 任何 XAML / 任何 Rust 或 CLI 契约。
- 共享 resw 与 `app/tests/test_windows_ux_i18n.py` 均在 `.ptc-tmp/i02_g_resw.lock` 互斥锁内重读磁盘、追加写入、临时文件 `os.replace`、保持 LF。开始前已有的 `GATES.json`、`SELF_AUDIT.json` 修改与 untracked 文件未触碰。

## 做了什么

### 1) 三个页面 code-behind 全量资源化（45 → 0 个 CJK 字面量）

| 文件 | 迁移前 CJK 字面量 | 迁移后 | 本文件引用 key |
|---|---:|---:|---:|
| `Pages/PointPage.xaml.cs` | 16 | 0 | 12（含 1 个页面复用 key） |
| `MainWindow.xaml.cs` | 16 | 0 | 16 |
| `Pages/TranslatePage.xaml.cs` | 14 | 0 | 11 |

- 页面走 `UxText.Get` / `UxText.Format`；zh-CN 文案逐字沿用旧字面量（含全角标点、空格、`…`、`·`、`→`），en-US 为手写整句译文，占位符集合与 zh 一致。
- PointPage：数据根整句模板 + 未初始化 fallback；空库提示、新建确认、来源定位、usage 空行、选点提示（3 处同一 key）、绑定确认、默认 QA 问题、绑定成功计数、编辑确认、重渲染确认。`PointText.*` 调用面与所有 handler 不变。
- MainWindow：把 16 个字面量全部换成 `UxCode_MainWindow_*`：
  - 启动横幅/恢复/超时/数据根提示/启动失败/重试/激活导入成功与失败；
  - `RenderModeText()` 的 5 个 `Localization.T("main.mode*", zh)` fallback 改为 `UxText.Get`（en-US 值与 `Localization.En` 原英文逐字一致：` mode` / `; loading core…` / `; core ABI ` / `; core unavailable (Degraded)` / `; core not loaded yet`）。`ModeText.Text` 仍只有一处写入，三态/ABI/截图/激活提示分支逻辑未动。
  - `Localization.cs` 未改（其 `main.mode*` 条目保留，MainWindow 不再使用）；`MainWindow.Navigation.cs` / `MainWindow.Responsive.cs` 等仍走 `Localization.T`，属其它文件，不在本轮范围。
- TranslatePage：`整篇`、离线两种提示（2 处复用 1 key）、记忆命中（2 处复用）、单篇/块翻译成功、批量计数模板、对齐摘要模板（`{1:0.00}`）、术语通过后缀、术语问题分隔符、记忆条数模板。所有 handler、provider/memory/aligner 调用与参数顺序未动。

### 2) Domain / 翻译链路 UI 文案走 CoreUxText

| 文件 | 迁移前 CJK 字面量 | 迁移后 | 新增 key |
|---|---:|---:|---:|
| `Domain/Point/PointText.cs` | 46 | 0 | 32 |
| `Domain/Point/PointPageViewModel.cs` | 2 | 0 | 2 |
| `TranslationService.cs` | 3（含 2 条 prompt 片段） | 1（UI 文案 0；prompt 原样） | 1 |
| `BatchTranslationService.cs` | 3 | 2（prompt 原样） | 1 |
| `BilingualAligner.cs` | 1 | 0 | 1 |

- `PointText` 的 19 个展示方法中所有可见文案改为 `CoreUxText.Get/Format` 的整句/片段模板：`LibraryStatus`、`CreatedStatus`（created/already 两分支）、`DetailText`、`IssueLine`、`IssuesError`、`SourceSummaryText`、`SourceJump`（claim/input）、`VersionsText`、`HistoryText`、`UsageSummaryText`、`UsageLine`（STALE 分支）、`UsageInvalidError`、`UsageJumpText`、`PreviewFromUsageText`、`Preview`（三形态未绑定、状态项、stale 提示、状态头、无 view）、`EditAlreadyStatus`、`EditSavedStatus`、`RerenderStatus`。ASCII 字段拼接（如 `✓ VALID`、`⚠ STALE`、技术 key=value）与 `SourceLine` / `ListLine` / digest 行保持原样。
- `PointPageViewModel.ParseSource` 两条错误改为 `CoreUxText.Get` / `Format`（`JsonException.Message` 仍作为占位符参数）。
- 翻译链路：`TranslationService` 的「没有可翻译的正文。」、`BatchTranslationService` 的「没有章节。」、`BilingualAligner` 的术语缺失提示改为 `CoreUxText`；三条模型 prompt（中文字面量共 5 段）是发送给模型的提示而非 UI 文案，**有意保留**在原文件。

### 3) resw 双语同步（本任务共 +76 key）

- 前缀分布：`UxCode_Point_*` 46（PointText 32 + ViewModel 2 + 页面 12）、`UxCode_Translate_*` 14（页面 11 + 翻译核心 3）、`UxCode_MainWindow_*` 16。
- 向 zh-CN / en-US `Resources.resw` 各追加 76 条 `<data>`：快照 4119 → 4195 条/语言；`UxCode_` 2133 → 2209；zh/en key 集合相等；不删改既有条目；无重复 key。
- 回读：本任务 76 key 的 zh/en 逐条等于键表（bad 0）、占位符 parity bad 0、en 无 CJK、en ≠ zh；resw UTF-8 无 BOM、LF、以 `</root>
` 结尾。`git diff --numstat` 两个 resw 各 +77/-0 行（76 条 `<data>` + `UxCode_Point_DetailFormat` 值内嵌 1 个真实换行）。
- 过程修正（如实）：首次追加脚本用了错误的列下标（zh 写成 key 名、en 写成 zh 值），当场在共享锁内按 key 精确替换回正确 zh/en 并回读 `bad 0`；最终 resw 无错误值残留、未触碰其它条目（diff 仅 +77/-0）。
- 测试锚点使用的既有 zh 文案全部保真：三个未绑定形态使用三个独立 key（`UnboundLongformView` / `UnboundCardView` / `UnboundQaView`）以逐字保留旧字符串，不靠重新拼装。

### 4) 测试锚点改读 zh resw / 新增路由断言（未放松断言）

- `app/tests/test_windows_point_typed_view.py`：新增 `ET` 导入、`_resw(lang)`、`_zh_point()`（真实 zh-CN resw 的 `UxCode_Point_*` 值拼接）；`PointText.cs` / `PointPageViewModel.cs` / `PointPage.xaml.cs` 的旧中文锚点改为「源码 + 真实 zh resw 引用值」命中。未删除任何旧断言，结构/服务契约/控件断言不变。
- `app/tests/test_windows_ux_i18n.py`：`MIGRATED` 追加 `PointPage.xaml.cs`、`TranslatePage.xaml.cs`；尾部新增 `test_migrated_point_translate_mainwindow_copy_routes_through_ux_text`：校验 3 页面 + PointText + ViewModel + MainWindow 零 CJK 字面量、旧中文不在源码；46 条 Point / 14 条 Translate / 16 条 MainWindow 的 UxText/CoreUxText 路由锚点；Domain/Point 全 `*.cs` 零 CJK；三个前缀全部 key 的双语非空/无 CJK/已翻译/占位符 parity（含格式说明符）。MainWindow 不在 `Pages/` 下，不能进 `MIGRATED`，在本测试里单独校验。
- Core 测试 `app/windows/tests/NFStudio.App.Core.Tests/PointViewTests.cs`：`Run` try 首行加 `CoreUxTextTestCatalog.InstallZh();`；原有 zh 逐字期望值不改，改为经真实 zh-CN resw lookup 校验。
- 修改后的 11 个 .cs/.py 文件均 UTF-8 无 BOM、LF、末尾换行（测试 .py 本身的 CJK 文案为测试数据，保留）。

## 验证证据（本机 2026-12-26，最终工作区）

| 检查 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_i18n_lint.py --check` | 开始 `{"ok":true,"xaml_untagged":0,"cjk_code_literals":207,"baseline_cjk_code_literals":207}` → 最终 **`{"ok":true,"xaml_untagged":0,"cjk_code_literals":177,"baseline_cjk_code_literals":207}`**，exit 0；**实测 −30**（PointPage −16 + TranslatePage −14）。MainWindow.xaml.cs 在 `NFStudio.App/` 根不在 lint 的 `Pages/*.xaml.cs` glob 内，其 16 个字面量下降不计入 lint；baseline 文件未改。 |
| VS 2022 Community `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal -clp:Summary` | **exit 0；0 个警告 / 0 个错误**（36.02s；NFStudio.CoreClient → NFStudio.App.Core → NFStudio.App；日志 `.ptc-tmp/i02_k1_msbuild.log`）。 |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0 / PASS**（末行 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`；PointViewTests 逐字文案经真实 zh resw 断言通过；日志 `.ptc-tmp/i02_k1_core_tests.log`）。 |
| `python -X utf8 -m pytest` 20 个相关 Windows/i18n/UX/v6 门文件（`test_windows_point_typed_view.py`、`test_windows_ux_i18n.py`、`test_windows_i18n_lint.py`、`test_windows_i18n_resources.py`、`test_windows_quality_ratchet.py`、`test_windows_internal_quality_ratchet.py`、`test_windows_v6_pages.py`、`test_windows_v6_page_behaviors.py`、`test_windows_xaml_wellformed.py`、`test_text_hygiene.py`、`test_windows_ux_states.py`、`test_windows_ux_p2_help.py`、`test_windows_csharp_coverage.py`、`test_windows_a02_app_json_cleanup.py`、`test_v6_25_contract.py`、`test_v6_28_contract.py`、`test_v6_26_contract.py`、`test_windows_ux_shell.py`、`test_windows_ux_p2_screenshot.py`、`test_windows_ux_responsive.py`） | **3552 passed**（16.30s；日志 `.ptc-tmp/i02_k1_pytest_gates.log`）。 |
| 相关 v6 e2e（`test_v6_38_e2e.py`、`test_v6_51_e2e.py`、`test_v6_52_e2e.py`、`test_v6_59_e2e.py`、`test_v6_60_e2e.py`、`test_v6_26_e2e.py`、`test_v6_43_e2e.py`、`test_v6_61_e2e.py`） | **104 passed**（79.48s；日志 `.ptc-tmp/i02_k1_pytest_e2e.log`）。 |
| `python -X utf8 -m pytest app/tests -k "typed_view or ux or i18n" -q` | **577 passed, 8864 deselected**（12.02s；日志 `.ptc-tmp/i02_k1_pytest_typed_ux_i18n.log`）。 |
| `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`，exit 0。 |
| `git diff --check` | 无输出，exit 0。 |
| 最终回读 | 3 页面 + PointText + PointPageViewModel + BilingualAligner CJK 字面量 0；TranslationService / BatchTranslationService 仅剩 5 段模型 prompt（非 UI）；resw 各 4195 条 `<data>`、`UxCode_` 2209、zh/en key 相等、本任务 76 key 逐条相等、parity bad 0；`test_windows_ux_i18n.py` 的 `_ux_code_keys() == _code_refs()` 通过；修改文件均 UTF-8 无 BOM + LF + 末尾换行。 |

## 遗留 / 设计偏差

- 未做真实 WinUI 运行态验证（未启动应用逐页点击、未切 en-US 实机走查/截图、未跑读屏器）；en-US 为手写译文，未经母语人工审校。
- 未跑 `app/tests` 全量（`-k` 选择外有 8864 条 deselected）；未跑上述之外的其它 e2e。
- lint baseline 按任务约定保持 207（未 `--write`，脚本未改）；实测 177 < 207，由 lead 收口统一评估是否更新 baseline。
- MainWindow.xaml.cs 的 16 个字面量不在 lint 统计范围（非 `Pages/`），因此 lint 实测下降为 30 而非 46；Domain/Point 的 48 个与翻译核心 3 个 UI 文案同样不计入 lint。本轮共把 97 个 CJK 字面量改为资源：计入 lint 的页面字面量 30 个（PointPage 16 + TranslatePage 14）+ lint 统计外的 MainWindow 16 + Domain/Point 48 + 翻译核心 3。
- 设计偏差：无接口/行为改动。zh 保留原全角标点、空格与字段格式；en 使用 ASCII 标点/整句译文。`Localization.cs` 的 `main.mode*` 条目与其它 MainWindow partial 的 `Localization.T` 未改（非本轮分配文件）；MainWindow 的 en 文案改由 en-US resw 提供，值与原 `Localization.En` 相同。翻译服务的三组模型 prompt 非 UI 文案，有意保留。三形态未绑定提示用 3 个独立 key 保留旧逐字文案。
- 共享 resw / ux i18n 测试写入期间未观察到并发方改动；最终工作区仅本任务 11 个 .cs/.py + 2 个 resw 的新增改动（外加开始前已有的 `GATES.json`/`SELF_AUDIT.json` 修改与 untracked 文件，未触碰）。

## 本轮触及文件（本人改动）

- 改页面：`app/windows/src/NFStudio.App/Pages/PointPage.xaml.cs`、`TranslatePage.xaml.cs`、`app/windows/src/NFStudio.App/MainWindow.xaml.cs`
- 改 Domain / 翻译链路：`app/windows/src/NFStudio.App.Core/Domain/Point/PointText.cs`、`PointPageViewModel.cs`、`app/windows/src/NFStudio.App.Core/TranslationService.cs`、`BatchTranslationService.cs`、`BilingualAligner.cs`
- 改共享 resw：`app/windows/src/NFStudio.App/Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw`（各 +76 条 `<data>` / +77 行）
- 改测试：`app/tests/test_windows_point_typed_view.py`、`app/tests/test_windows_ux_i18n.py`（MIGRATED +2 行 + 新测试函数）
- 改 Core 测试：`app/windows/tests/NFStudio.App.Core.Tests/PointViewTests.cs`（+1 行 `CoreUxTextTestCatalog.InstallZh();`）
- 未改：lint 脚本、lint baseline、`GATES.json`、`SELF_AUDIT.json`、`conftest.py`、XAML、任何 Rust/CLI 契约、`app/results` 既有修改。
