# SUBAGENT I-02 I18N-G1 报告 · InputLock / LocalModel / Reflow 三页及对应 Domain 文案迁入 resw

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：`Pages/InputLockPage.xaml.cs`、`Pages/InputLockPage.States.cs`、`Pages/LocalModelPage.xaml.cs`、`Pages/ReflowPage.xaml.cs`；对应 Domain：`Domain/InputLock/InputLockText.cs`、`Domain/Reflow/ReflowText.cs`、`Domain/Reflow/ReflowDecision.cs`。`Domain/LocalModel` 复核 CJK 字符串字面量为 0（仅注释/测试数据），未改源码。
- 未 commit；未改 `scripts/windows_i18n_lint.py`、lint baseline 文件（仍 512，未 `--write`）、`GATES.json`、`SELF_AUDIT.json`、`conftest.py`、任何 XAML。
- 与 `i02-i18n-g2` 并发（其负责 Induction / FormPreview / ReferenceImpact）：共享 resw 只用 `.ptc-tmp/i02_g_resw.lock` 串行化、写前重读、临时文件 `os.replace`、写后回读并补齐；`test_windows_ux_i18n.py` 各自追加独立块。最终两方条目均在位。

## 做了什么

### 1) 四个页面 code-behind 文件全部资源化

| 文件 | 迁移前 CJK 字符串字面量 | 迁移后 | 本文件新增 key |
|---|---:|---:|---:|
| `Pages/InputLockPage.xaml.cs` | 26 | 0 | 24 |
| `Pages/InputLockPage.States.cs` | 2 | 0 | 2（复用同页前缀 key） |
| `Pages/LocalModelPage.xaml.cs` | 25 | 0 | 16 |
| `Pages/ReflowPage.xaml.cs` | 24 | 0 | 16 |

- 沿用既有 `UxText.Get`（整句）/ `UxText.Format`（带 `{0}`… 占位符的整句模板）：含变量的原中文拼接句改整句模板，参数个数/顺序与旧拼接逐项一致；纯 ASCII 片段（`[INVALID] `、`  [ISSUE] `、` @ `、` · fix: `、`" @r"` 等）继续在代码拼接，不新增 zh==en 的资源。
- 重复短句合并：LocalModel「核心服务未就绪」8 处 → `UxCode_LocalModel_CoreServiceNotReady`；LocalModel「失败原因与修复：」的 Text 与 AutomationProperties.Name 两处共用一次 `UxText.Format("UxCode_LocalModel_FailureReasonFormat", msg)`；Reflow「先载入回槽草案」5 处 → `UxCode_Reflow_LoadDraftFirst`；「先选一个源块」2 处 → `UxCode_Reflow_SelectBlockFirst`；「请稍后重试」「(未就绪)」同页共用 1 个 key。
- 无接口/行为改动：五个 InputLockService 调用、LocalModelService 8 个入口与 confirm/reason 语义、ReflowPageViewModel 的 Start/Decide/DecideRemoveBlock/Check/Apply 入参与调用次序均未变；状态分支/空值回退文案与旧码逐字一致（zh 值逐字来自旧字面量，含全角标点、` · `、`→`、`「」`、换行无）。
- `InputLockPage` 的 `[NF-FPR-014/016/020/023]` 错误码、`ReflowPage` 的 `「我确认…」` 等全角符号原样保留在 zh 值中。

### 2) 对应 Domain UI 文案走 CoreUxText

- `Domain/InputLock/InputLockText.cs`：3 条 CJK 字面量 → 0；3 个 key：`LockHeaderFormat` / `SaveStatusFormat` / `IssueLineFormat`（`CoreUxText.Format` 整句模板，`{2}@r{3}`、` · 修复：` 逐字对齐）。
- `Domain/Reflow/ReflowText.cs`：10 条 → 0；8 个 key：`Unanchored` / `BlockDetailFormat` / `SourceAddressFormat`（`{0}@{1}` 复用两次占位符）/ `StartStatusFormat` / `ReplayLineFormat` / `CoverageLineFormat` / `ApplyStatusFormat` / `NextCommandLineFormat`。
- `Domain/Reflow/ReflowDecision.cs`：2 条 → 0；2 个 key：`RangeSelectionNeedsIntegers`（`CoreUxText.Get`）、`ConstraintsInvalidJsonFormat`（`CoreUxText.Format`，保留 `ex.Message` 拼接语义）。
- `Domain/InputLock` 其余文件、`Domain/LocalModel` 全部文件、`Domain/Reflow` 的 Views/Parser/VM：CJK 字符串字面量均为 0（仅注释），未改。

### 3) resw 双语同步（本任务 +71 key）

- 新增 71 key：`UxCode_InputLock_*` 29（页面 24 + States 2 + Domain 3）、`UxCode_LocalModel_*` 16、`UxCode_Reflow_*` 26（页面 16 + Domain 10）。
- 向 `Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw` 各追加 71 条，不重写既有条目；zh 值逐字等于旧字面量，en 为手写英文译文、无 CJK、与 zh 不同；占位符集合 zh/en 一致（含 `{0}` 在 SourceAddressFormat 中重复两次）。
- 收尾回读：zh-CN / en-US 各 **3874** 条 `<data>`、key 集合相等；`UxCode_` **1888** 个全部被代码引用；本任务 71 key 的 zh/en 值与迁移表逐条相等（ok_zh 71 / ok_en 71）。收尾将共享 resw 统一为 LF + 末尾换行（`git diff --numstat` 两个 resw 各 +202/-0，其中另含并发 g2 的 +115 key；无删除行）。
- 并发 g2 的 115 key 与 3 个测试文件追加保留在共享文件中；`test_windows_ux_i18n.py` 的 MIGRATED 现为我的 4 行 + g2 的 3 行，两方独立测试函数均在。

### 4) 测试锚点改读 zh resw（未放松行为断言）

- `app/tests/test_windows_inputlock_typed_view.py`：新增 `_resw`/`_zh_copy`（只读该组文件实际引用 key 的 zh-CN 值，缺 key 即断言）；`InputLockText` 与页面旧中文锚点改由源码 + zh 资源值命中；新增 `test_inputlock_localized_copy_keys_are_bilingual_and_routed`（29 key 双语/占位符/路由/页面+States+Domain 零 CJK/源码不含旧中文）。
- `app/tests/test_windows_localmodel_typed_view.py`：同法新增 `_resw`/`_zh_copy`；更新两处过时代码形态锚点（8 处未就绪分支改 `UxText.Get("UxCode_LocalModel_CoreServiceNotReady")` 计数；Check/Run 失败分支改 `UxText.Format(...FailedStatusFormat, Err(r))`）；旧中文锚点仍全部逐字保留（现从 zh resw 读回）；新增 16 key 双语/路由/零 CJK 测试。
- `app/tests/test_windows_reflow_typed_view.py`：同法新增 `_resw`/`_zh_copy`；`ReflowDecision.cs` 的 2 条错误文案与页面/Domain 旧中文锚点改由源码 + zh 资源值命中；新增 26 key 双语/占位符/路由/零 CJK 测试。
- `app/tests/test_windows_ux_i18n.py`：`MIGRATED` 追加 `InputLockPage.xaml.cs`、`InputLockPage.States.cs`、`LocalModelPage.xaml.cs`、`ReflowPage.xaml.cs`；文件尾追加 `test_migrated_inputlock_localmodel_reflow_copy_routes_through_ux_text`（UxText/CoreUxText 路由 + 零 CJK + 旧中文不在源码）。
- Core 测试：`InputLockViewTests.cs`、`ReflowViewTests.cs` 的 `Run` 首行（try 内）加 `CoreUxTextTestCatalog.InstallZh();`，原中文逐字期望值不改，改为经真实 zh-CN resw lookup 校验（exact equality 验证 CoreUxText 输出与旧文案逐字一致）。`LocalModelViewTests.cs` 不涉 CoreUxText 期望，未改。
- 全部修改后的 .py/.cs 为 UTF-8 无 BOM + LF；`test_text_hygiene.py`（3459 passed 最后一次合并跑）通过。

## 验证证据（本机 2026-12-26，最终合并工作区；共享文件含并发 g2 改动）

| 检查 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_i18n_lint.py --check` | `{"ok": true, "xaml_untagged": 0, "cjk_code_literals": 369, "baseline_cjk_code_literals": 512}`，exit 0。开始 512；本任务三页 −75 → 437（实测）；并发 g2 三页 −68 → **369**；基线未改仍 512。 |
| VS 2022 Community `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal -clp:Summary` | **exit 0，0 个警告 / 0 个错误**（NFStudio.CoreClient → App.Core → App 生成，37.51s）。 |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0 / PASS**（末行 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`；含 InputLockViewTests / ReflowViewTests 经真实 zh-CN resw 的逐字断言）。 |
| `python -m pytest app/tests -k "typed_view or ux or i18n" -q` | **570 passed, 8864 deselected**（21.56s；含并发 g2 新增测试）。 |
| `python -m pytest app/tests/test_v6_38_e2e.py app/tests/test_v6_51_e2e.py app/tests/test_windows_ux_states.py -q` | **38 passed**（22.51s）。 |
| `python -m pytest app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_xaml_wellformed.py -q` | **29 passed**（7.71s）。 |
| `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`。 |
| `python -m pytest app/tests/test_v6_reflow_contract.py -q` | **7 passed**。 |
| 最终快速回归：三个 typed_view + ux_i18n + text_hygiene（resw 归一后） | **3459 passed**（7.76s）。 |
| resw 回读（最终） | zh/en 各 **3874** 条 `<data>`、key 集合相等、`UxCode_` **1888**；本任务 71 key 逐条 equal（ok_zh 71 / ok_en 71）；XML 可解析；resw LF+末尾换行。 |
| `git diff --check` | 无输出（exit 0）。 |

## 遗留 / 设计偏差

- 未做真实 WinUI 运行态验证（未启动应用逐页点击、未切 en-US 实机走查/截图、未跑读屏器）；英文为手写译文，未经母语人工审校。
- 共享 `Domain/Ui/PageStateView.cs` 中 `PageStates.InputLock*` / `Reflow*` 的空/错误状态文案仍是中文硬编码（前几轮 D2/E1/E2/F1/F2 对其对应页面 Regression/SlotTasks/Constraint 等亦未迁；本轮沿用同一边界未动共享状态文案，避免误伤其他页/并发）。`PageStateView` 不在本轮 lint 计数（只计 `Pages/*.xaml.cs`）。
- 未跑 `app/tests` 全量，也未跑全部 v6 e2e（只跑与本任务页面相关者 + Windows 静态/质量/状态门 + Reflow V6 contract）。
- lint baseline 文件保持 512（未 `--write`）；当前实测 369 < 512，按 lead 收口统一更新。
- 工作区含并发 g2 的 Induction/FormPreview/ReferenceImpact 页面、Domain、测试与 resw key（非本人改动），以及开始时已有的 `app/results/GATES.json`、`app/results/SELF_AUDIT.json` 修改与 untracked 文件；本轮未触碰这些非共享改动，未 commit。共享 resw / `test_windows_ux_i18n.py` 的并发改动均已合并并回读验证。
- 设计偏差：无接口/行为改动；含变量的中文拼接改整句模板（参数次序与旧拼接一致）；原纯 ASCII 拼接片保留；LocalModel ShowError 中同一格式化结果同时赋给 FailureReasonText.Text 与 AutomationProperties.Name（旧文案逐字等价）；`LocalModel` 域无 CoreUxText 依赖故 Core 测试未加 InstallZh。

## 本轮触及文件（本人改动）

- 改：`app/windows/src/NFStudio.App/Pages/InputLockPage.xaml.cs`、`InputLockPage.States.cs`、`LocalModelPage.xaml.cs`、`ReflowPage.xaml.cs`
- 改：`app/windows/src/NFStudio.App.Core/Domain/InputLock/InputLockText.cs`、`Domain/Reflow/ReflowText.cs`、`Domain/Reflow/ReflowDecision.cs`
- 改共享：`app/windows/src/NFStudio.App/Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw`（本任务各 +71 key；另含 g2 key）
- 改测试：`app/tests/test_windows_inputlock_typed_view.py`、`test_windows_localmodel_typed_view.py`、`test_windows_reflow_typed_view.py`、`test_windows_ux_i18n.py`；`app/windows/tests/NFStudio.App.Core.Tests/InputLockViewTests.cs`、`ReflowViewTests.cs`
- 新：本报告。临时迁移/校验脚本：`.ptc-tmp/i02_g1_*`（未跟踪，不纳入交付）。
