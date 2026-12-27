# SUBAGENT I18N-CORE 报告 · 全源 CJK gate + 11 个 Core 文案文件迁入 resw

- Timeline：`tree=tree-1f64f5597aee964a` / `task=i18n-core`
- 起点 HEAD：`52382eb2f10946bf3767a32895e6640c653f12be`。未 commit；未改 `app/results/GATES.json` / `app/results/SELF_AUDIT.json` / `conftest.py`；未翻译 tests/data/注释。
- 同时段其他 agent 在改 `MainWindow.Help.cs` / `MainWindow.ActionHistory.cs` / `WorkbenchPage.xaml.cs` 等；本报告只登记本人改动。

## 做了什么

### 1) i18n gate 扩到全 `app/windows/src/**/*.cs`（605 个源文件，排除 bin/obj）

`scripts/windows_i18n_lint.py` 现在：

- 保留 legacy 口径：Pages XAML `xaml_untagged` 必须为空；Pages `*.xaml.cs` 的 `cjk_code_literals` 硬零。旧测试读的字段/语义未变。
- 新增全源口径：自己写的 C# 字符串字面量扫描器（跳过 `//`、`/* */`、字符字面量；覆盖普通串、verbatim `@""`、插值 `$""`、raw `"""`；插值洞内嵌套字面量另计）。只统计含汉字 `[\u4e00-\u9fff]` 的字符串字面量，按文件给 `literals` / `chars`。
- baseline schema 升为 `nf-windows-i18n-lint-baseline/2`，在旧字段之外新增 `source: {files_scanned, cjk_literals, cjk_chars, residual_files:{<相对 src 路径>:{literals,chars}}}`。`--write` 写全量残余清单；`--check` 只要**任何文件比基线多**或**出现基线外的新含 CJK 文件**就返回 1（逐文件棘轮，不只是总数）。
- `--check` 的 stdout JSON 新增：`source_files_scanned / source_cjk_literals / source_cjk_chars / source_residual_files / baseline_source_* / regressed_files / residual_files(按 literals 降序的完整列表)`；`ok=false` 时也能直接看到残余精确数。

实测（同一扫描器、同一 HEAD 起点）：`605` 个 .cs 扫过；迁移前 **60 文件 / 1115 条 / 10047 个汉字** → 迁移后 **49 文件 / 462 条 / 2899 个汉字**（字面量 −653、汉字 −7148、文件 −11）。当前 `--check`：`ok=true, xaml_untagged=0, cjk_code_literals=0, source_cjk_literals=462, source_residual_files=49, regressed_files=[]`。

### 2) 11 个 Core 文件全部清零（lead 点名的整个清单，653 条字面量 / 7148 个汉字）

| Core 文件（`app/windows/src/NFStudio.App.Core/` 下） | 迁移前 CJK 字面量 | 汉字 | 迁移后 | 新增 key | key 前缀 |
|---|---:|---:|---:|---:|---|
| `AppNavigation.cs` | 196 | 3410 | 0 | 126 | `UxCode_Nav_{Title,Area,Keywords,Extra}_*` |
| `ProductionOrderService.cs` | 142 | 1028 | 0 | 102 | `UxCode_ProdOrder_001..102` |
| `Home/HomeCopy.cs` | 59 | 797 | 0 | 61 | 语义键 `home.*`（复用原 T key） |
| `Domain/Orders/OrderDetailPanelsViewModel.cs` | 48 | 306 | 0 | 45 | `UxCode_OrderPanels_001..045` |
| `Domain/Orders/OrderListViewModel.cs` | 31 | 200 | 0 | 30 | `UxCode_OrderListVm_001..030` |
| `Domain/Orders/OrderDetailView.cs` | 26 | 84 | 0 | 27 | `UxCode_OrderDetailView_001..027` |
| `Domain/Orders/OrderListPresentation.cs` | 23 | 72 | 0 | 23 | `UxCode_OrderList_<语义名>` |
| `Domain/Orders/OrderChainPresentation.cs` | 20 | 57 | 0 | 21 | `UxCode_OrderChain_<语义名>` |
| `Help/HelpCenter.cs` | 35 | 521 | 0 | 35 | 语义键 `help.*`（复用原 T key） |
| `ReflowService.cs` | 37 | 286 | 0 | 35 | `UxCode_ReflowService_001..035` |
| `Domain/Stale/StaleText.cs` | 36 | 387 | 0 | 39 | `UxCode_StaleText_001..039` |
| **合计** | **653** | **7148** | **0** | **544** | — |

- 迁移方式：每条汉字字面量原位替换为 `CoreUxText.Get("UxCode_...")`；拼接顺序/空格/全角标点/尾部空格逐字保留，所以 zh-CN 资源值与旧 C# 字面量一致（旧中文行为不变，Core 现有 zh 断言通过）。纯中文标点片段（`，`、`）`、`；`、`？UNKNOWN`、`｜` 等）也从目标文件一并迁走，使 en 拼接不残留中文标点。
- `en-US` 全部手写：非空、无汉字、与 zh 不同、`{n}` 占位符编号集合与 zh 一致。每个 key 的 zh/en 值均由 `scripts/windows_i18n_lint.py` 的扩展测试复核。
- resw：zh-CN 与 en-US 各 4724 → **5268** 条 `<data>`（+544，key 集合仍完全相等；不改既有 key 的值）。

#### AppNavigation 的特殊处理（设计偏差，已说明）

导航项是纯数据表，key 存在 `NavItem` 的 `TitleKey/AreaKey/KeywordsKey` 中，访问 `Title/Area/Keywords` 时惰性走 `CoreUxText.Get(key)`（避免类型初始化早于 App 安装 Lookup；也随 ResourceLoader 语言每次解析）。`PrimaryItems` 等 85 行数据仍是一行一条，但中文 title/area/keywords 换成了 key 字面量；`ExtraTitle` 6 条中文改为 `CoreUxText.Get("UxCode_Nav_Extra_*")`。126 个新 key = 53 title + 15 area + 52 keyword + 6 extra。

- en title 取原 `EnglishTitle`（如 装配视图 → Assembly View）；en area 手写（开始→Start、生产链→Production Chain、确认与规则→Confirmation & Rules 等 15 个）；en keywords 由原 keywords 里的 ASCII token + EnglishTitle + en area 组合去重（保证英文按标题/关键词可搜、无 CJK；不是中文 keyword 的逐词人工翻译，属保守近似）。zh 关键词、中文标题/拼音搜索行为原样。
- 因 key 是数据而非直接写在 `CoreUxText.Get("...")` 实参里，`app/tests/test_windows_ux_i18n.py` 的 `_code_refs()` 增加了「收集 AppNavigation 里的 `UxCode_Nav_*` 字面量」这一条；其余 `UxCode_` 资源仍走原 `Get/Format("key")` 正则，`keys == refs` 仍严格相等。

#### HomeCopy / HelpCenter 的特殊处理

沿用原有 `T("home.x"/"help.x")` 键与英文词典：`T(key)` 在 `Localization.IsEnglish` 且 `HomeTranslations/HelpTranslations.TryGet` 命中时返回原英文，否则 `CoreUxText.Get(key)` 读 resw 里的 zh 文案（`help.*`/`home.*` 新增到 zh/en 两份 resw，英文值与现有词典一致）。所以既有 Home/Help 英文单测（`SetLanguage("en-US")`）保持通过；中文首次走真 resw。`HomeCopy.SampleMarkdownZh` raw 串删除，`home.sample_markdown` 存入 resw 后由 `T` 读取。这些语义 key 不叫 `UxCode_`，不属 `_ux_code_keys()` 集合；新增 gate 测试单独检查 `home.*`/`help.*` 的双语/占位符。

### 3) 静态契约测试适配（只改「旧中文锚点在哪读」，不改期望文案）

- `test_windows_ux_home.py`：nav 行改为断言 `UxCode_Nav_Title_home` 且 zh resw 值 == 主页；HomeCopy 的「不是真实数据 / 试用样例」锚点改从 zh resw 读。
- `test_windows_ux_p2_help.py`：「重看 3 步导览 / 更新日志」锚点改从 zh resw 读。
- `test_windows_ux_states.py`：OrderChainPresentation 的 `var titles = new[] { CoreUxText.Get("UxCode_OrderChain_Stage*...") }` 结构检查 + 6 条 zh resw 锚点检查。
- `test_windows_ux_p2_screenshot.py`：OrderListPresentation 的 shareSafe 分支改为断言 `CoreUxText.Get("UxCode_OrderList_{Open,ViewEvidence,Archived}")` + zh 锚点。
- `test_windows_stale_typed_view.py`：StaleText 的旧中文锚点改为「源码 + zh-CN resw 值」合并后检查（原 36 条锚点全部仍被验证）。
- `test_windows_i18n_lint.py`：保留旧断言，新增全源残余精确/基线一致、逐文件与新增文件回涨会被 `_diff` 识别、`home.*`/`help.*` 与 `UxCode_` 新 key 双语/占位符、AppNavigation 数据驱动标题的测试。

## 验证（均为本人本次改动后的结果）

- `dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Debug --nologo -v q` → **成功，0 warning / 0 error**。
- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Debug --no-build` → **exit 0**；日志末尾 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`（含 AppNavigationTests / HomeUxTests / HelpUxTests / Order* / Stale / Reflow / ProductionOrderService 等真实用例）。
- `python scripts/windows_i18n_lint.py --check` → exit 0；输出：`ok=true, xaml_untagged=0, cjk_code_literals=0, source_files_scanned=605, source_cjk_literals=462, source_cjk_chars=2899, source_residual_files=49, baseline_source_cjk_literals=462, regressed_files=[]`。
- 相关 Windows pytest：`test_windows_i18n_lint.py`(6 passed) + `test_windows_i18n_resources.py` + `test_windows_ux_i18n.py` + `test_windows_ux_home.py` + `test_windows_ux_p2_help.py` + `test_windows_ux_states.py` + `test_windows_ux_p2_screenshot.py` + `test_windows_stale_typed_view.py` + `test_windows_reflow_typed_view.py` + `test_windows_orders_typed_view.py` + `test_windows_order_detail_typed_view.py` + `test_windows_a03_order_detail_migration.py` + `test_windows_quality_ratchet.py` → **113 passed，1 failed**。
  - 唯一 failed = `test_windows_ux_p2_help.py::test_replay_reuses_existing_three_step_onboarding_from_home`，断言 `MainWindow.Help.cs` 含 `ContentFrame.Navigate(typeof(Pages.ImportPage), ServiceGraph.Current);`；该文件刚被其他并发 agent 改成 `_svc`（本人未改它），属并发环境导致的既有静态断言过期。本人改的同文件 resw 断言在更早一次运行（并发改动前）通过。
- 全量 `app/tests/test_windows_*.py`：**672 passed, 3 failed**（耗时 191s）。3 个 fail 均非本任务引入：上述 Help replay（并发 `MainWindow.Help.cs`）、`test_windows_ux_undo.py` 同一原因（并发 `MainWindow.ActionHistory.cs` 的 `ServiceGraph.Current` → `_svc`）、`test_windows_gates_freshness.py` 因工作区有多个 agent 未提交改动且缺 evidence receipt（需要 commit + 全量 refresh，本轮明确不 commit / 不改 GATES、SELF_AUDIT）。

## 遗留（精确残余，供下一批切片）

gate 现在是 **ratchet**（只降不升），不是「全源已清零」。当前残余 **49 文件 / 462 条 / 2899 汉字**（全量清单见 `results/app/WINDOWS_IADE_I18N_LINT_BASELINE-2026-12-24.json` 的 `source.residual_files`）：

| 剩余文件（`NFStudio.App.Core/` 相对路径；一行 `NFStudio.CoreClient/CoreClient.cs` 例外） | 字面量 | 汉字 |
|---|---:|---:|
| Domain/Orders/OrderPanelParser.cs | 71 | 410 |
| Localization.cs | 45 | 241 |
| Domain/Orders/OrdersGoalViewModel.cs | 38 | 244 |
| ActionUndo.cs | 29 | 160 |
| Domain/Orders/OrderParser.cs | 20 | 98 |
| InductionService.cs | 20 | 152 |
| CapabilityCatalog.cs | 17 | 62 |
| ComboWorkbenchService.cs | 17 | 173 |
| Domain/Orders/OrderDetailPageText.cs | 15 | 87 |
| IadeReceiptService.cs | 14 | 67 |
| ProductionService.cs | 13 | 66 |
| ProjectEditor.cs | 13 | 61 |
| RecipeUpgradeService.cs | 13 | 68 |
| DomainPackWizardService.cs | 10 | 124 |
| RecipeCardService.cs | 10 | 41 |
| RecordingService.cs | 10 | 92 |
| Domain/Orders/OrderDetailViewModel.cs | 9 | 41 |
| TextValidationService.cs | 8 | 34 |
| CommandSupport.cs | 7 | 14 |
| NFStudio.CoreClient/CoreClient.cs | 7 | 42 |
| AgentService.cs | 6 | 24 |
| IadeSigningService.cs | 6 | 149 |
| AiProvider.cs | 5 | 51 |
| HomePaths.cs | 5 | 53 |
| SecurityService.cs | 5 | 25 |
| ProjectValidator.cs | 4 | 16 |
| WorkbenchCodeOps.cs | 4 | 13 |
| BatchTranslationService.cs | 3 | 24 |
| Domain/Orders/OrderServiceContracts.cs | 3 | 18 |
| ProductionWorkbench.cs | 3 | 15 |
| StyleProfileService.cs | 3 | 41 |
| TranslationService.cs | 3 | 38 |
| AgentPlanFactory.cs | 2 | 4 |
| AiRouter.cs | 2 | 21 |
| DeliveryService.cs | 2 | 7 |
| Domain/Orders/FakeOrdersService.cs | 2 | 10 |
| Domain/Orders/OrderTransitions.cs | 2 | 10 |
| IadeWorkspaceService.cs | 2 | 18 |
| IncrementalService.cs | 2 | 7 |
| MigrationService.cs | 2 | 8 |
| StyleFingerprintService.cs | 2 | 10 |
| AgentPolicy.cs | 1 | 10 |
| CommandPlanCompiler.cs | 1 | 7 |
| Domain/Orders/OrderId.cs | 1 | 6 |
| Domain/Orders/OrderState.cs | 1 | 7 |
| Glossary.cs | 1 | 7 |
| Home/HomeSampleArea.cs | 1 | 14 |
| NullGuardExtensions.cs | 1 | 2 |
| ProcessRunner.cs | 1 | 7 |

值得下一批优先的：`OrderPanelParser.cs`（71 条，订单面板展示文案）、`Domain/Orders/OrdersGoalViewModel.cs`（38）、`Domain/Orders/OrderParser.cs`（20）、`Domain/Orders/OrderDetailPageText.cs`（15）、`Domain/Orders/OrderDetailViewModel.cs`（9）、`Localization.cs`（45 条是 `NavEn` 的中文 key 字典，属查询数据不是 UI 直接文案，迁移需改查表协议）。`ProductionService.cs`、`InductionService.cs`、`ComboWorkbenchService.cs`、`RecipeUpgradeService.cs`、`IadeReceiptService.cs`、`ProjectEditor.cs`、`TextValidationService.cs` 等仍是残余。

## 设计偏差 / 说明

1. gate 的「CJK」沿用原项目的 `[\u4e00-\u9fff]` 汉字口径（与 lead 给的约 1130 条同量级；实测起点 1115 条/60 文件，当前 462 条/49 文件）。全角标点自身不计 gate，但本批 11 个目标文件里的纯中文标点片段也一并资源化了，不在 462 条口径内。
2. AppNavigation 采用「data key + 惰性属性解析」而非直接 `CoreUxText.Get`，故另在 `test_windows_ux_i18n.py::_code_refs` 增加对 AppNavigation key 数据的收集；其余资源引用方式不变。
3. Home/Help 新增的是语义键 `home.*` / `help.*`（与旧 `HomeTranslations`/`HelpTranslations` 对齐），不是 `UxCode_` 前缀；这两组 96 个 key 不进旧的 `_ux_code_keys()` 集合，由新 gate 测试检查双语/占位符。en 仍走现有英文词典（行为不变），zh 才走 resw。
4. AppNavigation 的 en keywords 是 ASCII token 组合，不是逐个人工翻译；英文标题/区域/检索可用（en-US 无汉字且可搜英文 title）。
5. 未改 `GATES.json` / `SELF_AUDIT.json` / `conftest.py` / XAML / Rust / CLI；未 commit。`results/app/WINDOWS_IADE_I18N_LINT_BASELINE-2026-12-24.json` 是 gate 的 baseline 文件（按任务扩口径需要）。
