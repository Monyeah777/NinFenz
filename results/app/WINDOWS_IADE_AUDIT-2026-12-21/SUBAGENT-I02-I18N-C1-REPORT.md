# SUBAGENT I-02 I18N-C1 报告 · Workbench Agent / Consistency 页面与 Workbench Domain UI 文案迁入 resw

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：`Pages/WorkbenchPage.Agent.cs`、`Pages/ConsistencyPage.xaml.cs`、`Domain/Workbench/*` 的 UI 字面量。`Domain/Consistency/*` 扫描后无 CJK/全角 UI 字面量（只有注释），未改动。
- 未 commit；未改 i18n lint 脚本/基线阈值/基线文件（仍 1268）；未改 GATES/SELF_AUDIT/conftest（工作区里这几项修改在本轮开始前已存在，非本轮触碰）。未跑 i18n `--write`。
- 并发：`i02-i18n-c2` 同轮负责 Number/TaskCenter；共享 resw 与 `test_windows_ux_i18n.py` 为双方 append 共存（已互相 ping；最终 key 集合一致、双方断言均通过）。

## 做了什么

### 1) 两页代码后置 CJK 字面量迁到 UxText / resw（0 残留）

| 页面 | 原 CJK 字面量 | 迁移后 | 新增 key |
|---|---:|---:|---:|
| `WorkbenchPage.Agent.cs` | 53 | 0 | 42（`UxCode_Workbench_Agent*` 41 + 共享占位键 `UxCode_Workbench_NoDocTitlePlaceholder` 1） |
| `ConsistencyPage.xaml.cs` | 50 | 0 | 40（`UxCode_Consistency_*`） |

- 沿用 `UxText.Get` / `UxText.Format` 模式：静态文案 Get，带动态值的整句/片段改 `{0}`…位置模板（`AgentPlanCheckedWriteFormat`、`AgentStepProgressFormat`、`AgentExecutedFormat`、`AgentAdeFilterSummaryFormat`、`AgentCcosImportedFormat`、`PolicyCountFormat`、`StatusFailedFormat`、`RepairSuggestionsFormat`、`RepairAppliedFormat` 等），参数表达式/顺序与旧拼接一致。
- 复用既有同页同文案 key：`UxCode_Workbench_CoreNotLoaded`（4 处）、`UxCode_Workbench_SelectDocumentFirst`（1 处）；其余新增。
- `Agent` 页的“全部”过滤器改用 `UxCode_Workbench_AgentFilterAll`（zh 全部 / en All，对应 `WorkbenchPage_ComboBoxItem_36.Content` 的双语 XAML 值 `全部`/`All`），避免英文界面比较中文常量。
- 4 个只含全角标点的 UI 片段随整句模板一并资源化：Workbench 的 \" artifact：\" 片段；Consistency 跳转行里的两个全角分号片段 + \"（artifact=\"；不留在英文界面。
- zh-CN 值逐字取自旧 C# 字面量（含前后空格、引号、`\n` 语义）；en-US 为本轮手写译文（无 CJK、非空、≠ zh、占位符编号集合一致）。

### 2) Domain UI 文案（Domain/Workbench，5 文件，25→0 个 CJK 字面量）

| 文件 | 原→后 | 新 key |
|---|---:|---:|
| `AdeApplyCoordinator.cs` | 13 → 0 | 12 |
| `AdeArtifactApplier.cs` | 1 → 0 | 1 |
| `WorkbenchAssembleFlow.cs` | 8 → 0 | 7（其中 `PlaceholderDocTitle` 复用 `UxCode_Workbench_NoDocTitlePlaceholder`，与 Agent 页同源） |
| `WorkbenchJsonBoundary.cs` | 2 → 0 | 2 |
| `WorkbenchModels.cs` | 1 → 0 | 1 |

- 经既有 `CoreUxText.Get/Format` 桥读取同一套 resw（App 启动已有 `CoreUxText.Lookup = UxText.Get`；Core 测试由 `CoreUxTextTestCatalog.InstallZh()` 安装 zh 查表）。Domain 仍不依赖 XAML；未引用 App 的 `UxText`。
- `const string` 不能由查表得到：`AdeApplyCoordinator.UnsupportedMessage`、`WorkbenchAssembleFlow.{AllSourcesTitle,DefaultTitle,PlaceholderDocTitle}`、`WorkbenchAdeTask.ExpectedText` 改为 `static` 属性（`=> CoreUxText.Get(...)`），调用方与既有断言兼容。
- 注意：`WorkbenchJsonBoundary` 的 `goal`（导出/编辑）与 `WorkbenchAdeTask.ExpectedText` 是写进 plan/task 载荷的默认文案；现随 UI 语言本地化。zh 模式下逐字等同于旧值（Core 测试在 zh lookup 下通过），en 模式为英文。
- 未迁：`"Workbench result"`（ASCII 载荷默认值，非 CJK，测试锚点保留）、其余 ASCII 技术字段/错误码/schema 全部原样。
- Domain/Consistency 4 个文件无 CJK 字符串字面量（camel 标签 `[CONSISTENT]`/`[MISMATCH]`/`[MISSING]`/`[UNKNOWN]` 与 `…` 省略号保留）。

### 3) resw 双语同步（共享文件，并发 c2 共存）

- 向 `Strings/zh-CN/Resources.resw` 与 `Strings/en-US/Resources.resw` 各追加 **105** 个 key（42+40+23，其中占位键只算一次）：41 Agent + 1 共享占位 + 23 Domain + 40 Consistency。
- 写前重读磁盘并做 clash 检查；基于当时磁盘内容生成新文本，写前再次比对（若被并发改则重试），临时文件 + `os.replace` 原子替换；只追加不改既有 key。
- 写后（c2 再 append 87 key 之后）复核：zh / en 各 **3102** 个 `<data>`，key 集合相等；我的 105 key 值逐条 round-trip 相等；en 值无 CJK、非空、≠zh；占位符编号集合一致。
- `test_windows_ux_i18n.py::test_ux_code_keys_exist_in_both_languages_and_are_all_referenced` 在双方 append 完成后通过（无死 key / 无漏 key）。

### 4) 受影响测试锚点同步（只改文案来源，不放松行为断言）

- `app/tests/test_windows_workbench_typed_view.py`：新增 `_zh_copy(*sources)`（只读页面/Domain 源码中 `UxText`/`CoreUxText` 实际引用的 zh-CN resw 值，并断言 key 存在）；`combined` 追加 zh copy，旧中文锚点改查 pages+domain+zh copy；Domain 原 `"UxText." not in text` 改为 `(?<!Core)UxText\.`（允许 CoreUxText 桥、仍禁止 Domain 直连 App 资源）。新增 Agent 部分零 CJK 与路由锚点断言；新增 `test_workbench_domain_ui_copy_is_resourced_through_core_ux_text`（5 个 Domain 文件零 CJK 字面量 + 各自 key/CoreUxText）。
- `app/tests/test_windows_consistency_typed_view.py`：新增 `_zh_copy(page)`；旧中文文案锚点改为 `anchor in page or anchor in copy`；`自动重跑只读 check 复核` 检查并入 copy；追加 3 条 UxText 路由断言。控件/事件/确认闸/修复六条路径/snapshot 等行为断言不变。
- `app/tests/test_windows_ux_i18n.py`：`MIGRATED` 追加 `WorkbenchPage.Agent.cs`、`ConsistencyPage.xaml.cs`；末尾新增 `test_migrated_workbench_agent_and_consistency_copy_routes_through_ux_text`（两页 + 5 个 Domain 文件的 UxText/CoreUxText 路由）。共享文件也含 c2 的 Number/TaskCenter 行与断言。
- Core 测试：`WorkbenchViewTests`、`AdeApplyTests`、`A04BlockHelperTests` 的 `Run` 开头各加 `CoreUxTextTestCatalog.InstallZh();`；既有中文行为断言因此从真实 zh-CN resw 取值通过（沿用 UxStatesTests / ObjectModelerDomainTests 先例）。
- 未改 `test_v6_*.py`、`test_windows_i18n_lint.py`、`test_windows_i18n_resources.py`、`test_windows_a04_block_split.py`：v6 只查 ASCII/状态词/注释，A04 split 查 Core 测试文件中的中文（Core 测试字面量仍在，行为断言通过）。

## 验证证据（本机 2026-12-26）

| 检查 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_i18n_lint.py --json` | `ok: true, xaml_untagged: 0, cjk_code_literals: 1127, baseline: 1268`（本轮前 1268；本轮我范围贡献 ConsistencyPage 50→0 的 −50；其余为并发 c2 Number/TaskCenter 的下降。`WorkbenchPage.Agent.cs` 不在 lint 的 `Pages/*.xaml.cs` glob 内，其 53→0 用同一 LITERAL/CJK 正则单独测量） |
| 同 LITERAL/CJK 正则逐文件对照 | `WorkbenchPage.Agent.cs` 53→0；`ConsistencyPage.xaml.cs` 50→0；Domain/Workbench 25→0；合计 128→0 |
| MSBuild `app/windows/src/NFStudio.App/NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` | **exit 0**，CoreClient / App.Core / App 三项目生成；日志 0 error / 0 warning（`.ptc-tmp/i02-i18n-c1-msbuild.log`） |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0 / PASS**（含 WorkbenchViewTests / AdeApplyTests / A04BlockHelperTests 经 zh resw lookup 的断言） |
| pytest 26 文件 | **202 passed**（69.68s）：i18n lint/resources/ux_i18n、workbench_typed_view、consistency_typed_view、a04_block_split、a04_blocks_3、a04_blocks1_split、a05_cancellation、ux_states、ux_design_gates、ux_a11y_global、ux_a11y、ux_p2_appearance、ux_p2_illustration、ux_terms、xaml_wellformed、v6_pages、v6_page_behaviors、quality_ratchet、internal_quality_ratchet、v6_22_contract、v6_33_e2e、v6_36_e2e、v6_43_e2e、v6_46_e2e |
| `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)` |
| resw 一致性 | zh=en=3102；我的 105 key round-trip 相等；en 无 CJK/非空/≠zh；占位符编号集合一致 |
| 成员块/文件行数 | 未新增超出 ratchet 阈值的成员（最大工作页块 48 行不变；所有原行替换保持行数） |

## 遗留 / 说明

- 未做真实 WinUI 运行态验证（未启动应用逐页点击、未切 en-US 实机走查、未做读屏器/截图、未重跑 PRI dump）；本轮证据为静态门 + MSBuild + Core 测试 + pytest gate。英文译文为本轮手写，未经母语人工审校。
- 未跑 `app/tests` 全量（只跑上表 26 文件 202 项 + Core tests）。
- i18n 基线文件 `results/app/WINDOWS_IADE_I18N_LINT_BASELINE-2026-12-24.json` 保持 1268（未 `--write`），当前实际 1127；更新留给 lead。
- 全局剩余 1127 个 `Pages/*.xaml.cs` CJK 字面量（其他页面组），以及 Domain 其它目录的 UI 文案，不在本轮范围。
- 设计说明：Domain 的 `const` UI 常量改为 `static` 属性以走 resw 查表；`goal`/`expected` 载荷默认文案随 UI 语言变化（zh 字节不变，en 为英文）；`"Workbench result"` ASCII 载荷未改。
- 共享 `Strings` 与 `test_windows_ux_i18n.py` 有并发 c2 的 87 key/追加断言共存；最终双方验证均通过。工作区里 `app/results/GATES.json`、`SELF_AUDIT.json` 的修改在本轮前已存在，非本轮触碰。未 commit。

## 触及文件

- 改：`app/windows/src/NFStudio.App/Pages/WorkbenchPage.Agent.cs`、`Pages/ConsistencyPage.xaml.cs`；`NFStudio.App.Core/Domain/Workbench/{AdeApplyCoordinator,AdeArtifactApplier,WorkbenchAssembleFlow,WorkbenchJsonBoundary,WorkbenchModels}.cs`；`Strings/{zh-CN,en-US}/Resources.resw`（各 +105 key，与 c2 的 +87 共存）。
- 改测试：`app/tests/test_windows_workbench_typed_view.py`、`test_windows_consistency_typed_view.py`、`test_windows_ux_i18n.py`；`app/windows/tests/NFStudio.App.Core.Tests/{WorkbenchViewTests,AdeApplyTests,A04BlockHelperTests}.cs`（各 +1 行 InstallZh）。
- 新：本报告。
- 未改：i18n lint 脚本/基线文件、GATES.json、SELF_AUDIT.json、conftest、Domain/Consistency/*、其它页面/Domain。
