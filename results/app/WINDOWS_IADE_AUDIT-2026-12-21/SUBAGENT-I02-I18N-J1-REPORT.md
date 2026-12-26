# SUBAGENT I-02 I18N-J1 报告 · Workbench.Ade / CommandPalette / AiLedger 三页及 AiLedgerText 文案迁入 resw

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：`Pages/WorkbenchPage.Ade.cs`、`Pages/CommandPalettePage.xaml.cs`、`Pages/AiLedgerPage.xaml.cs`、`Domain/AiLedger/AiLedgerText.cs`。
- 未 commit；未改 lint 脚本 / lint baseline / `app/results/GATES.json` / `app/results/SELF_AUDIT.json` / `conftest.py` / 任何 XAML / 任何 Rust 或 CLI 契约。
- 共享 resw 与 `app/tests/test_windows_ux_i18n.py` 的写入均在 `.ptc-tmp/i02_g_resw.lock` 互斥锁内重读磁盘、整体写入、临时文件 `os.replace`、保持 LF。本轮期间未见并发方改动；开始前已有的 `app/results/GATES.json`、`app/results/SELF_AUDIT.json` 修改与 untracked 文件未触碰。

## 做了什么

### 1) 四个文件 CJK 字符串字面量全部归零（共 66 → 0）

| 文件 | 迁移前字面量 | 迁移后 | 新增 key |
|---|---:|---:|---:|
| `Pages/WorkbenchPage.Ade.cs` | 20 | 0 | 8（另复用 2 个既有 key） |
| `Pages/CommandPalettePage.xaml.cs` | 18 | 0 | 15 |
| `Pages/AiLedgerPage.xaml.cs` | 17 | 0 | 11 |
| `Domain/AiLedger/AiLedgerText.cs` | 11 | 0 | 9 |

- 页面走 `UxText.Get` / `UxText.Format`；Domain 走 `CoreUxText.Get` / `CoreUxText.Format`。zh-CN 文案逐字沿用旧字面量（含全角标点、空格、`…`、`·`、`→` 与换行）；en-US 为手写整句译文，占位符集合与 zh 一致。
- 含变量的旧拼接改成整句编号模板，参数顺序与原拼接一致：
  - Workbench.Ade：任务创建状态、加入步骤提示、多步应用统计、artifact 回滚、通用回滚行（claim/annotation/block 共用同一模板，参数为各自 id）；回滚失败前缀复用既有 `UxCode_Workbench_RollbackFailed`，选节点提示复用既有 `UxCode_Workbench_SelectAdeNodeFirst`（该 key 已在 `WorkbenchPage.xaml.cs` 使用）。
  - CommandPalette：最近历史行、能力目录元信息/搜索元信息、我的动作行与元信息、命令计数、未接页面提示、目录不可用提示；`MyActions` 不可用前缀一次 key 用于两句分支。` [deprecated→`、路由显示拼接等纯 ASCII 标记按原样保留。
  - AiLedgerPage：数据根说明整句模板（未就绪 fallback 用独立 key）、失败原因前缀、清空/帮助读屏说明、五处 `核心服务未就绪` 共用一个 key、五个失败前缀。`ShowError` 前缀一次 lookup 同时赋 `FailureReasonText.Text` 与 `AutomationProperties.Name`。
  - `AiLedgerText`：`History` / `Append`（三种 head + 回执模板）/ `Trace` 摘要 / trace 每条首行 / `Verify` 摘要 / `Export` 摘要改为整句模板。`Append` 的 head 选择逻辑（`AddedTruth || AlreadyTruth`，再优先 `AlreadyTruth`）与 `AppendReceiptFormat` 中的真实换行逐字保持；`RecordLine`、`HistoryRow`、`IssueLine`、`AppendTraceItem` 的其它 ASCII 字段行按原样留在代码（原本即无 CJK 字面量）。
- 无接口/行为改动：五个 AiLedger handler 的 `_svc.AiLedger is not { } ledger`、typed view model/parser/text 调用与参数顺序、`Err`/`ShowError`/`ClearErrors`、`AutomationProperties.SetName`、键盘处理；CommandPalette 的全部 handler、`_svc.Ensure()` 2 处、`_workspace.Commands`/`CommandNl.Resolve`/`CommandHistory` 调用与路由表；Workbench.Ade 的 `AdeApplyCoordinator.TryApply`/`AdeArtifactApplier.Apply`/rollback 栈/`SaveAdeTrace` 均未改。

### 2) resw 双语同步（本任务共 +43 key）

- 前缀分布：`UxCode_Workbench_*` 8 个（Ade 页面）、`UxCode_CommandPalette_*` 15 个、`UxCode_AiLedger_*` 20 个（页面 11 + Domain 9）。
- 向 zh-CN / en-US `Resources.resw` 各追加 43 条 `<data>`：快照 4076 → 4119 条/语言；`UxCode_` 2090 → 2133 且与 `_code_refs()` 集合相等；zh/en key 集合相等，不删改既有条目。
- 写入时的一个过程错误已当场修正：首版追加脚本把列表下标取成了 key 名/zh 值；在锁内确认 43 条全部是本任务误写值后，以本任务首个 key 的块起点重写末段并回读逐条等于预期 zh/en（无其它 key 混入）。最终 `git diff --numstat`：两个 resw 各 +44/-0 行（43 条 `<data>` + `AppendReceiptFormat` 值内嵌 1 个物理换行）。
- 回读：zh/en 各 4119 条 `<data>`，本任务 43 key 逐条等于预期（bad 0）；占位符集合 parity bad 0；en 无 CJK、en 与 zh 不同；resw LF、无 BOM、以 `</root>\n` 结尾。
- `UxCode_AiLedger_AppendReceiptFormat` 的 zh/en 值均含真实换行（`...append_digest={5}\n{6}`），以保留 `Append` 回执 head 行 + `RecordLine` 的旧输出。

### 3) 测试锚点改读 zh resw（未放松断言）

- `app/tests/test_windows_workbench_typed_view.py`：原有 anchors 本已通过 `_zh_copy` 合并真实 zh resw 值，本轮补充 `WorkbenchPage.Ade.cs` 的 CJK 字面量 0、`UxText.` 接入及 10 个 key（2 复用 + 8 新增）的源码锚点；未删除任何旧断言。
- `app/tests/test_windows_commandpalette_typed_view.py`：新增 `_zh_copy`；旧中文/混合文案锚点改由 `page + 真实 zh resw 引用值` 命中；代码形状锚点更新为新的 `UxText.Get/Format` 写法，并新增 5 条资源路由断言。路由表、控件、handler、服务调用等结构断言不变。
- `app/tests/test_windows_ailedger_typed_view.py`：新增 `_zh_copy`；`AiLedgerText.cs` 与 `AiLedgerPage.xaml.cs` 旧中文锚点合并真实 zh resw 值检查；`FailureReasonText` 旧拼接锚点改为 `prefix` 局部变量的 3 条精确源码锚点；新增页面 11 条、Domain 9 条资源路由断言。其余解析/边界/服务契约断言不变。
- `app/tests/test_windows_ux_i18n.py`：`MIGRATED` 追加 `WorkbenchPage.Ade.cs`、`CommandPalettePage.xaml.cs`、`AiLedgerPage.xaml.cs`；尾部新增 `test_migrated_workbench_ade_commandpalette_ailedger_copy_routes_through_ux_text`（4 文件 CJK 字面量 0、旧中文不在源码、全部新旧 key 的 UxText/CoreUxText 路由、`UxCode_CommandPalette_*`/`UxCode_AiLedger_*` 全部双语不空/无 CJK/有译文/占位符 parity、Workbench Ade 8 个新 key 同样逐条校验）。
- Core 测试：`app/windows/tests/NFStudio.App.Core.Tests/AiLedgerViewTests.cs` 的 `Run` try 首行加 `CoreUxTextTestCatalog.InstallZh();`；原有 zh 逐字期望值不改，改为经真实 zh-CN resw lookup 校验。
- 修改后的 9 个 .cs/.py 文件均 UTF-8 无 BOM、LF、末尾换行。

## 验证证据（本机 2026-12-26，最终工作区）

| 检查 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_i18n_lint.py --check` | **`{"ok": true, "xaml_untagged": 0, "cjk_code_literals": 207, "baseline_cjk_code_literals": 242}`**，exit 0。开始时 242 → 最终 **207（实测 −35）**；baseline 文件未改（仍 242）。注意：lint 的 `PAGES.glob("*.xaml.cs")` 不计 `WorkbenchPage.Ade.cs`（该文件 20 个字面量本就不在 242 内），也不计 Domain；计入的下降为 CommandPalette 18 + AiLedger 17 = 35。`xaml_untagged` 0。 |
| VS 2022 Community `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal -clp:Summary` | **exit 0；0 个警告 / 0 个错误**（34.38s；NFStudio.CoreClient → NFStudio.App.Core → NFStudio.App；日志 `.ptc-tmp/i02_j1_msbuild.log`）。 |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0 / PASS**（末行 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`；日志 `.ptc-tmp/i02_j1_core_tests.log`，无 FAIL/crash；AiLedger 文案经真实 zh resw 断言通过）。 |
| `python -X utf8 -m pytest app/tests/test_windows_commandpalette_typed_view.py app/tests/test_windows_ailedger_typed_view.py app/tests/test_windows_workbench_typed_view.py app/tests/test_windows_ux_i18n.py -q` | **42 passed**（1.38s）。 |
| 相关 Windows 静态/UX/i18n/质量门（20 个文件：上述 4 个 + `test_windows_a04_block_split.py`、`test_windows_a04_blocks_3.py`、`test_windows_i18n_lint.py`、`test_windows_i18n_resources.py`、`test_windows_quality_ratchet.py`、`test_windows_internal_quality_ratchet.py`、`test_windows_v6_pages.py`、`test_windows_v6_page_behaviors.py`、`test_windows_xaml_wellformed.py`、`test_text_hygiene.py`、`test_windows_ux_states.py`、`test_windows_ux_p2_help.py`、`test_windows_csharp_coverage.py`、`test_windows_a02_app_json_cleanup.py`、`test_v6_25_contract.py`、`test_v6_28_contract.py`） | **3555 passed**（31.57s；日志 `.ptc-tmp/i02_j1_pytest_gates.log`）。 |
| `python -X utf8 -m pytest app/tests/test_v6_38_e2e.py app/tests/test_v6_51_e2e.py app/tests/test_v6_52_e2e.py app/tests/test_v6_59_e2e.py app/tests/test_v6_60_e2e.py -q` | **68 passed**（63.77s；日志 `.ptc-tmp/i02_j1_pytest_e2e.log`）。 |
| `python -X utf8 -m pytest app/tests -k "typed_view or ux or i18n" -q` | **576 passed, 8864 deselected**（20.12s；日志 `.ptc-tmp/i02_j1_pytest_typed_ux_i18n.log`）。 |
| `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`，exit 0。 |
| `git diff --check` | 无输出，exit 0。 |
| 最终回读 | 4 个源码文件 CJK 字面量 0；resw 各 4119 `<data>`、`UxCode_` 2133、zh/en key 集合相等；本任务 43 key 逐条相等、占位符 parity 通过；9 个修改的 .cs/.py UTF-8 无 BOM + LF + 末尾换行。 |

## 遗留 / 设计偏差

- 未跑 `app/tests` 全量（`-k` 选择外有 8864 条 deselected）；未跑除上述之外的其它 e2e。
- 未做真实 WinUI 运行态验证（未启动应用逐页点击、未切 en-US 实机走查/截图、未跑读屏器）；en-US 为手写译文，未经母语人工审校。
- lint baseline 按任务约定保持 242（未 `--write`，脚本未改）；实测 207 < 242，由 lead 收口统一评估是否更新 baseline。`WorkbenchPage.Ade.cs` 的 20 个字面量下降未被 lint 的 `*.xaml.cs` glob 计入，故 lint 实测下降为 35 而非 55。
- 设计偏差：无接口/行为改动。zh 保留原全角标点、空格与字段格式；en 使用 ASCII 标点/整句译文。`AiLedgerText` 的 `RecordLine` / `HistoryRow` / `IssueLine` 及 trace 细节 ASCII 行没有中文，本轮保持代码原样（非 CJK 文案范围）；`CommandPalettePage` 的纯 ASCII 标记（如 ` [deprecated→`、` · `）与路由显示拼接保留代码原样；空/缺失 fallback 的 ASCII 字符串未纳入 resw。
- 复用既有 `UxCode_Workbench_SelectAdeNodeFirst` 与 `UxCode_Workbench_RollbackFailed`（同属 Workbench key 族，原已在 `WorkbenchPage.xaml.cs` 使用，值与原字面量一致）；其余新 key 均按本页/本 Domain 前缀新增。

## 本轮触及文件（本人改动）

- 改页面：`app/windows/src/NFStudio.App/Pages/WorkbenchPage.Ade.cs`、`CommandPalettePage.xaml.cs`、`AiLedgerPage.xaml.cs`
- 改 Domain：`app/windows/src/NFStudio.App.Core/Domain/AiLedger/AiLedgerText.cs`
- 改共享 resw：`app/windows/src/NFStudio.App/Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw`（各 +43 条 `<data>`）
- 改测试：`app/tests/test_windows_workbench_typed_view.py`、`test_windows_commandpalette_typed_view.py`、`test_windows_ailedger_typed_view.py`、`app/tests/test_windows_ux_i18n.py`（MIGRATED 3 行 + 自有测试函数）
- 改 Core 测试：`app/windows/tests/NFStudio.App.Core.Tests/AiLedgerViewTests.cs`（+1 行 `CoreUxTextTestCatalog.InstallZh();`）
- 未改：lint 脚本、lint baseline、`GATES.json`、`SELF_AUDIT.json`、`conftest.py`、XAML、任何 Rust/CLI 契约、`app/results` 既有修改。
