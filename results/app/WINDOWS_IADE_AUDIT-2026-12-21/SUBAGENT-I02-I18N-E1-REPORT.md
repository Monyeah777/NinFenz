# SUBAGENT I-02 I18N-E1 报告 · Qa / EvidenceGap / FormTemplate 页面及 Domain 文案迁入 resw

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：`Pages/QaPage.xaml.cs`（38）、`Pages/EvidenceGapPage.xaml.cs`（37）、`Pages/FormTemplatePage.xaml.cs`（36）及对应 Domain UI 文案 `Domain/FormTemplates/FormTemplateText.cs`（30）。
- 未 commit；未改 i18n lint 基线（仍 872，未跑 `--write`）；未改 GATES / SELF_AUDIT / conftest；未改 XAML。

## 做了什么

### 1) 三个页面 code-behind 全量资源化

| 文件 | 迁移前 CJK 字面量 | 迁移后 | 新增 key |
|---|---:|---:|---:|
| `Pages/QaPage.xaml.cs` | 38 | 0 | `UxCode_Qa_*` 27 个 |
| `Pages/EvidenceGapPage.xaml.cs` | 37 | 0 | `UxCode_EvidenceGap_*` 19 个 |
| `Pages/FormTemplatePage.xaml.cs` | 36 | 0 | `UxCode_FormTemplate_*` 27 个 |
| `Domain/FormTemplates/FormTemplateText.cs` | 30 | 0 | `UxCode_FormTemplate_*` 26 个 |

- 沿用 `UxText.Get/Format`（页面）与 `CoreUxText.Get/Format`（Core Domain）模式；固定文案用 Get，带变量的整句用带 `{0}`… 占位符的模板 Format；重复短句合并同一 key（如 Qa 的 3 处选条提示共用 `UxCode_Qa_SelectItemFirst`、3 处「请先加载问答集」共用 `UxCode_Qa_LoadSetFirst`，EvidenceGap 的 4 处「核心服务未就绪」共用 `UxCode_EvidenceGap_CoreServiceNotReady`，FormTemplate 的 4 处「服务未就绪」共用 `UxCode_FormTemplate_ServiceNotReady`）。
- 含变量的模板参数个数/顺序按旧拼接逐项对齐；纯 ASCII 结构化字段（`form=`、`kind=`、`state=`、`digest=`、`starter.title=`、`template_digest=` 等）保持代码拼接不变。
- FormTemplate 根数据说明含字面 `{templates,samples}`，为避免被 `string.Format` 当格式项解析，拆为 `UxCode_FormTemplate_RootTextPrefix` + 根值 + `UxCode_FormTemplate_RootSourceSuffix` 三个 Get 拼接，展示文本与旧代码逐字一致。
- `FormTemplateText.cs`：ConflictLine / InvalidLine / MissingTemplateLine / MissingSampleForFormLine / MissingSampleForTemplateLine / LoadedStatus / TemplateDetail 的头行、所属形态行、来源行、填写单元标题/单元行、关联样例/无样例提示 / SampleDetail 头行、document 行 / TemplateStartStatus / SampleOpenStatus（already 与 fresh 两分支各自 Format）/ VerifyIssueLine / VerifyDetail 头行、通过/不通过词 / VerifyStatus 两分支 / ExportDetail 头行 / ExportStatus 全部改走 CoreUxText。`Short` 的 `…` 与其余纯 ASCII 拼接保留原样。
- 对应 Domain 检查：`Domain/Qa/*`（QaText/QaViews/QaViewParser/QaPageViewModel）与 `Domain/EvidenceGap/*` 没有 CJK UI 字面量（仅 `…` 等非 CJK 字符），未改；相关 Service 文件也无 CJK UI 字面量。

### 2) resw 双语同步（新增 99 key）

- 向 `Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw` 各追加 99 个 key（Qa 27、EvidenceGap 19、FormTemplate 53 = 页面 27 + Domain 26）。
- 追加前校验 key 无重复且不与既有 key 冲突；zh 值由旧字面量逐字还原（含全角符号、空格、`→` 与换行位置），en 为手写英文；逐 key 校验 zh/en 均非空、zh≠en、en 无 CJK、占位符 `{N}` 集合一致。
- 落盘后重读：两文件各 3326 → 3425 条 data（含当时工作区既有 3326），key 集合相等；本次 99 key 的 zh/en 值与表逐字一致。随后并发会话又追加 93 key，当前为 3518/3518，本任务 99 key 均在。
- 全仓 `UxCode_` 资源与 `UxText|CoreUxText.Get|Format` 引用集合一致（`test_windows_ux_i18n.py::test_ux_code_keys_exist_in_both_languages_and_are_all_referenced` 通过）；无新增未引用 key。
- 新增 key 均落在 `UxCode_` 命名空间，不落入页面 x:Uid 命名空间；XAML 静态文本计数（1893 x:Uid / 1939 静态属性）未变。

### 3) 测试锚点改读 zh resw / key（未放松行为断言）

- `app/tests/test_windows_ux_i18n.py`：`MIGRATED` 追加三个页面；末尾新增 `test_migrated_qa_evidencegap_formtemplate_copy_routes_through_ux_text`（三页 UxText 路由 + FormTemplateText CoreUxText 路由 + 四个文件源码无 CJK 字面量 + 旧中文不在源码）。
- `test_windows_qa_typed_view.py`、`test_windows_evidencegap_typed_view.py`、`test_windows_formtemplate_typed_view.py`：加 `_resw`/`_zh_copy`（只读该页/Domain 实际引用 key 的 zh-CN 值，缺 key 即断言失败）；旧中文锚点改「源码或 zh 资源值」查；把确认闸/核心未就绪/错误分支等原本断言代码里中文的精确代码锚点改为断言 `UxText.Get("UxCode_…")` 的新代码形状，旧文案本身仍由 `_zh_copy` 断言；各新增一条 `test_*_localized_copy_keys_are_bilingual_and_routed`（key 集合在 zh/en 均存在、非空、不相等、en 无 CJK，并断言关键路由与旧中文已不在源码）。
- `test_v6_32_e2e.py::test_s4_registry_consent_and_studio_static`：`[CONFIRMED→降级` 代码锚点改从 QaPage 引用的 zh-CN resw 值读回（其余锚点仍在源码）。
- `test_v6_34_e2e.py::test_q14_studio_static_surface`：`NF-FT-` 锚点改从 FormTemplatePage 引用的 zh-CN resw 值读回（`以此形态开一单` 仍在 XAML）。
- `app/windows/tests/NFStudio.App.Core.Tests/FormTemplateViewTests.cs`：`Run` 首行加 `CoreUxTextTestCatalog.InstallZh()`；原有大量 exact `==` 中文期望值不改，改由真实 zh-CN resw lookup 通过，校验 CoreUxText 输出与旧文案逐字一致。
- 未删断言、未放宽 expected 值；未改 conftest / GATES / SELF_AUDIT。

## 验证证据（本机 2026-12-26）

| 检查 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_i18n_lint.py --check`（本任务三页迁移完成时） | `ok:true, xaml_untagged:0, cjk_code_literals:761, baseline 872`，exit 0；本任务三页贡献 −111（38+37+36） |
| 同上（收尾快照，含并发 Environment/Context/Workbench.Assemble 等改动） | `ok:true, xaml_untagged:0, cjk_code_literals:691, baseline 872`，exit 0；baseline 文件未改 |
| VS 2022 Community MSBuild `app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal -clp:Summary`（两次） | **exit 0，0 个警告 / 0 个错误**；生成 NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | 首次 exit 1，唯一 FAIL 为并发的 Environment 文案 key 尚未落 resw（非本任务文件）；并发方补上 resw 后同命令重跑 **exit 0 / PASS**（含 FormTemplateViewTests 经真实 zh-CN resw 的逐字期望） |
| pytest：i18n_lint / i18n_resources / ux_i18n / qa_typed_view / evidencegap_typed_view / formtemplate_typed_view | **46 passed**（收尾重跑） |
| pytest：全部 `test_windows_ux_*.py` + `test_windows_v6_pages.py` + `test_windows_v6_page_behaviors.py` + `test_windows_xaml_wellformed.py` + `test_windows_internal_quality_ratchet.py` + `test_windows_quality_ratchet.py` + 3 个 typed view + i18n 两文件 | **169 passed** |
| pytest：`test_v6_32_e2e.py::test_s4_registry_consent_and_studio_static`、`test_v6_55_e2e.py::test_01_schema_fixtures_registry_docs_errors_studio_static`、`test_v6_34_e2e.py::test_q14_studio_static_surface` | **3 passed** |
| `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)` |

补充：本任务三页迁移完成后的第一次全量 `test_windows_ux_*.py` 相关 169 项测试在并发 Environment resw 落地后通过；并发环境页期间 Core 首跑失败的唯一项已如实登记，未修改任何并发方文件。

## 遗留 / 设计偏差

- 未做真实 WinUI 运行态验证：未启动应用逐页点击、未切 en-US 实机走查、未跑读屏器或截图；证据为静态门 + MSBuild + Core 单测。英文译文为手写，未经母语人工审校。
- 未跑 `app/tests` 全量；按相关面定向验证（见上表）。
- i18n lint 基线文件仍为 872（未 `--write`，遵循「不得调松」；收尾实测 691 ≤ 872 通过）。是否统一更新基线由 lead 决定。
- 并发：开工时工作区只有 GATES/SELF_AUDIT 既改；期间其他 agent 改了 Environment/Context/Workbench.Assemble 及 resw（非本任务，未触碰）。本任务收尾 lint 691 含其贡献；本任务三页迁移刚完成时立即测得 761（872−111）可单独归因。
- 设计偏差：无接口/行为改动；文案结构（模板/前缀/短句）按英文可翻译需要重组，zh 输出与旧代码逐字等价；`UxCode_FormTemplate_RootSourceSuffix` 含字面花括号，走 Get 拼接而不走 Format。
- 临时校验/迁移脚本放在未跟踪的 `.ptc-tmp/i02_e1_*`，未纳入交付。

## 本轮触及文件

- 改：`app/windows/src/NFStudio.App/Pages/QaPage.xaml.cs`、`EvidenceGapPage.xaml.cs`、`FormTemplatePage.xaml.cs`；`app/windows/src/NFStudio.App.Core/Domain/FormTemplates/FormTemplateText.cs`；`app/windows/src/NFStudio.App/Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw`（本任务各 +99 key）。
- 改测试：`app/tests/test_windows_ux_i18n.py`、`test_windows_qa_typed_view.py`、`test_windows_evidencegap_typed_view.py`、`test_windows_formtemplate_typed_view.py`、`test_v6_32_e2e.py`、`test_v6_34_e2e.py`；`app/windows/tests/NFStudio.App.Core.Tests/FormTemplateViewTests.cs`。
- 新：本报告。
