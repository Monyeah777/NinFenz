# SUBAGENT-UX-I18N-REPORT — UX P1-4 代码后置 i18n 第一轮（Workbench / ComboWorkbench）

- 日期：2026-12-25
- timeline：tree-9feff3696d8fd064 / task ux-p1-4
- 状态：有界一轮已完成；`cjk_code_literals` 2925 → 2623（-302）。未改 threshold / GATES / conftest / tests list；未 commit/reset；未跑 `windows_i18n_lint.py --write`（baseline 留给 lead 更新）。

## 做了什么

1. **新增 App 层资源助手 `app/windows/src/NFStudio.App/UxText.cs`**：使用 `Microsoft.Windows.ApplicationModel.Resources.ResourceLoader`（Windows App SDK 1.7）读取 `Strings/{zh-CN,en-US}/Resources.resw`；`Get(key)` 查表，`Format(key, args...)` 用当前文化格式化 `{0}` 占位符。缺失 key 时返回 key 本身（不静默回退中文字面量），异常被吞并后回退 key。页面命名空间 `NFStudio.App.Pages` 直接解析到该类型，无需改 XAML。
2. **迁移两个最大且最主线的代码后置文件**：
   - `Pages/WorkbenchPage.xaml.cs`：161 → 0 个 CJK 字符串字面量（`UxText.Get` 120 个 key + `UxText.Format` 17 个 key，140 处调用点）。包括状态栏、浮出面板标题/按钮、对话框、错误提示、键盘快捷键说明、示例数据（SampleModuleJson 的 `简报体` 标题、示例文档、分页样本标题/正文）。`SampleModuleJson` 从 `const` 改为 `static readonly` 以注入本地化标题。
   - `Pages/ComboWorkbenchPage.xaml.cs`：141 → 0 个 CJK 字符串字面量（128 个 CJK key + 9 个仅含全角标点的 key，153 处调用点）。包括根目录提示、候选/并集/去重/用量/缺口、相容性报告块、物化/建单状态与 Recipe 链接、ack 提示。全角标点（`（state=`, `）`, `【】`, `，`, `；` 等）一并资源化，避免英文界面残留中文标点。
3. **resw 双语同步**：两个 `Resources.resw` 各追加 **274** 条（`UxCode_Workbench_*` 137 + `UxCode_Combo_*` 137），中文值逐字等于原 C# 字面量（换行/前后空格用 `xml:space="preserve"` 保留），英文为本次人工翻译（非机器翻译、非母语审校）。resw 条目各 1986 → 2260；zh/en key 集合相等；原有 1986 条未动。
4. **新增回归门 `app/tests/test_windows_ux_i18n.py`（5 tests，未加入任何 tests list）**：
   - `UxText.cs` 确实使用 Windows App SDK `ResourceLoader.GetString`；
   - `UxCode_*` 资源在两个语言都存在且非空、en 不含 CJK 且 != zh；274 个 key 与代码中 `UxText.Get/Format` 引用集合**严格相等**（无死 key、无漏 key）；
   - 新 key 不落入任何页面 `x:Uid` 的 `<PageStem>_` 命名空间（不与 `test_windows_i18n_resources.py` 的“页面前缀”约束冲突）；
   - 两个已迁移文件的 CJK 字符串字面量必须为 0；
   - 抽样验证 key 路由（`CoreNotLoaded`, `AdeEntered`, `CompatReportTitle`, `DocumentOpened`, `SepModules`）。

## 计数证据

`python scripts/windows_i18n_lint.py`（不带 --write）输出：

```json
{"ok": true, "xaml_untagged": 0, "cjk_code_literals": 2623, "baseline_cjk_code_literals": 2925}
```

- `cjk_code_literals`：2925 → **2623**（-302，约 -10.3%）；按文件扫描：Workbench 161→0，Combo 141→0。
- `xaml_untagged`：0（未改任何 XAML）。
- 未被本任务修改的计数门经测试确认保持：Pages 82、页面 x:Uid 1893、静态文本属性 1939、page_buttons 685、MainWindow buttons 77。
- 新 key 数量：**274**（英文/中文各 274 值；zh/en key 集合一致）。
- **baseline 未 --write**：`results/app/WINDOWS_IADE_I18N_LINT_BASELINE-2026-12-24.json` 仍是 2925；lead 需执行 `--write` 才能把新计数 2623 记录为基线。
- 迁移后剩余：**2623** 个 CJK 字面量，分布在 **78** 个 `Pages/*.xaml.cs`（4 个文件为 0：Workbench、ComboWorkbench，以及原本为 0 的 OrderDetail、Incremental）。剩余最多的文件（当前扫描）：DomainPackWizard 97、ObjectModeler 87、Recipe 85、Dataset 84、Iade 82、Length 75、Impact 68、Variables 66、Candidates 66、SlotTasks 65、AiActions 65、Point 64、Number 64、HumanConfirm 64、Recording 63、Diff 62、FormPreview 61。

## 验证

- **MSBuild Release x64：0 error**（本任务改动后）：`MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` → CoreClient / App.Core / App 三项目成功，`MSBUILD_EXIT=0`。
  - **收尾复跑时**出现并发失败：`NFStudio.App.Core/ActionUndo.cs(148,32): error CS1503`（未跟踪文件，是其他并发代理的改动，不是本任务文件）。本任务的改动已在先前成功的整构建中编译通过；本代理没有修改/回滚该文件。
- **Core tests PASS**：`dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` → `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`，`CORE_TESTS_EXIT=0`。
- **i18n / xaml / UX / V6 静态门**：`python -m pytest` 选定 16 个文件 → 88 tests 中 **87 passed，1 failed**。失败项是 `test_windows_internal_quality_ratchet_green`，原因是其他并发代理新增代码导致 ratchet 指标上升：`get_value_generic 252→256`、`json_node 176→180`、`json_object 1860→1868`、`member_blocks_ge_60 21→23`。**本任务 diff 对该 ratchet 贡献为 0**（逐文件对比 HEAD：Workbench 的 get_value/json_node/json_object/ensure_calls 分别 64→64 / 6→6 / 23→23 / 12→12，member blocks 94→94、max 54；Combo 全为 0→0，member blocks 32→32、max 38；新增 UxText.cs 上述 smell 均 0 且无 ≥60 行成员块）。其余 87 个测试全过，含 `test_windows_i18n_resources.py`（9 tests，含既有 1893/1939/1505 等硬计数）+ `test_windows_i18n_lint.py`（2 tests，合计 11 passed）、新 `test_windows_ux_i18n.py`（5 tests）、`test_windows_xaml_wellformed.py`、`test_windows_quality_ratchet.py`、`test_windows_ux_*.py`、`test_windows_v6_pages.py`、`test_windows_v6_page_behaviors.py`、`test_windows_doc_numbers.py`。
- **PRI 双语实证**：重新构建后用 `makepri.exe dump` 解析 `NFStudio.App.pri`（`.nf-cache/pri_dump.xml`，1,197,478 bytes）：**274/274** 个 `UxCode_*` NamedResource 同时带 `Language-ZH-CN`（isDefault=true）与 `Language-EN-US` candidate，值逐条与 zh/en resw 内容相等（0 missing，0 mismatch）。这证明资源已进 App 的资源索引；**未做运行中 WinUI 实机加载验证**。
- **未跑**：`NFStudio.UiSmoke` / `IadeSmoke` 等真实桌面冒烟（未验证运行中 `ResourceLoader` 的实际取值与悬停/浮窗文案；PRI + 编译 + 静态门为本次证据）；未做 en-US 实机界面截图；未做母语者译文审校。

## 残留 / 未迁

- **剩余 2623 个 CJK 代码后置字面量仍在 78 个 Pages/*.xaml.cs**（上一节列出 top 文件）；本轮只做了两个最大且最主线页面，未继续扩散到 DomainPackWizard/ObjectModeler/Recipe/Dataset/Iade 等。
- `MainWindow.*.cs` 原有 `Localization.T(key, zh)` 方式未改（它们不在 `cjk_code_literals` 扫描面内；zh 字面量保留作为 fallback）。本轮的 `UxText` 只服务 Pages 代码后置。
- `UxText` 的资源缺失策略是显示 key（便于暴露漏 key），不是回退中文；运行时若 PRI 未正确加载会看到 `UxCode_*` key。已用 PRI dump 与静态门覆盖，但未做真机运行校验。
- 英文译文为本次手写翻译；个别技术/状态句的英文表达未做母语审校。
- **并发脏状态**（不是本任务造成，勿归因）：收尾时 `ActionUndo.cs(148,32)` CS1503 导致最新一次整构建失败；`windows_internal_quality_ratchet --check` 因并发新增文件而 REGRESSED（见上）。需要相应代理修复或 lead 统一处理。
- i18n lint baseline 仍为 2925（未 --write）；lead 需更新。

## 设计偏差

- 没有往 `Localization.cs` 的 C# 词典加中文 fallback（那样 CJK 字面量仍留在 `.xaml.cs`，lint 计数不会下降）；改为 App 层 `UxText` + resw `ResourceLoader` 的真资源路径，key 命名 `UxCode_<Page>_<Semantic>`，与既有 `x:Uid` 的 `<PageStem>_<name>` 命名空间隔离。
- 为保证英文界面不残留中文标点，额外迁移了 9 个全角标点 key（它们本身不在 `cjk_code_literals` 计数内）；同时迁移了两个文件中的示例/演示数据字符串（否则会残留中文样本内容），因此 key 数（274）不等于字面量下降数（302 个被 lint 计数的片段）。
- 新增了 `UxText.cs` 与 `test_windows_ux_i18n.py` 两个新文件；未改任何 `.xaml`、`MainWindow`、threshold/GATES/conftest/tests list、`scripts/windows_i18n_lint.py`。
- 迁移脚本与中间映射只放在 `.nf-cache/`（git 忽略），未作为仓库交付物；如需复跑/扩批可让 lead 决定是否提取为正式工具。
