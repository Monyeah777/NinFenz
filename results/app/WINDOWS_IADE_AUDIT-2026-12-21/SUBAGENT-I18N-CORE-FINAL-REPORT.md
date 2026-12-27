# SUBAGENT I18N-CORE-FINAL 报告 · 全源 source CJK 清零（CoreA + CoreB）

- Timeline：`tree=tree-1f64f5597aee964a` / `task=i18n-core`
- 起点 HEAD：`1241cceb5500c9fba6633b3f05d29106bcf71b1d`。未 commit；未改 `GATES.json` / `SELF_AUDIT.json` / `conftest.py`；未回滚或覆盖他人未提交文件。
- 分工：i18n-core-final-a 负责 12 个 top 文件（`OrderPanelParser`、`Localization`、`OrdersGoalViewModel`、`ActionUndo`、`OrderParser`、`InductionService`、`CapabilityCatalog`、`ComboWorkbenchService`、`OrderDetailPageText`、`IadeReceiptService`、`ProductionService`、`ProjectEditor`）；i18n-core-final-b 负责其余 37 个文件、gate allowlist、共享测试与 baseline。本报告由 final-a 汇总，CoreB 数字由 final-b 提供并与当前 resw / HEAD baseline 交叉核对。

## 做了什么

### 1) gate：逐文件棘轮保留，新增 exact-literal 纯数据 allowlist（final-b）

`scripts/windows_i18n_lint.py`：

- 仍为全 `app/windows/src/**/*.cs`（排除 bin/obj）**605 文件**扫描，schema 仍为 `nf-windows-i18n-lint-baseline/2`；legacy 字段 `xaml_untagged` / `cjk_code_literals` 语义不变（均 0）。
- 新增 `SOURCE_ALLOWLIST: {相对路径: [(精确字面量, count, category, reason)]}`。只豁免「明确判为非用户文案」的精确 C# 字面量：count 用尽一个少一个（多出的重复照常计入残余）；陈旧/重复/无 CJK/缺 category 或 reason 由 `_allowlist_problems()` 报出且 `--check` 失败，不能悄悄把新增 UI 文案洗进 allowlist。
- `_scan_source()` 输出现有 `cjk_literals/cjk_chars/residual_files`（只计非豁免项）之外，新增 `allowlisted_literals` / `allowlisted_chars`；`--check` 摘要新增 `source_allowlisted_*` / `allowlist_problems`。逐文件棘轮逻辑（任何文件比基线多、或新文件含 CJK 即 `regressed_files`）未放宽。
- `app/tests/test_windows_i18n_lint.py`：零残余可达的下限断言（`>=0`）、合成样本验证逐文件回涨与「基线收紧后残余高报回退」、allowlist 活/计数/理由 tests、CoreA/CoreB 前缀纳入双语/占位符 parity 检查。
- `app/tests/test_windows_ux_i18n.py`：`_code_refs()` 增扫 `CoreClientText.Get/Format` 与 CoreClient 项目（final-b 的 CoreClient.cs 桥接），`keys == refs` 仍严格相等。

baseline 由 final-b 以 `windows_i18n_lint.py --write` 重写（当时双方源码均已落盘）：

```json
{"schema":"nf-windows-i18n-lint-baseline/2","files_scanned":605,"cjk_literals":0,"cjk_chars":0,"residual_files":{},"allowlisted_literals":24,"allowlisted_chars":151}
```

### 2) CoreA：12 个 top 文件全部清零（final-a）

| 文件（`app/windows/src/NFStudio.App.Core/` 下） | 迁移前 Han 字面量/汉字 | 迁移后 | 新增 `UxCode_CoreA_*` key |
|---|---:|---:|---:|
| `Domain/Orders/OrderPanelParser.cs` | 71 / 410 | 0 | 77 |
| `Localization.cs` | 45 / 241 | 0 | 0（删除旧词典，导航由既有 resw 拥有） |
| `Domain/Orders/OrdersGoalViewModel.cs` | 38 / 244 | 0 | 38 |
| `ActionUndo.cs` | 29 / 160 | 0 | 29 |
| `Domain/Orders/OrderParser.cs` | 20 / 98 | 0 | 15 |
| `InductionService.cs` | 20 / 152 | 0 | 21 |
| `CapabilityCatalog.cs` | 17 / 62 | 0 | 17 |
| `ComboWorkbenchService.cs` | 17 / 173 | 0 | 18 |
| `Domain/Orders/OrderDetailPageText.cs` | 15 / 87 | 0 | 14 |
| `IadeReceiptService.cs` | 14 / 67 | 0 | 12 |
| `ProductionService.cs` | 13 / 66 | 0 | 7（6 Get + 1 Format） |
| `ProjectEditor.cs` | 13 / 61 | 0 | 13 |
| **合计** | **312 / 1821** | **0** | **261** |

- 方式：每条汉字字面量原位改为 `CoreUxText.Get("UxCode_CoreA_<Area>_<NNN>")`；插值 1 条 `$"不支持的导出格式: {format}"` → `CoreUxText.Format("UxCode_CoreA_Production_ExportUnsupportedFormat", format)`；`ActionUndoCopy.SaveSavedDetail` 合并为 `CoreUxText.Format("UxCode_CoreA_ActionUndo_SaveSavedDetailFormat", detail)`（zh `已保存：{0}` / en `Saved: {0}`）。拼接顺序、空格、全角标点逐字保持，zh-CN 资源值即旧 C# 字面量的运行期值。
- `zh-CN`：逐字旧文案；`en-US`：全部手写、非空、无汉字、与 zh 不同、`{n}` 占位符编号集合一致。261 个 key 中 246 个 zh 含汉字 + 15 个纯中文标点片段（如 `（`、`）`、`：`、`）\n`、`）· by=`、` · blocked：`）；其中 2 个是 Format。
- **多迁了纯全角标点片段**：它们不在 lint 的汉字口径里，但若留在拼接中 en 会夹中文标点，因此一并资源化（15 个 key），使 en 拼接干净；不影响 gate 的 312 字面量数字。
- `ActionUndoCopy.RefreshLink()` 的 `↻` 是非语言符号，保留字面量，不建 key。
- 一些源拼接连原始计数没有复数槽：en 用 `hard blocker(s)` / `requirement(s)` / `row(s)` 式写法（不新增语法/不改结构）。

#### Localization.cs 特殊处理（设计偏差）

- 旧 `NavEn` 是 45 条「中文 → 英文」查表词典（上一轮报告的「查询数据，非 UI 直接文案」）。本轮不把它放 allowlist，而是**删除词典**：导航标题唯一来源改为 `Strings/{zh-CN,en-US}/Resources.resw` 的既有 `UxCode_Nav_Title_*`（+ MainWindow XAML `x:Uid`）。
- 同步删除 `Localization.Nav(string)` / `Localization.NavEnglish(string)`（全仓仅 `MainWindow.xaml.cs` 与 `Program.cs` 调用）；`MainWindow.xaml.cs` 删掉 `if (Localization.IsEnglish) foreach (NavPanel.Children) Localization.Nav(...)` 的旧词典改写循环。x:Uid 已按资源语言本地化按钮，不再需要二次改写。
- `Localization.En` 壳层词典与 `T(key, zh)` 保持不动（`shell.*` / `main.mode*` 等仍由它提供 en，未被本轮改动）。
- `Program.cs`：把 `Localization.Nav("工作台")` 双语言断言改为 `CoreUxText.Get("UxCode_Nav_Title_workbench") == "工作台"`（zh resw）+ `AppNavigation.DisplayTitle`/`Search` 的 en 断言；`Localization.T` 的 zh/en/fallback 断言原样保留。
- `test_windows_i18n_resources.py`：删 `_nav_en_dictionary()`；改为直接断言 45 个中文导航 Button 的 en-US `<uid>.Content` 非空、无汉字、与 zh-CN 不同、45 条译文互不重复、且不与中文文案集合冲突；另断言 `Localization.cs` 不再含 `NavEn`、`MainWindow.xaml.cs` 不再调用 `Localization.Nav`。

#### OrderDetailPageText 的 const → static 属性

`NoOrderPath` / `UnknownReadFailure` / `OrderNotLoaded` / `NoAddressToCopy` / `ParamSaved` / `NoPendingParamSave` 这 6 个 `public const string` 改为 `public static string => CoreUxText.Get(...)`（方法调用不是编译期常量）。调用点只做读取/比较，不受影响；Core 测试仍通过。

#### ActionUndo en 单测的适配

`ActionUndoCopy` 不再读 `Localization.IsEnglish` 内联英文，而走 `CoreUxText`。Core 测试的 `CoreUxTextTestCatalog.InstallZh()` 只装 zh-CN map，所以 `ActionUndoTests.cs` 新增 `WithEnglishCatalog`：在既有 `Localization.SetLanguage("en-US")` 后临时把 `CoreUxText.Lookup` 换成 en-US resw 的 map（模拟 App 的 ResourceLoader），`finally` 恢复原 Lookup；英文断言（`Edit slot` / `Can undo` / `Saved: demo` / 无 CJK）**未改一字**。未改共享 `CoreUxTextTestCatalog` 的 zh 默认约定（它被 final-b 加了 `CoreClientText.Lookup` 接线，不属本项）。

### 3) CoreB：其余 37 文件 + 数据类 allowlist（final-b）

- 起点 37 文件 = **150 条 / 1078 汉字**；30 文件 **126 条 / 927 汉字**迁入 resw，新增 **120 个 `UxCode_CoreB_*` key**（119 条来自 Han 字面量 + 1 条 TextValidation 列表分隔符 `、→ ,`；其中 8 个 Format：`NullGuard_001`、`HomePaths_004`、`ProductionWorkbench_001/002/003`、`WorkbenchCodeOps_003/004`、`RecipeUpgrade_011`）。
- `NFStudio.CoreClient/CoreClient.cs` 的 7 条经**同文件**新增 `CoreClientText` 桥（`Lookup` 在 `App.xaml.cs` 与 `CoreUxTextTestCatalog.InstallZh` 安装），未新增源文件 → `files_scanned` 仍 605。
- 8 文件 **24 条 / 151 汉字**留在源码，逐条进 `SOURCE_ALLOWLIST`（原中文保留，**不假翻译**）：`keyword_data` = AgentPlanFactory 2、CommandSupport 7；`match_pattern` = SecurityService 3、StyleFingerprintService 2、StyleProfileService 1；`llm_prompt` = StyleProfileService 2、BatchTranslationService 3、TranslationService 3、Glossary 1。理由分别写明是「意图关键词/输入匹配数据」「正则分析/检测词表」「只给模型的提示词，不面向用户展示」。

### 4) 我改的测试/静态契约（只改「旧中文锚点在哪读」，不改期望文案）

- `app/tests/test_windows_i18n_resources.py`、`app/tests/test_capability_registry.py`（`digest 校验失败` 锚点改为 `CoreUxText.Get("UxCode_CoreA_Capability_013")` 源码路由 + zh-CN resw 值仍含旧文案）、`app/windows/tests/NFStudio.App.Core.Tests/Program.cs`、`ActionUndoTests.cs`（见上）。
- 其余相关静态测试（`test_windows_ux_undo.py`、`test_windows_orders_typed_view.py`、`test_windows_order_detail_typed_view.py`、`test_windows_induction_typed_view.py`、`test_induction_cli.py`、`test_v6_14/15_contract.py`、`test_windows_a04_blocks_3.py`、`test_windows_a05_cancellation.py`、`test_windows_commandpalette_typed_view.py`、`test_windows_combo_workbench_typed_view.py`、`test_windows_workspacebundle_typed_view.py`、`test_windows_workbench_typed_view.py`、`test_windows_ux_responsive.py`、`test_windows_ux_save_shortcuts.py`、`test_windows_a03_order_detail_migration.py`、`test_capability_registry.py`）**未改**，直接复跑通过。

## 验证（本次改动后的实测）

- `dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Debug --nologo -v q` → **已成功生成，0 warning / 0 error**。
- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Debug --no-build` → **exit 0**；日志尾：`PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`。含 ActionUndoTests en-US 路径、OrdersGoal、OrderDetail、Induction、Capability 等。
- `python scripts/windows_i18n_lint.py --check` → **exit 0**：`ok=true, xaml_untagged=0, cjk_code_literals=0, source_files_scanned=605, source_cjk_literals=0, source_cjk_chars=0, source_residual_files=0, source_allowlisted_literals=24, source_allowlisted_chars=151, regressed_files=[], allowlist_problems=[]`。
- `python -m pytest -q app/tests/test_windows_i18n_lint.py app/tests/test_windows_ux_i18n.py app/tests/test_windows_i18n_resources.py` → **39 passed**。
- 全量 `app/tests/test_windows_*.py` → **682 passed, 2 failed**（94.96s），两个 fail 均非本工作流引入：
  1. `test_windows_gates_freshness.py::test_gates_freshness_green_blocking`：evidence guard 报 `state=stale`、`gate inputs differ from HEAD`（工作区多人未提交改动 + 本轮明确不 commit、不刷新 GATES/SELF_AUDIT；需 lead 提交后按正常流程 refresh）。
  2. `test_windows_internal_quality_ratchet.py::test_windows_internal_quality_ratchet_green`：`ensure_calls: 102 -> 103`。来自开工前已在工作区的并发改动 `app/windows/src/NFStudio.App/Pages/WorkbenchPage.Agent.cs` 新增的 `if (!_svc.Ensure() || !CheckDocument()) return;`（diff 已核）；我的 12 文件 diff 无新增 `Ensure`。

## 残余

- **非 allowlist 的 source CJK 残余 = 0**：`residual_files={}`，`cjk_literals=0`，`cjk_chars=0`（全 605 文件）。i18n-core 的 source 清理目标已达成。
- `SOURCE_ALLOWLIST` 仍有 **24 条 / 151 汉字 / 8 文件**：全部是纯数据/非用户文案（意图关键词、匹配正则/词表、LLM prompt），已在 gate 里逐条写明 category+reason+count；不是未做完的翻译。若后续要连这些中文也移出代码，需要改查表/提示词协议，属另一任务。
- `GATES.json` / `SELF_AUDIT.json` / conftest 未改（按任务要求）；commit 与证据刷新留给 lead。当前 gates_freshness 红是未提交所致，不是 i18n 回归。
- `ensure_calls` 质量棘轮的既有并发增量（见上）不在本任务文件内，未越权修改他人文件。

## 设计偏差 / 说明

1. **Localization 用删除词典而不是 allowlist**：旧 NavEn 词典是用户可见导航译文的重复数据源；现只有 resw 一个来源。`Localization.Nav`/`NavEnglish` 被移除（已 grep 全仓调用点并同步改 MainWindow、Program.cs、i18n_resources 测试）。
2. **英文语言上下文**：Core 文案的 en 现在跟 `CoreUxText.Lookup`（App 里是 `UxText.Get` → `ResourceLoader` 语言，与上一批已迁移 Core 文件一致）。`ActionUndoCopy` 不再用 `Localization.IsEnglish`（NFSTUDIO_LANG）。即：`NFSTUDIO_LANG=en-US` 只影响仍走 `Localization.T`/HomeTranslations 的壳层文案，不单独切换 resw 的 Core 文案；若产品要求该 env 覆盖 resw 语言，需让 App 设 `ApplicationLanguages.PrimaryLanguageOverride`（既有架构问题，超出 i18n-core，本轮未改）。Core 单测用临时 en-US resw lookup 模拟该资源语言环境。
3. **OrderDetailPageText 的 6 个 const 变 static 属性**（见上）——为了让 `CoreUxText.Get` 生效且保持 zh 值逐字不变；调用点均只读取/比较，编译与 Core 测试通过。
4. **超出 Han 口径的资源化**：15 个纯全角标点片段也迁入 resw（不在 gate 的 312 字面量里），避免 en 字符串残留中文标点。
5. **计数/复数**：源拼接用裸计数，en 以 `(s)` 形式保持中性（如 `hard blocker(s)`），没有新增复数引擎。
6. CoreB 的 allowlist 说明见 §3；未把任何用户可见文案塞进 allowlist。
