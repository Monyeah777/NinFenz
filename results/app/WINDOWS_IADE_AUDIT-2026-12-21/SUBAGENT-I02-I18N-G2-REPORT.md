# SUBAGENT I-02 I18N-G2 报告 · Induction / FormPreview / ReferenceImpact 三页及对应 Domain 文案迁入 resw

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：`Pages/InductionPage.xaml.cs`、`Pages/FormPreviewPage.xaml.cs`、`Pages/ReferenceImpactPage.xaml.cs`；对应 `Domain/Induction/InductionText.cs` + `InductionProposal.cs`、`Domain/FormPreview/FormPreviewText.cs`、`Domain/ReferenceImpact/ReferenceImpactText.cs` + `ReferenceImpactViews.cs`（仅注释内被引号包住的中文）。
- 未 commit；未改 `scripts/windows_i18n_lint.py`、lint baseline 文件（仍 512，未 `--write`）、`GATES.json`、`SELF_AUDIT.json`、`conftest.py`；未改 XAML。
- 并发：`i02-i18n-g1` 同时迁 InputLock / LocalModel / Reflow 与共享 resw / `test_windows_ux_i18n.py`。共享 resw 约定同一把锁 `.ptc-tmp/i02_g_resw.lock`（O_CREAT|O_EXCL），只追加自己的 key、写前重读、os.replace、写后回读。最终 g1 的 71 key 与本任务 115 key 均在位。

## 做了什么

### 1) 三页 code-behind 全量资源化

| 文件 | 迁移前 CJK 字面量 | 迁移后 | 新增 key |
|---|---:|---:|---:|
| `Pages/InductionPage.xaml.cs` | 23 | 0 | 17 |
| `Pages/FormPreviewPage.xaml.cs` | 23 | 0 | 17 |
| `Pages/ReferenceImpactPage.xaml.cs` | 22 | 0 | 18 |

- 沿用 `UxText.Get`（静态整句）/ `UxText.Format`（`{0}` 占位整句模板）模式；含变量的原拼接句改整句模板，实参顺序与原拼接逐项对齐；`(未就绪)`、`请稍后重试` 等共享片段抽为每域独立 key。
- 纯 ASCII 拼接片（字段名、`status=`、`report_digest=`、`path=`、`nf://…`、`(path_fallback)` 等）继续留在代码拼接，不新增 zh==en 资源。
- 原有方法签名、控件名、事件、服务调用与入参次序均未改；未新增接口/行为。
- 新 key 全部直接以 `UxText.Get/Format("UxCode_…")` 字面量引用（供 `test_windows_ux_i18n.py` 的 key↔代码引用一致性门校验）。

### 2) 对应 Domain UI 文案

| 文件 | 迁移前 CJK 字面量 | 迁移后 | 新增 key |
|---|---:|---:|---:|
| `Domain/Induction/InductionText.cs` | 22 | 0 | 13 |
| `Domain/Induction/InductionProposal.cs` | 3 | 0 | 2 |
| `Domain/FormPreview/FormPreviewText.cs` | 38 | 0 | 27 |
| `Domain/ReferenceImpact/ReferenceImpactText.cs` | 30 | 0 | 21 |
| `Domain/ReferenceImpact/ReferenceImpactViews.cs` | 1（注释） | 0 | 0 |

- `InductionText` 全部 13 个含中文方法改 `CoreUxText.Format/Get` 整句模板（StartStatus / CandidateDetail / 引文后缀 / Evidence 头 / 原提案后缀 / Accept·Reject 动词 / DecideStatus / EditStatus / CheckStatus / ShapePreview / ApplyStatus / AppliedText）；DigestLine、CandidateLine、IssueLine 的纯 ASCII 拼接保留。
- `InductionProposal.TrySetExamples` 的 2 条错误文案改 `CoreUxText.Get/Format`（`examples must be a JSON string array` / `examples is not valid JSON: {0}`），逐字保持旧中文。
- `FormPreviewText`：StatusLabel 4 值、Anchors 空提示、Parity 对齐/未对齐后缀、HtmlSummary、BlockLine、PageButtonContent/AutomationName、PageBody 逐项、CardsStatus、QaLine/ QaStatus、UnknownStatus、BlocksStatus、NotAlignedSuffix、SourceItemAutomationName、SourceResult 头/未解析行/issue 行、SourceStatus、VerifyResult 头/issue 行、VerifyStatus 两分支全部改 `CoreUxText`；DigestLine/Parity 头/Html 头部前缀/PageButtonTag/SourceItemContent/各 ASCII 行保留。
- `ReferenceImpactText`：`SaveStatus`、`StaleRefreshedStatus`、`LocatePathFallbackSuffix` 由 `const` 改 `static` 只读属性（调用点语法不变），改读 `CoreUxText.Get`；LookupStatus / Summary（含 `（无）`）/ Coverage / Affected（transitive·direct 两词）/ AffectedCount / AffectedDetail / LocationDetail / LocateSucceeded / LocateDocumentSuffix（含无地址回退）/ LocateSourceMissingSuffix / LocateOrderStatus / LocateFailed / SaveResult / VerifyCurrentSuffix 改 `Format`。Digest / Unresolved / Location / Verify 等纯 ASCII 文案保留。
- `ReferenceImpactViews.cs` 的 XML 注释 `旧页 "总 " …` 改为 `旧页「总 」…`（仅注释，消掉被引号包住的 CJK literal）；Domain 三目录 `.cs` 现全部 0 个含 CJK 字符串字面量。
- 服务/CLI 级中文消息不在 `Domain/` 且不在本轮 lint 计数内，未动。

### 3) resw 双语同步（本任务 +115 key）

- 向 `Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw` 各追加 115 个 `UxCode_*` key：Induction 页 17 + Induction Domain 15（13+2）+ FormPreview 页 17 + FormPreview Domain 27 + ReferenceImpact 页 18 + ReferenceImpact Domain 21 = 115。
- 合并时读取当前磁盘（含 g1 已写入的 71 key），在共享锁内只向 `<root>` 前追加自己的 `<data name=… xml:space="preserve"><value>…</value></data>`，不重写/不重排既有条目；XML 转义 `<`/`>`/`&`，模板换行写成真实换行。
- 收尾回读（g1 统一 LF 后）：zh/en 各 **3874** 条 `<data>`、`UxCode_` **1888**、key 集合相等、CRLF 0、文件末尾换行；本任务 115 key 的 zh/en 值逐字等于同一表（`bad 0`）。
- zh-CN 值逐字来自旧字面量（全角标点、` · `、`→`、换行、占位符顺序一致）；en-US 为手写英文、无 CJK 字符。占位符个数/序号 zh/en 完全一致。
- key 命名：`UxCode_Induction_*`、`UxCode_FormPreview_*`、`UxCode_ReferenceImpact_*`；无与页面 x:Uid 命名空间冲突。

### 4) 测试锚点改读 zh resw（未放松行为断言）

- `app/tests/test_windows_induction_typed_view.py`、`test_windows_formpreview_typed_view.py`、`test_windows_referenceimpact_typed_view.py`：新增 `_resw(path)` / `_zh_copy(*sources)`（`ET` 解析 zh-CN resw，按源码实际引用的 key 取值）；旧中文锚点 surface 改为 `源码 + "\n" + _zh_copy(源码)`，其中 `_zh_copy` 把 resw 实际换行还原为旧 C# 字面量的 `\n` 转义，使 `"\\n下一单：recipe start "`、`r"\n当前重算：affected_objects="` 等旧锚点仍逐字命中。
- Induction：`'action == "accept" ? "接受" : "丢弃"'` 旧分支锚点改为等价的资源路由锚点 `'action == "accept" ? CoreUxText.Get("UxCode_Induction_AcceptVerb") : CoreUxText.Get("UxCode_Induction_RejectVerb")'`；zh 值仍为 `接受`/`丢弃`（在 resw）。原锚点清单其余全部保留。
- 三个 typed view 文件各新增一个 `*_localized_copy_keys_are_bilingual_and_routed` 测试：key 数量下限（32 / 44 / 39）、zh/en 双存在非空、zh≠en、en 无 CJK、关键 `UxText`/`CoreUxText` 路由、页面与 domain zero-CJK 字面量、旧中文不再在源码。
- `app/tests/test_windows_ux_i18n.py`：`MIGRATED` 追加 `InductionPage.xaml.cs`、`FormPreviewPage.xaml.cs`、`ReferenceImpactPage.xaml.cs`（追加在 g1 条目之后）；文件尾追加 `test_migrated_induction_formpreview_referenceimpact_copy_routes_through_ux_text`（路由 + zero-CJK + 三 Domain 目录 glob 零 CJK 字面量）。文件保持 LF。
- Core tests：`InductionViewTests.cs`、`FormPreviewViewTests.cs`、`FormPreviewRendererTests.cs`、`ReferenceImpactViewTests.cs` 的 `Run` 首行加 `CoreUxTextTestCatalog.InstallZh();`；原中文逐字期望值不改，经真实 zh-CN resw lookup 校验（exact equality 断言验证 CoreUxText 输出与旧文案逐字一致）。
- 未重命名/删除/放松既有断言；新增补的是双语非空/无 CJK/翻译差异/路由/零 CJK 门。

## 验证证据（本机 2026-12-26，最终工作区；含并发 g1 改动）

| 检查 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_i18n_lint.py --check` | `{"ok": true, "xaml_untagged": 0, "cjk_code_literals": 369, "baseline_cjk_code_literals": 512}`，exit 0。开始时 512；本任务三页贡献 −68（23+23+22），并发 g1 −75，最终 **369**。基线文件未改（仍 512）。 |
| VS 2022 Community `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal -clp:Summary` | **exit 0，0 个警告 / 0 个错误**（CoreClient → App.Core → App 生成；20.10s）。 |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0 / PASS**（末行 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`）；含 Induction/FormPreview/FormPreviewRenderer/ReferenceImpact 经 zh-CN resw 的旧文案逐字断言。 |
| `python -m pytest app/tests -k "typed_view or ux or i18n" -q` | **570 passed, 8864 deselected**（18.78s；含 g1 LF 修复后的全部相关测试）。 |
| `python -m pytest app/tests/test_v6_19_contract.py app/tests/test_v6_37_e2e.py app/tests/test_v6_31_e2e.py app/tests/test_v6_44_e2e.py app/tests/test_v6_62_e2e.py -q` | **58 passed**。 |
| `python -m pytest app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_a04_block_split.py app/tests/test_windows_ux_a11y.py app/tests/test_windows_ux_states.py -q` | **53 passed**。 |
| `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`。 |
| `python -m pytest app/tests/test_text_hygiene.py -q` | **3420 passed**（UTF-8 无 BOM、LF）。 |
| resw 回读校验 | zh/en 各 3874 条；UxCode 1888；key 集合相等；本任务 115 key `bad 0`；CRLF 0、末尾换行。 |
| `git diff --check` | 无输出（exit 0）。 |

## 遗留 / 设计偏差

- 未做真实 WinUI 运行态验证：未启动应用逐页点击、未切 en-US 实机走查/截图、未跑读屏器；证据为静态门 + MSBuild + Core 单测 + 相关 v6 e2e。英文为手写译文，未经母语人工审校。
- 未跑 `app/tests` 全量，也未跑全部 v6 e2e（仅与本任务三页相关的 V6-19/V6-37/V6-31/V6-44/V6-62 与既有 Windows 静态/质量/页面门）。
- lint baseline 文件仍为 512（未 `--write`）；当前实测 369 < 512。基线最终值留给 lead 统一更新。
- 工作区含并发 `i02-i18n-g1` 的 InputLock/LocalModel/Reflow 页面、Domain Text、测试、Core tests 及 resw key（非本人改动），以及开始时已有的 `app/results/GATES.json`、`app/results/SELF_AUDIT.json` 修改、untracked `.ptc-tmp/` 等；本轮未触碰非共享改动，未 commit。共享 resw 与 `test_windows_ux_i18n.py` 的并发改动已合并回读验证。
- 设计偏差：`ReferenceImpactText` 三个 `const` 文案改 `static` 只读属性以经 `CoreUxText` 取资源（调用点不变）；`ReferenceImpactViews.cs` 仅改了一条注释的引号；`UxCode_FormPreview_FileNotJsonObject` 命名为 `UxCode_FormPreview_FileNotAnObject`（避免页面测试锁定的 `JsonObject` 禁用 token）；测试 `_zh_copy` 将 resw 换行还原为 `\n` 字面量以保留旧源码锚点；纯 ASCII 拼接片保留原样。

## 本轮触及文件

- 改（页面）：`app/windows/src/NFStudio.App/Pages/InductionPage.xaml.cs`、`FormPreviewPage.xaml.cs`、`ReferenceImpactPage.xaml.cs`。
- 改（Domain）：`app/windows/src/NFStudio.App.Core/Domain/Induction/InductionText.cs`、`InductionProposal.cs`；`Domain/FormPreview/FormPreviewText.cs`；`Domain/ReferenceImpact/ReferenceImpactText.cs`、`ReferenceImpactViews.cs`（注释）。
- 改（共享 resw）：`app/windows/src/NFStudio.App/Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw`（各 +115 key）。
- 改测试：`app/tests/test_windows_induction_typed_view.py`、`test_windows_formpreview_typed_view.py`、`test_windows_referenceimpact_typed_view.py`、`test_windows_ux_i18n.py`；`app/windows/tests/NFStudio.App.Core.Tests/InductionViewTests.cs`、`FormPreviewViewTests.cs`、`FormPreviewRendererTests.cs`、`ReferenceImpactViewTests.cs`。
- 新：本报告。临时键表/校验脚本：`.ptc-tmp/i02_g2_*`（未跟踪，不纳入交付）。
