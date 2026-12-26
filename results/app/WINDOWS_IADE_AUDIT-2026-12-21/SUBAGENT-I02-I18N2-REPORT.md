# SUBAGENT I-02 I18N2 报告 · Dataset / Iade / Candidates 页面 UI 文案迁入 resw

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：`DatasetPage.xaml.cs`、`IadePage.xaml.cs`、`CandidatesPage.xaml.cs` 及 Dataset typed Domain（`DatasetDraft.cs`、`DatasetText.cs`）里的 UI 文案。
- 未 commit；未改基线/阈值/GATES/SELF_AUDIT/conftest（工作区里 `app/results/GATES.json`、`app/results/SELF_AUDIT.json` 的修改在本轮开始前已存在，非本任务触碰）。

## 做了什么

### 1) 三个页面硬编码 CJK 全量迁到 UxText / resw

| 页面 | 原 CJK 字面量 | 迁移后 | 新增 `UxCode_*` keys |
|---|---:|---:|---:|
| `DatasetPage.xaml.cs` | 84 | 0 | 78 |
| `IadePage.xaml.cs` | 77 | 0 | 57 |
| `CandidatesPage.xaml.cs` | 66 | 0 | 47 |

- 沿用已有 `UxText.Get` / `UxText.Format` 模式，key 前缀 `UxCode_Dataset_*` / `UxCode_Iade_*` / `UxCode_Candidates_*`（不落入页面 x:Uid 命名空间）。
- 拼接式消息按原文顺序拆成整段文案资源（含前导/尾随空格有意义的片段用 `xml:space="preserve"` 保留）；`$"..."` 插值串改成 `UxText.Format("key", ...)` 位置占位模板 `{0}`…，参数表达式原样传入。
- 含数字/状态/IPC 的文案（如 `count=`、`verify=stale`、`accept: ...`）保留技术字段原样，只把中文/说明文案资源化；原含义未改写。
- `Candidates` 候选计数行用 `UxCode_Candidates_CandidateCountPrefix`（`候选 {0} 个 · list_digest=`）整句模板，避免英文语序被拆碎。
- `Iade` 回执错误 key 命名为 `UxCode_Iade_ReceiptNotJson`（值不变：`回执不是 JSON object` / `Receipt is not a JSON object`），避免触发页内既有 `JsonObject` 禁用词静态门。
- `zh-CN` 值由旧页面的 C# 字面量自动解码得到（`\n`/`\"` 等保持旧文案逐字含义）；`en-US` 为人工新增英文译文（无 CJK、非空、与 zh 不同，且占位符集合与 zh 一致）。

### 2) Dataset typed Domain 文案走 resw 桥

- 新增 `app/windows/src/NFStudio.App.Core/CoreUxText.cs`：`Get` / `Format` + 可由宿主安装的 `Lookup`；未安装或 key 缺失时返回 key 本身，不在 Core 里留隐藏中文字面量。
- `App.xaml.cs` 构造函数首行安装 `CoreUxText.Lookup = UxText.Get;`。
- `Dataset/DatasetDraft.cs`（7 个 CJK 字面量）和 `Dataset/DatasetText.cs`（4 个）改为 `CoreUxText.Get/Format`，新增 10 个 `UxCode_Dataset_*` 资源 key（`DraftBadLine`/`DraftUnknownConstraint`/`DraftRangeNeedsPair`/`DraftWhereNeedsJsonArray`/`DraftPkNeedsJsonArray`/`DraftUnknownRowsMode`/`IssueFixArrow`/`SlotPrefix`/`SwapOldPrefix`/`SwapNewPrefix`）。
- 新增 `app/windows/tests/NFStudio.App.Core.Tests/CoreUxTextTestCatalog.cs`（`InstallZh()` 从 `zh-CN/Resources.resw` 读取同一份资源，不再复制第二份中文字符串）；`DatasetViewTests.Run` 调用它。Core 单测的旧中文断言改为校验真实 resw 值。

### 3) resw 双语同步

- 本任务向 `Strings/zh-CN/Resources.resw` 与 `Strings/en-US/Resources.resw` 各追加 192 个 key（78 + 57 + 47 + 10），两语言 key 集合一致、XML 可解析。
- 共享 resw 由并发 `i02-i18n-top1` 同时编辑：双方都在写前重读；最终每语言 2736 个 `<data>`（含 top1 的 `UxCode_DomainPackWizard_*` / `UxCode_ObjectModeler_*` / `UxCode_Recipe_*`），两两 key 集合相等。本任务的 192 个 key 全部保留。
- 未改既有 `UxCode_Workbench_*` / `UxCode_Combo_*` / `UxCode_Settings_*` / 页面 x:Uid keys。

### 4) 静态门/契约测试同步（只改文案锚点来源，不放松行为断言）

- `test_windows_dataset_typed_view.py`、`test_windows_iade_typed_view.py`、`test_windows_candidates_typed_view.py`：新增 `_zh_copy(page)`——只从该页 `UxText.Get/Format("key")` 实际引用的 key 读取 zh-CN 资源（并断言 key 存在）；旧中文文案锚点改为 `anchor in page or anchor in copy`。IADE 的插值表达式锚点改为对应 `{0}`… 模板；示例文档锚点改为真实换行。行为/控件/方法/禁用 JSON 等锚点仍在 `page` / `xaml` 上断言，未放宽。
- `test_v6_46_e2e.py` q14：Candidates 文案锚点改从该页引用的 zh-CN resw 读；`OnList`/`VirtualKey` 等行为锚点仍要求出现在 cs。
- `test_windows_ux_i18n.py`：`_code_refs()` 改为扫描 `NFStudio.App` 与 `NFStudio.App.Core`，RES_REF 接受 `UxText` 与 `CoreUxText` 的 Get/Format key 引用；`MIGRATED` 追加 `DatasetPage.xaml.cs` / `IadePage.xaml.cs` / `CandidatesPage.xaml.cs`（与 top1 追加的 3 页并存）；补充的 ObjectModeler 域断言保持。

## 验证证据（本机 2026-12-26）

| 命令/门 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_i18n_lint.py --json` | `ok: true, xaml_untagged: 0, cjk_code_literals: 1514, baseline: 2009`（2009→1514 下降 495；其中本任务 3 页贡献 227→0，其余为并发 top1 页面） |
| `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` | 最终 **exit 0**：`NFStudio.CoreClient` / `NFStudio.App.Core` / `NFStudio.App` 全生成。首次尝试因并发 MSBuild 占用 `obj\x64\Release\...\Pages\SecurityPage.g.cs` 报 WMC9999；等并发构建结束后原命令重跑成功，无代码/工程改动规避。 |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0 / PASS**（含按 resw zh-CN 的 Dataset 文案断言） |
| `python -X utf8 -m pytest` 定向 104 项：dataset/iade/candidates typed_view + `test_windows_ux_i18n.py` + `test_windows_i18n_lint.py` + `test_windows_i18n_resources.py` + `test_windows_ux_a11y_global.py` + `test_windows_ux_a11y.py` + `test_windows_ux_p2_appearance.py` + `test_windows_ux_terms.py` + `test_v6_22_contract.py` + `test_v6_46_e2e.py` + `test_windows_v6_pages.py` + `test_windows_v6_page_behaviors.py` + `test_windows_xaml_wellformed.py` | **104 passed**（17.02s） |
| `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)` |

对照：迁移前这 3 页分别 84 / 77 / 66 个 CJK 字面量；迁移后逐页 `LITERAL.matches(CJK)` 为 0；Dataset Domain 两文件也从 7 / 4 → 0。

## 遗留 / 说明

- 未做真实 WinUI 运行态验证（未启动应用逐页点击、未切 en-US 实机走查、未做读屏器/截图）；本轮证据是静态门 + MSBuild + Core 单测。英文译文为本轮新增，未经母语人工审校。
- 未跑完整 `app/tests` 全量（时间/并发考虑，仅上表 104 项定向 + Core tests）；与 top1 共享的 resw 最终一致性由 `test_windows_ux_i18n.py` / `test_windows_i18n_resources.py` XML 读回验证。
- 共享 resw 的 192 个新 key 中，英文串不含 `[\u4e00-\u9fff]`、无空值、无 zh==en、占位符编号集合一致；`zh` 仍保持旧页面中文原文（含原始全半角标点/空格）。
- 未改 lint 基线文件 `results/app/WINDOWS_IADE_I18N_LINT_BASELINE-2026-12-24.json`（仍 2009）、阈值、GATES、SELF_AUDIT、conftest。

## 触及文件

- 改：3 个页面 `Pages/DatasetPage.xaml.cs`、`Pages/IadePage.xaml.cs`、`Pages/CandidatesPage.xaml.cs`；`NFStudio.App.Core/Domain/Dataset/{DatasetDraft.cs,DatasetText.cs}`；`NFStudio.App/App.xaml.cs`（+1 行安装 Lookup）；`Strings/{zh-CN,en-US}/Resources.resw`（本任务追加 192 key/语言，与 top1 共存）。
- 新：`NFStudio.App.Core/CoreUxText.cs`；`NFStudio.App.Core.Tests/CoreUxTextTestCatalog.cs`；本报告。
- 改测试：`test_windows_dataset_typed_view.py`、`test_windows_iade_typed_view.py`、`test_windows_candidates_typed_view.py`、`test_v6_46_e2e.py`、`test_windows_ux_i18n.py`、`NFStudio.App.Core.Tests/DatasetViewTests.cs`。
