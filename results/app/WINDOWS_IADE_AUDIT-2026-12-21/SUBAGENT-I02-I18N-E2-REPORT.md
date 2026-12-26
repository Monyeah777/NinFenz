# SUBAGENT I-02 I18N-E2 报告 · Context / Workbench.Assemble / Environment 页面及 Environment Domain 文案迁入 resw

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：`Pages/ContextPage.xaml.cs`、`Pages/WorkbenchPage.Assemble.cs`、`Pages/EnvironmentPage.xaml.cs`，以及对应 `Domain/Environment/EnvironmentText.cs`（EnvironmentPageText）。`Domain/Context` 无 CJK UI 字面量；`Domain/Workbench/WorkbenchAssembleFlow.cs` 已在此前 Workbench 批次迁完（本轮复核为 0）。
- 未 commit；未改 `scripts/windows_i18n_lint.py`、lint baseline 文件（仍 872，未 `--write`）、`GATES.json`、`SELF_AUDIT.json`、`conftest.py`；未改 XAML。

## 做了什么

### 1) 三个页面 code-behind 全量资源化

| 文件 | 迁移前 CJK 字面量 | 迁移后 | 新增 key |
|---|---:|---:|---:|
| `Pages/ContextPage.xaml.cs` | 36 | 0 | `UxCode_Context_*` 24 个 |
| `Pages/WorkbenchPage.Assemble.cs` | 35 | 0 | `UxCode_Workbench_Assemble*` 28 个 + 复用已有 2 个 key |
| `Pages/EnvironmentPage.xaml.cs` | 34 | 0 | `UxCode_Environment_*` 25 个 |

- 沿用既有 `UxText.Get`（静态整句）/ `UxText.Format`（带 `{0}` 占位符的整句模板）模式；三页 CJK 字面量均已为 0。
- 含变量的原拼接句改为一个整句模板（便于英文语序），`{N}` 参数个数/顺序与原拼接逐项对齐，例如 Context 的 RootText / Summary（含 `\n  token_budget=` 真实换行）/ Assembled / ShowOk / ListSummary / VerifyFailed、Environment 的 RootText / ServiceNotReady / 分类说明 / 6 个 classification、Workbench 的资产入槽、L1、检查点、导出等状态行。
- `zh-CN` 值逐字来自旧字面量（含全角标点、` · `、`→`、`\n`、`<digest[:16]>`、`<root>` 等；resw 中 XML 转义 `<`/`>` 读回后为原字符）；`en-US` 为手写英文、无 CJK；`zh != en`。
- `WorkbenchPage.Assemble.cs` 复用已有 `UxCode_Workbench_CoreNotLoaded`（5 处 core 未加载）与 `UxCode_Workbench_Cancel`（对话框取消）；其余新 key 只新增本任务实际引用的。
- `OnAssetToSlot` 仍在 60 行上限内（a04 blocks1 静态门通过）；`EnvironmentPage` 的 classification 选择与 `environment_difference` / `content_difference` 等 ASCII 判定串原样保留。
- 仅 ASCII 的字段标签/分隔片段（如 `context_digest=`、`[SNAPSHOT]`、` · verdict=`、`summary: total=` 等）继续留在代码拼接，不新增 zh==en 的资源。

### 2) 对应 Domain UI 文案

- `Domain/Environment/EnvironmentText.cs`（`EnvironmentPageText`）：20 条 CJK 字面量 → 0；新增 16 个 `UxCode_Environment_*` key（FingerprintFormat / DigestFormat / FontsTruncatedFormat / FontsEmpty / DiffHeaderFormat / FontDiffLineFormat / DiffEqualStatus / DiffDifferentStatus / ListingHeaderFormat / BaselineMissingFormat / RebuildNoDiff / RebuildStatusFormat / CaptureStatusFormat / SavedFormat / ShowStatus / ListStatus）。
  - Fingerprint / Digest / Diff header / font diff line / Listing header / Baseline missing / RebuildStatus / CaptureStatus / Saved 等整行改 `CoreUxText.Format` 模板；纯 ASCII 的 summary/字段行保留代码拼接。
  - `Fingerprint` 的可选 `" · reason="` 后缀是纯 ASCII，留在代码里拼接；`ShowStatus` / `ListStatus` / `DiffEqualStatus` / `DiffDifferentStatus` / `FontsEmpty` / `RebuildNoDiff` 改 `CoreUxText.Get`。
- `Domain/Context`：所有 `.cs` 的 CJK 字符串字面量为 0（中文只在注释），本轮未改源码；新增测试锁零。
- `Domain/Workbench`：`WorkbenchAssembleFlow` 等此前批次已迁完且无 CJK 字面量，本轮未改。`WorkbenchPage.Assemble.cs` 的其余定位文案在 Domain 早已资源化。
- 未动 `ProductionWorkbench.cs` / `WorkbenchCodeOps.cs` / `ContextService.cs` / `EnvironmentService.cs` 等服务/CLI 级中文消息（不在 `Domain/`，也不在本次三页 lint 计数内）。

### 3) resw 双语同步（+93 key）

- 向 `Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw` 各追加 93 个 key：Context 24 + Environment 页面 25 + Environment Domain 16 + Workbench Assemble 28。
- 追加时读取当前磁盘（已含并发 E1 的 `UxCode_Qa_*` / `UxCode_EvidenceGap_*` / `UxCode_FormTemplate_*` 99 key）：两文件各 3425 → **3518** 条 `<data>`；`UxCode_` 共 **1532** 个；zh/en key 集合相等。
- 逐 key 回读校验：全部 93 key 在 zh/en 存在、非空、zh≠en、en 无 CJK；`{N}` 占位符集合 zh/en 相等；原有 key 未被覆盖（写入用临时文件 `os.replace`，并在并发写入后重读补齐/校验）。
- 旧字面量覆盖校验：从 HEAD 版本四个源文件提取全部旧 CJK 字面量片段，去掉占位符后逐一确认可在新 zh 资源值中找到（0 缺失）。
- 旧 `UxText` / `CoreUxText` 引用集合 = 93 新 key + 2 复用既有 key；无未引用新 key、无缺失引用（`test_windows_ux_i18n.py` 通过）。

### 4) 测试锚点改读 zh resw（未放松行为断言）

- `app/tests/test_windows_ux_i18n.py`：`MIGRATED` 追加三页（`ContextPage.xaml.cs`、`EnvironmentPage.xaml.cs`、`WorkbenchPage.Assemble.cs`）；追加 `test_migrated_context_environment_workbench_assemble_copy_routes_through_ux_text`（页面 + Domain 路由、旧中文不在源码）。该文件在本轮含并发 E1 的 Qa/EvidenceGap/FormTemplate 改动，非本人所写部分保持不动。
- `app/tests/test_windows_context_typed_view.py`：新增 `_resw` / `_zh_copy`；旧文案锚点改为「页面源码 + 实际引用 key 的 zh-CN 值」均可查；原 `\n  token_budget=` 锚点改为真实换行以对齐 resw 读回值；两条预算拒绝 gate 锚点改为对应 `UxText.Get(...)`；新增双语/路由测试与 Domain 零 CJK 字面量检查。
- `app/tests/test_windows_environment_typed_view.py`：新增 `_resw` / `_zh_copy`；`EnvironmentText` 与页面旧文案锚点改为源码 + zh-CN resw 值均可查；新增双语/路由测试（页面 25 key、Domain 16 key）与两文件零 CJK 字面量检查。
- `app/tests/test_windows_workbench_typed_view.py`：在 `test_workbench_page_resource_text_stays_in_main_partial` 增补 Assemble partial 的零 CJK 字面量、`UxText.` 与 `UxCode_Workbench_Assemble*` / `CoreNotLoaded` / `Cancel` 锚点（原 `_zh_copy` 已覆盖其旧中文文案锚点）。
- `app/tests/test_v6_41_e2e.py`：Studio 静态锚点的 `NF-ENV-005` / `NF-ENV-006`（已迁入 zh resw）改为 `needle in cs or needle in copy`，`copy` 由该页实际 `UxText` 引用的 zh-CN 值拼成；其余 ASCII 行为锚点不变。
- `app/windows/tests/NFStudio.App.Core.Tests/EnvironmentViewTests.cs`：`Run` 首行加 `CoreUxTextTestCatalog.InstallZh()`，原中文逐字期望值不改，经真实 zh-CN resw lookup 校验；核心 exact `==` 断言实际验证 CoreUxText 输出与旧文案逐字一致。
- 未重命名/删除既有断言；旧中文锚点仍全部存在（现在同时从 zh-CN resw 读回），新增双语非空/无 CJK/翻译差异检查。

## 验证证据（本机 2026-12-26，最终工作区；并发 E1 已落报告后复跑收尾项）

| 检查 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_i18n_lint.py --check` | `{"ok": true, "xaml_untagged": 0, "cjk_code_literals": 691, "baseline_cjk_code_literals": 872}`，exit 0。基线文件未改；本任务三页贡献 −105（36+35+34）；开始编辑时观测 834（并发 E1 的 QaPage 已先迁一部分），收尾 691（E1 三页合计贡献 76）。 |
| VS 2022 Community `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal -clp:Summary` | **exit 0，0 个警告 / 0 个错误**（`NFStudio.CoreClient`、`NFStudio.App.Core`、`NFStudio.App` 生成；E1 收尾后重跑 9.78s 成功）。 |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0 / PASS**（末行 `PASS: layout clamp/roundtrip + ...`；含 `EnvironmentViewTests` 经 zh-CN resw 的旧文案逐字断言、`WorkbenchViewTests`、`A04BlockHelperTests`）。 |
| pytest 静态定向集（`test_windows_ux_i18n.py`、`test_windows_i18n_resources.py`、`test_windows_i18n_lint.py`、`test_windows_context_typed_view.py`、`test_windows_environment_typed_view.py`、`test_windows_workbench_typed_view.py`、`test_windows_a04_blocks1_split.py`、`test_windows_xaml_wellformed.py`、`test_windows_quality_ratchet.py`、`test_windows_internal_quality_ratchet.py`） | **70 passed**（最终树）。 |
| 全部 `test_windows_ux_*.py`（14 文件） | **108 passed**。 |
| `pytest app/tests -k typed_view`（全部 typed-view 静态门） | **407 passed**。 |
| `test_windows_v6_pages.py` + `test_windows_v6_page_behaviors.py` | **11 passed**（最终树）。 |
| `test_v6_41_e2e.py`（环境指纹 e2e） | **11 passed**。 |
| `test_v6_48_e2e.py`（上下文装配单 e2e，含 Studio 静态面） | **14 passed**。 |
| `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`。 |
| resw 回读校验 | zh/en 各 **3518** data；key 集合相等；`UxCode_` **1532**；本任务 93 key 两语言值来自同一表逐字相等。 |

## 遗留 / 设计偏差

- 未做真实 WinUI 运行态验证：未启动应用逐页点击、未切 en-US 实机走查、未跑屏幕阅读器/截图；证据为静态门 + MSBuild + Core 单测。英文译文为手写，未经母语人工审校。
- 未跑 `app/tests` 全量，也未重跑所有 v6 e2e（仅相关 V6-41 / V6-48 与既有静态 Windows 门）；按相关面定向验证（见上表）。
- lint 基线文件仍为 872（未 `--write`）；当前实测 691 < 872 通过。是否统一更新基线由 lead 决定。
- 收尾工作区含并发 `i02-i18n-e1` 的 Qa/EvidenceGap/FormTemplate 页面、`Domain/FormTemplates/FormTemplateText.cs`、其测试与 resw 99 key，以及开始时已有的 `app/results/GATES.json`、`app/results/SELF_AUDIT.json` 修改与 untracked 文件；本轮未触碰这些非共享改动、未 commit。共享文件 `test_windows_ux_i18n.py` 与两个 resw 的并发改动均已合并并回读验证。
- 设计偏差：无接口/行为改动；英文用整句模板（占位符顺序与 zh 一致），原代码中纯 ASCII 拼接片（字段名、分隔符、` · reason=` 等）保留；Context 与 Environment 各自有自己的 `RootNotReady` 等价 key（值相同、命名空间分开）；`WorkbenchPage.Assemble` 复用两枚既有 Workbench key。`EnvironmentPageText.TagDiff` 返回的 `[DIFF]` / `[EQUAL]` 等 ASCII 标记不变。
- 未迁移的非 Domain 服务/CLI 级中文消息（`ProductionWorkbench.cs`、`WorkbenchCodeOps.cs`、`ContextService.cs`、`EnvironmentService.cs` 等）仍存在，属既有遗留，不在本轮三页 code-behind 的 lint 计数内。

## 本轮触及文件

- 改：`app/windows/src/NFStudio.App/Pages/ContextPage.xaml.cs`、`WorkbenchPage.Assemble.cs`、`EnvironmentPage.xaml.cs`；`app/windows/src/NFStudio.App.Core/Domain/Environment/EnvironmentText.cs`；`app/windows/src/NFStudio.App/Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw`（共享，本任务各 +93 key）。
- 改测试：`app/tests/test_windows_ux_i18n.py`、`test_windows_context_typed_view.py`、`test_windows_environment_typed_view.py`、`test_windows_workbench_typed_view.py`、`test_v6_41_e2e.py`；`app/windows/tests/NFStudio.App.Core.Tests/EnvironmentViewTests.cs`。
- 新：本报告。
- 临时校验/迁移脚本：`.ptc-tmp/i02_e2_*`（未跟踪，不纳入交付）。
