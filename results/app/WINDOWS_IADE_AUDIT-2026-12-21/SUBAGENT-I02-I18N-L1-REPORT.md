# SUBAGENT I-02 I18N-L1 报告 · ProjectionSpec / Ai / DeliveryForm / Share / Navigation 及对应 Domain 文案迁入 resw

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：`Pages/ProjectionSpecPage.xaml.cs`、`Pages/AiPage.xaml.cs`、`Pages/DeliveryFormPage.xaml.cs`、`Pages/SharePage.xaml.cs`、`MainWindow.Navigation.cs`；对应 Domain：`Domain/ProjectionSpec/ProjectionSpecText.cs`、`Domain/ProjectionSpec/ProjectionSpecRequestJson.cs`、`Domain/DeliveryForm/DeliveryFormText.cs`。
- 未 commit；未改 lint 脚本 / lint baseline / `app/results/GATES.json` / `app/results/SELF_AUDIT.json` / `conftest.py` / 任何 XAML。开始前已有的 `GATES.json`、`SELF_AUDIT.json` 修改与 untracked 文件未触碰。
- 状态：收到 lead「停止新改动并回报」后未再改代码；仅完成下列只读校验并落本报告。

## 做了什么

### 1) 5 个页面 + 3 个 Domain 文件 CJK 字面量 71 → 0

| 文件 | 迁移前 CJK 字面量 | 迁移后 | 新增 key |
|---|---:|---:|---:|
| `Pages/ProjectionSpecPage.xaml.cs` | 13 | 0 | 11 |
| `Pages/AiPage.xaml.cs` | 13 | 0 | 11 |
| `MainWindow.Navigation.cs` | 13 | 0 | 12 |
| `Pages/DeliveryFormPage.xaml.cs` | 12 | 0 | 10 |
| `Pages/SharePage.xaml.cs` | 11 | 0 | 11 |
| `Domain/ProjectionSpec/ProjectionSpecText.cs` | 16 | 0 | 15 |
| `Domain/ProjectionSpec/ProjectionSpecRequestJson.cs` | 6 | 0 | 4 |
| `Domain/DeliveryForm/DeliveryFormText.cs` | 17 | 0 | 15 |

- 页面走 `UxText.Get` / `UxText.Format`；Domain 走 `CoreUxText.Get` / `CoreUxText.Format`。zh-CN 值逐字沿用旧字面量与拼接顺序（含全角标点、空格、`…`、`·`、`→`、真实换行）；en-US 为手写译文。
- 页面文案用整句/片段模板保留旧输出：如 `UxCode_ProjectionSpec_RootTextFormat`、`UxCode_DeliveryForm_ServiceNotReadyFormat`、`UxCode_Ai_PromptFormat`（含真实换行的系统/用户 prompt 也进 resw，保证 AiPage 零 CJK）、`UxCode_MainWindow_Shell*`、`UxCode_Share_*Format`。
- Domain 文案按旧拼接点改用 zh/en 片段 key（如 `UxCode_ProjectionSpec_FixInfix`、`UxCode_DeliveryForm_LoadedPrefix` / `LoadedNote` / `DetailPrefix` 等），ASCII 字段行、换行转义与拼接结构保持源代码原样，旧文案锚点不必改写。
- MainWindow.Navigation 的 `Localization.T("shell.*", zh)` 全部换为 `UxText.Get/Format`，en 值与原 `Localization.En` 对应值一致（`ShellSearchMetaFormat` 英文为 `{0} results`）。`Localization.cs` 未改，`shell.*` 字典条目保留但 Navigation 不再使用（与 K1 对 `main.mode*` 的处理一致）。
- 未改业务逻辑、控件名、handler、服务调用与参数顺序。

### 2) resw 双语同步（本轮 +89 key）

- 前缀分布：`UxCode_ProjectionSpec_*` 30、`UxCode_DeliveryForm_*` 25、`UxCode_Ai_*` 11、`UxCode_Share_*` 11、`UxCode_MainWindow_*` +12。
- zh-CN / en-US 各 4195 → 4284 条 `<data>`；`UxCode_` 2209 → 2298；zh/en key 集合相等；无重复 key；不删改既有条目；`git diff --numstat` 两个 resw 各 +94/-0 行（89 条 `<data>` + `UxCode_Ai_PromptFormat` 值内 5 个真实换行）。
- 回读：本任务 89 key 的 zh/en 逐条等于键表（bad 0）；占位符 parity 通过；en 无 CJK、en ≠ zh；`_ux_code_keys() == _code_refs()` 为 2298 == 2298。
- 过程如实：首次追加脚本误用循环变量作为 `data name`（与 K1 同类下标错误），当场按 `UxCode_MainWindow_ModeIdle` 截回 4195 条后以 `e[0]` 重写并回读 bad 0；最终 resw 仅含正确 key，未误改其它条目。

### 3) 测试锚点改读 zh resw（未放松断言）

- `app/tests/test_windows_projectionspec_typed_view.py`：加 `ET`、`_resw(lang)`、`_zh_projectionspec()`；`ProjectionSpecRequestJson` / `ProjectionSpecText` / 页面旧中文锚点改为「源码 + 真实 zh-CN resw 值」命中；被移除的源码字面量锚点 `检查 JSON 语法\"` 改为 4 条 `CoreUxText.Get/Format` 资源路由断言，旧中文锚点数不减。
- `app/tests/test_windows_deliveryform_typed_view.py`：加 `ET`、`_resw(lang)`、`_zh_deliveryform()`；`DeliveryFormText` 与页面的旧中文锚点改为「源码 + 真实 zh-CN resw 值」命中，其余断言不变。
- `app/tests/test_windows_ux_i18n.py`：`MIGRATED` 追加 4 个页面文件名（`ProjectionSpecPage.xaml.cs`、`AiPage.xaml.cs`、`DeliveryFormPage.xaml.cs`、`SharePage.xaml.cs`）。
- Core 测试 `ProjectionSpecViewTests.cs` / `DeliveryFormViewTests.cs` 的 `Run` try 首行加 `CoreUxTextTestCatalog.InstallZh();`；旧 zh 逐字期望值不改。

## 当前验证证据（本机 2026-12-26，停止改动后的最终工作区）

| 检查 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_i18n_lint.py --check` | `{"ok": true, "xaml_untagged": 0, "cjk_code_literals": 128, "baseline_cjk_code_literals": 177}`，exit 0；**实测 −49**（ProjectionSpecPage 13 + AiPage 13 + DeliveryFormPage 12 + SharePage 11；`MainWindow.Navigation.cs` 不在 lint 的 `Pages/*.xaml.cs` glob 内，其 13 不计数；Domain 亦不计数）。baseline 未改。 |
| VS 2022 Community MSBuild Release x64（`NFStudio.App.csproj`） | **exit 0，0 警告 / 0 错误**（40.47s；日志 `.ptc-tmp/i02_l1_msbuild.log`）。 |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0 / PASS**，末行 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`（日志 `.ptc-tmp/i02_l1_core_tests.log`）。 |
| 3 个直接相关测试文件（`test_windows_ux_i18n.py`、`test_windows_projectionspec_typed_view.py`、`test_windows_deliveryform_typed_view.py`） | **34 passed**（1.30s）。 |
| 相关 Windows/i18n/UX/v6 静态门 20 文件（同 K1 清单：`test_windows_point_typed_view.py`、`test_windows_ux_i18n.py`、`test_windows_i18n_lint.py`、`test_windows_i18n_resources.py`、`test_windows_quality_ratchet.py`、`test_windows_internal_quality_ratchet.py`、`test_windows_v6_pages.py`、`test_windows_v6_page_behaviors.py`、`test_windows_xaml_wellformed.py`、`test_text_hygiene.py`、`test_windows_ux_states.py`、`test_windows_ux_p2_help.py`、`test_windows_csharp_coverage.py`、`test_windows_a02_app_json_cleanup.py`、`test_v6_25_contract.py`、`test_v6_28_contract.py`、`test_v6_26_contract.py`、`test_windows_ux_shell.py`、`test_windows_ux_p2_screenshot.py`、`test_windows_ux_responsive.py`） | **3552 passed**（26.96s；日志 `.ptc-tmp/i02_l1_pytest_gates.log`）。 |
| `git diff --check` | 无输出，exit 0。 |
| 最终回读 | 8 个源码文件 CJK 字面量 0；resw 各 4284 `<data>`（distinct 4284）、`UxCode_` 2298；zh/en key 集合相等；89 key 逐条等于预期 zh/en；占位符 parity 通过；`_code_refs()` 2298 == `_ux_code_keys()` 2298。 |

## 遗留 / 设计偏差

- **未补**本批专属的「资源路由断言」测试函数（K1 那种逐 key 断言）：`test_windows_ux_i18n.py` 只加了 4 个 `MIGRATED` 条目；现有门已证明这 4 页 CJK 0 与全仓 `UxCode_` key↔引用相等，但未逐条锚定本批 89 个 key 的源码路由/prefix 数量；如需此测试由 lead 或下一轮补。
- 未跑 `app/tests` 全量及 v6 e2e（如 `test_v6_35_e2e.py`、`test_v6_29_e2e.py`）；未做真实 WinUI 运行态逐页/切 en 实机验证；en-US 为手写译文未经母语审校。
- 范围边界：未迁 `AiProvider.cs`（5 条结果 Error 文案）、`SecurityService.cs`（2 条 issue 前缀，3 个扫描短语为检测模式须保留）、`AiRouter.cs`（2 条）、`Sharing/ShareSafeText.cs`（`Hidden` 1 条）与 `Localization.cs`（`shell.*` 字典）；这些是本次 5 页链上的剩余中文，但不在「5 文件 + 对应 Domain」内，留待 lead 决定后续。其中 AiPage 在 `result.Ok == false` 时仍显示 `result.Error`（来自 AiProvider），en 模式下这部分未译。
- lint baseline 保持 177（未 `--write`）；实测 128 < 177，由 lead 收口统一更新。
- 设计偏差：无接口/行为变更；`MainWindow.Navigation.cs` 的 `MainWindow.Shell` 英文值取自旧 `Localization.En`；`ShellSearchMetaFormat` 由 `count + " 条结果"` 改为 `{0} 条结果` / `{0} results` 整句模板，zh 输出逐字一致。AiPage 的模型 prompt 模板随界面语言切换（zh 逐字保持旧 prompt）。
- 早先一次并行跑 MSBuild+Core tests 的 `run_code` 因 120s 外层上限被截断（MSBuild 已成功写入日志，Core 那次未完成）；随后分别重跑，结果为上表。

## 本轮触及文件（本人改动）

- 页面：`app/windows/src/NFStudio.App/Pages/ProjectionSpecPage.xaml.cs`、`AiPage.xaml.cs`、`DeliveryFormPage.xaml.cs`、`SharePage.xaml.cs`、`app/windows/src/NFStudio.App/MainWindow.Navigation.cs`
- Domain：`app/windows/src/NFStudio.App.Core/Domain/ProjectionSpec/ProjectionSpecText.cs`、`ProjectionSpecRequestJson.cs`、`app/windows/src/NFStudio.App.Core/Domain/DeliveryForm/DeliveryFormText.cs`
- resw：`app/windows/src/NFStudio.App/Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw`（各 +89 条 / +94 行）
- 测试：`app/tests/test_windows_projectionspec_typed_view.py`、`test_windows_deliveryform_typed_view.py`、`test_windows_ux_i18n.py`、`app/windows/tests/NFStudio.App.Core.Tests/ProjectionSpecViewTests.cs`、`DeliveryFormViewTests.cs`
- 报告：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-I02-I18N-L1-REPORT.md`
- 未改：lint 脚本 / lint baseline / `GATES.json` / `SELF_AUDIT.json` / `conftest.py` / XAML / Rust / CLI。
