# SUBAGENT I-02 I18N-H2 报告 · Mapping / Length / WorkspaceBundle 三页及对应 Domain 文案迁入 resw

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：`Pages/MappingPage.xaml.cs`、`Pages/LengthPage.xaml.cs`、`Pages/WorkspaceBundlePage.xaml.cs`；对应 Domain：`Domain/Mapping/MappingText.cs`、`Domain/Mapping/MappingPayloads.cs`、`Domain/Length/LengthText.cs`、`Domain/Length/LengthPageViewModel.cs`、`Domain/WorkspaceBundle/WorkspaceBundleText.cs`。
- 未 commit；未改 lint 脚本 / lint baseline / `app/results/GATES.json` / `app/results/SELF_AUDIT.json` / `conftest.py` / 任何 XAML。
- 与 `i02-i18n-h1`（Projection / MyActions / Rebuild）并发：共享 zh-CN / en-US `Resources.resw` 与 `app/tests/test_windows_ux_i18n.py` 均在 `.ptc-tmp/i02_g_resw.lock` 互斥锁内重读磁盘、仅追加本人内容、临时文件 `os.replace`、保持 LF。h1 的 79 key 与其测试、MIGRATED 3 行均完整保留。

## 做了什么

### 1) 三个页面 code-behind 全部资源化

| 文件 | 迁移前 CJK 字符串字面量 | 迁移后 | 本文件新增 key |
|---|---:|---:|---:|
| `Pages/MappingPage.xaml.cs` | 21 | 0 | 20 |
| `Pages/LengthPage.xaml.cs` | 21 | 0 | 16 |
| `Pages/WorkspaceBundlePage.xaml.cs` | 20 | 0 | 11 |

- 页面经 `UxText.Get` / `UxText.Format` 读 resw；带变量的旧拼接句改整句模板（参数个数/顺序与旧拼接一致）。纯 ASCII 片段、转义 `\n` 与全角 `｜` 解析锚点保持原样。
- `MappingPage` 的示例 JSON（含中文预设名/列名）整段迁为 `UxCode_Mapping_SampleJson`，用 `Get` 读取（不走 `string.Format`，原文逐字保留）；en-US 为等价英文示例 JSON（id/name/source 列名英文化，仍为合法 `nf-input-mapping/1` 草稿）。
- `WorkspaceBundlePage.ShowError` 的 `失败原因与修复：` 前缀改为一次 `UxText.Get("UxCode_WorkspaceBundle_FailureReasonPrefix")` lookup，再同时赋给 `FailureReasonText.Text` 与 `AutomationProperties.Name`；5 个服务未就绪分支、导出/查看/复核/列表/导入失败分支、2 个 zip/bundle_id 空输入分支数量与旧语义不变。
- `MappingPage` 的 SR-08 `id.IndexOfAny`、`AtomicFile.WriteAllTextIfUnchanged`、`MappingPageViewModel` 调用，`LengthPage` 的槽位框动态创建/回车跳转/Focus，`WorkspaceBundlePage` 的 `VirtualKey.Escape`/`Enter`、`AutomationProperties.SetName` 等行为锚点均未改动。

### 2) 对应 Domain UI 文案走 CoreUxText

| 文件 | 迁移前 CJK 字面量 | 迁移后 | 新增 key |
|---|---:|---:|---:|
| `Domain/Mapping/MappingText.cs` | 15 | 0 | 13 |
| `Domain/Mapping/MappingPayloads.cs` | 2 | 0 | 2 |
| `Domain/Length/LengthText.cs` | 45 | 0 | 38 |
| `Domain/Length/LengthPageViewModel.cs` | 12 | 0 | 9（另复用页面 2 key） |
| `Domain/WorkspaceBundle/WorkspaceBundleText.cs` | 19 | 0 | 14 |

- 全部 `CoreUxText.Get` / `CoreUxText.Format`；状态/错误/校验文案、预算行、usage/detail/preflight、导出/导入/复核/列表摘要均为整句模板，zh 逐字沿用旧字面量，en 为手写译文。
- `LengthPageViewModel` 的 `LoadBeforeEdit` / `LoadBeforeSave` 与 `LengthPage` 同句复用同一 key，避免重复。
- `WorkspaceBundleText.ImportContinue` 的 ready 分支保留旧 `"...：\n"` 结尾换行（模板中为真实换行 + `{0}`）；`Verify` 的 `[ISSUE] ... · fix: ...` ASCII 拼接原样保留。`MappingText.ValidateStatus` / `PreviewStatus` / `OrderViewStatus` 的布尔分支在 C# 中直接写字面量 key 的 `CoreUxText.Get("...")`，确保键可被 `test_windows_ux_i18n` 的静态引用扫描命中。
- 无接口/行为改动：Mapping 的 8 个 `_vm.*` 调用、Length 的 4 个 `_vm.*` 调用、WorkspaceBundle 的 5 个服务入口均原样保留；Rust 核心 op、调用入参与返回结构未动。

### 3) resw 双语同步（本任务共 +123 key）

- 前缀分布：`UxCode_Mapping_*` 35（页面 20 + MappingText 13 + MappingPayloads 2）、`UxCode_Length_*` 63（页面 16 + LengthText 38 + LengthPageViewModel 9）、`UxCode_WorkspaceBundle_*` 25（页面 11 + WorkspaceBundleText 14）。
- 向 zh-CN / en-US `Resources.resw` 各追加 123 条 `<data>`（写入快照 3953 → 4076），不删改既有条目；写前/写后重读。
- 收尾回读：zh/en 各 **4076** 条 `<data>`、key 集合相等、`UxCode_` **2090** 个且与代码引用集合完全相等；本任务 123 key 的 zh/en 与键表逐条相等（mismatch 0）、占位符集合 zh/en 一致（含多占位符/重复参数场景）、en 无 CJK 且与 zh 不同；resw LF、无 BOM、以 `</root>\n` 结尾。`git diff --numstat` 两个 resw 各 +204/-0（含并发 h1 的 +79 与更早未提交差异；无删除行）。
- `UxCode_Length_ItemLineFormat` 的英文译文保留全角分隔符 `｜`：`LengthPage.SelectedItem` 用 `IndexOf('｜')` 解析序号，保持该锚点在两种语言下都可用（这是有意的格式约束，不是漏译）。

### 4) 测试锚点改读 zh resw / key（未放松断言）

- `app/tests/test_windows_mapping_typed_view.py`：加 `ET` 导入与 `_resw` / `_zh_copy`；`MappingText.cs`、`MappingPayloads.cs`、`MappingPage.xaml.cs` 的旧中文锚点改为「源码 + zh-CN resw 引用值」；一处反斜杠锚点按 resw 渲染值（旧 C# 字面量的 `\\` 转义还原为单个 `\`）校准。其余结构/服务契约断言不变。
- `app/tests/test_windows_length_typed_view.py`：同样加 `_resw` / `_zh_copy`；`LengthText.cs`、`LengthPageViewModel.cs`、`LengthPage.xaml.cs` 锚点改由源码 + zh resw 值命中；不自动截断/无预算/需确认等仍逐字断言。
- `app/tests/test_windows_workspacebundle_typed_view.py`：加 `_resw` / `_zh_copy`；`WorkspaceBundleText.cs` 与页面旧中文锚点走 zh resw；5 处未就绪分支、5 条失败分支、2 条空输入分支、`VerifyFailureNote` 等源码精确锚点更新为 `UxText.Get/Format("UxCode_WorkspaceBundle_…")` 新写法（计数仍为 5 / 5 / 2）；ready 文案里的旧 `\n` 源码转义锚点改为 resw 实际换行值。
- `app/tests/test_v6_25_contract.py`：页面/ XAML 契约循环中，`cs` 之外追加从 zh-CN resw 读取的全部 `UxCode_Length_*` 值作为 `cs_view`（仅本循环）；`不自动截断` / `需确认` 等旧文案锚点仍断言，XAML 未改。
- `app/tests/test_windows_ux_i18n.py`：`MIGRATED` 追加 `MappingPage.xaml.cs`、`LengthPage.xaml.cs`、`WorkspaceBundlePage.xaml.cs`；尾部新增 `test_migrated_mapping_length_workspacebundle_copy_routes_through_ux_text`（页面/ Domain 的 `UxText`/`CoreUxText` 路由、8 个改写文件 CJK 字面量 0、旧中文不在源码、三个前缀 key 的双语/占位符/翻译断言、三个 Domain 目录全 `*.cs` 零 CJK 字面量）。该次编辑与追加均在共享锁内完成，h1 的 3 个 MIGRATED 行与测试函数完整保留。
- Core 测试：`MappingViewTests.cs`、`LengthViewTests.cs`、`WorkspaceBundleViewTests.cs` 的 `Run` 首行（try 内）加 `CoreUxTextTestCatalog.InstallZh();`；原中文逐字期望值不改，改为经真实 zh-CN resw lookup 校验。
- 修改后的 .cs/.py 全部 UTF-8 无 BOM + LF。

## 验证证据（本机 2026-12-26，最终合并工作区；共享文件含并发 h1 改动）

| 检查 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_i18n_lint.py --check` | `{"ok": true, "xaml_untagged": 0, "cjk_code_literals": 242, "baseline_cjk_code_literals": 369}`，exit 0。开始 369 → h1 并发完成后 304 → 本任务三页 −62 → **242**（实测）；baseline 文件未改（仍 369）。 |
| VS 2022 Community `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal -clp:Summary` | **exit 0，0 个警告 / 0 个错误**（NFStudio.CoreClient → NFStudio.App.Core → NFStudio.App，10.38s；日志 `.ptc-tmp/i02_h2_msbuild.log`）。 |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0 / PASS**（末行 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`；含 Mapping/Length/WorkspaceBundle 三组 Core 文本逐字断言经 zh resw；日志 `.ptc-tmp/i02_h2_core_tests.log`）。 |
| `python -X utf8 -m pytest app/tests/test_windows_mapping_typed_view.py app/tests/test_windows_length_typed_view.py app/tests/test_windows_workspacebundle_typed_view.py app/tests/test_windows_ux_i18n.py app/tests/test_v6_25_contract.py app/tests/test_v6_28_contract.py app/tests/test_v6_59_e2e.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_i18n_resources.py app/tests/test_text_hygiene.py -q` | **3499 passed**（28.88s）。 |
| `python -X utf8 -m pytest app/tests/test_v6_38_e2e.py app/tests/test_v6_51_e2e.py app/tests/test_windows_ux_states.py -q` | **38 passed**（21.58s）。 |
| `python -X utf8 -m pytest app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_xaml_wellformed.py -q` | **29 passed**（7.17s）。 |
| `python -X utf8 -m pytest app/tests -k "typed_view or ux or i18n" -q` | **575 passed, 8864 deselected**（15.36s）。 |
| `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`。 |
| `python -X utf8 -m pytest app/tests/test_windows_csharp_coverage.py app/tests/test_windows_a02_app_json_cleanup.py app/tests/test_windows_ux_p2_help.py -q` | **20 passed**（2.25s）。 |
| `git diff --check` | 无输出（exit 0）。 |
| resw 回读（最终） | zh-CN/en-US 各 **4076** 条 `<data>`、key 集合相等、`UxCode_` **2090** 与 `_code_refs()` 完全相等；本任务 123 key 逐条相等（zh/en mismatch 0）、占位符 parity bad 0、en CJK/相同值 bad 0；LF、无 BOM、`</root>\n` 结尾。 |
| 源文件回读 | 3 页面 + 5 Domain 文件 CJK 字符串字面量均为 0；均 UTF-8 无 BOM、LF、末尾换行。 |

## 遗留 / 设计偏差

- 未做真实 WinUI 运行态验证（未启动应用逐页点击、未切 en-US 实机走查/截图、未跑读屏器）；英文为手写译文，未经母语人工审校。
- 未跑 `app/tests` 全量（只跑受影响面向 + 指定 Windows/v6/质量门），未跑全部 v6 e2e。
- lint baseline 文件按任务约定保持 369（未 `--write`），当前实测 242 < 369，由 lead 收口统一更新。
- 工作区含并发 h1 的 Projection/MyActions/Rebuild 页面、Domain、Core 测试、resw key、MIGRATED 行及测试函数（非本人改动），以及开始时已有的 `app/results/GATES.json`、`app/results/SELF_AUDIT.json` 修改与 untracked 文件；本轮未触碰这些非共享改动，未 commit。
- 设计偏差：无接口/行为改动；含变量的旧中文拼接改整句模板（参数次序/标点逐字一致）；示例 JSON 整段迁入 resw 并用 `Get`，英文示例为本地化等价数据；`UxCode_Length_ItemLineFormat` 英文保留 `｜` 以维持 `SelectedItem` 的解析与旧锚点；`WorkspaceBundleText.ImportContinue` 的 ready 模板含真实换行，`Verify` 的 ASCII `[ISSUE]` 行仍代码拼接；`MappingPayloads` 两条解析错误文案经 `CoreUxText`（UI 可见），`MappingViewTests` 等三组 Core 测试已安装 zh resw lookup。

## 本轮触及文件（本人改动）

- 改页面：`app/windows/src/NFStudio.App/Pages/MappingPage.xaml.cs`、`LengthPage.xaml.cs`、`WorkspaceBundlePage.xaml.cs`
- 改 Domain：`app/windows/src/NFStudio.App.Core/Domain/Mapping/MappingText.cs`、`MappingPayloads.cs`、`Domain/Length/LengthText.cs`、`LengthPageViewModel.cs`、`Domain/WorkspaceBundle/WorkspaceBundleText.cs`
- 改共享：`app/windows/src/NFStudio.App/Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw`（本任务各 +123 key；另含 h1 key）
- 改测试：`app/tests/test_windows_mapping_typed_view.py`、`test_windows_length_typed_view.py`、`test_windows_workspacebundle_typed_view.py`、`test_v6_25_contract.py`、共享 `test_windows_ux_i18n.py`（MIGRATED 3 行 + 自有测试函数）
- 改 Core 测试：`app/windows/tests/NFStudio.App.Core.Tests/MappingViewTests.cs`、`LengthViewTests.cs`、`WorkspaceBundleViewTests.cs`
- 未改：lint 脚本、lint baseline、`GATES.json`、`SELF_AUDIT.json`、`conftest.py`、XAML、任何 Rust/CLI 契约。
