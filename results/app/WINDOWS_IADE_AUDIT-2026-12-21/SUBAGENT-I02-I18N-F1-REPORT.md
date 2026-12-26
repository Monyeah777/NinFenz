# SUBAGENT I-02 I18N-F1 报告 · SlotTasks / Provider / Constraint 页面及 Domain 文案迁入 resw

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：`Pages/SlotTasksPage.xaml.cs`（33）、`Pages/ProviderPage.xaml.cs`（33）、`Pages/ConstraintPage.xaml.cs`（31）及对应 Domain UI 文案 `Domain/SlotTasks/SlotTaskText.cs`（13）、`Domain/Provider/ProviderText.cs`（19）。`Domain/Constraint` 无 CJK UI 字面量（`ConstraintText.cs` 是 JSON 语义助手，未改）。
- 未 commit；未改 i18n lint 脚本 / baseline 文件（仍 691，未 `--write`）；未改 GATES / SELF_AUDIT / conftest；未改 XAML。

## 做了什么

### 1) 三页面 code-behind 全量资源化

| 文件 | 迁移前 CJK 字面量 | 迁移后 | 新增 key |
|---|---:|---:|---:|
| `Pages/SlotTasksPage.xaml.cs` | 33 | 0 | `UxCode_SlotTasks_*` 26 个 |
| `Pages/ProviderPage.xaml.cs` | 33 | 0 | `UxCode_Provider_*` 14 个 |
| `Pages/ConstraintPage.xaml.cs` | 31 | 0 | `UxCode_Constraint_*` 24 个 |
| `Domain/SlotTasks/SlotTaskText.cs` | 13 | 0 | `UxCode_SlotTasks_*` 11 个 |
| `Domain/Provider/ProviderText.cs` | 19 | 0 | `UxCode_Provider_*` 13 个 |

- 沿用既有 `UxText.Get/Format`（页面）与 `CoreUxText.Get/Format`（Core Domain）模式；固定文案 Get，带变量的整句用 `{0}`… 占位符模板 Format；含变量的原拼接句按英文语序重组，占位符个数/顺序与旧拼接逐项对齐。
- 重复短句合并：Provider 的「能力卡服务未就绪：+ 请稍后重试」10 处共用 `UxCode_Provider_ServiceNotReadyFormat` / `UxCode_Provider_TryAgainLater`；SlotTasks 的 `[ACCEPTED 已接受]`/`[REJECTED 已拒绝]`、任务清单 accepted 标签各自独立 key（语义不同，未硬合并）。
- 含字面花括号的文案不走 Format：Constraint 根说明的 `pinned {id,version,digest,disabled_rules?}` 拆 `RootTextFormat`（`数据根：{0}`）+ `RootTextSuffix` 两个 Get/拼接，输出与旧代码逐字一致。
- ProviderText 的 `stats={"latency_ms_p50":…}` JSON 结构（纯 ASCII）保留在代码；可翻译头/列表/摘要整行改 Format（`CardHeaderFormat` 14 参数等），`stats` 段原样拼接，避免把字面花括号喂给 `string.Format`。
- `zh-CN` 值由旧字面量逐字还原（全角标点、空格、`→`、`\n`、`<root>`、`<id>` 等）；`en-US` 手写英文，无 CJK；逐 key 校验 zh/en 均非空、zh≠en、Format key 的 `{N}` 集合一致且无游离花括号。

### 2) resw 双语同步（新增 88 key）

- 向 `Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw` 各追加 88 个 key：SlotTasks 37（页面 26 + Domain 11）、Provider 27（页面 14 + Domain 13）、Constraint 24。
- 追加前读当前磁盘（已含并发 i02-i18n-f2 的 AssemblyView/Variables/Card 82 key）：两文件各 3600 → **3688** 条 `<data>`；zh/en key 集合相等；`UxCode_` 共 **1702** 个；无重复 key、无覆盖旧 key。
- 落盘后 ET 回读：88 key 在 zh/en 的值与迁移表逐字一致；en 无 CJK；代码引用集合 == 新增 key 集合（`test_windows_ux_i18n.py::test_ux_code_keys_exist_in_both_languages_and_are_all_referenced` 通过），无未引用/缺失 key。
- 保留 CRLF 行尾；XML 转义 `& < >`；值内换行为真实换行（ET 读回为 \n）。

### 3) 测试锚点改读 zh resw / key（未放松行为断言）

- `app/tests/test_windows_ux_i18n.py`：`MIGRATED` 追加三个页面；末尾新增 `test_migrated_slottasks_provider_constraint_copy_routes_through_ux_text`（页面 + Domain 路由断言、五个文件无 CJK 字面量、旧中文不在源码）。该文件含并发 f2 的改动，只追加本任务部分。
- `test_windows_slottasks_typed_view.py` / `test_windows_provider_typed_view.py`：加 `_resw` / `_zh_copy`（只读该页/Domain 实际引用 key 的 zh-CN 值，缺 key 即失败）；旧中文锚点改为「源码 + 实际引用 zh 资源值」查；各新增一条 `test_*_localized_copy_keys_are_bilingual_and_routed`（key 双语非空、不相等、en 无 CJK、关键路由、源码 CJK 字面量为 0）。
- `test_windows_constraint_typed_view.py`：同上加 `_resw` / `_zh_copy`；旧锚点从 zh resw 读回；`请先填包 id…` gate 锚点改为断言 `UxText.Get("UxCode_Constraint_PackIdRequiredError")` 新代码形状（旧文案仍由 zh 值断言）；含 `\n` 的锚点改为真实换行以对齐 resw 读回值；新增双语/路由测试。
- `app/tests/test_v6_45_e2e.py`：`test_q13_studio_static_accessibility_and_wiring` 中 `[NF-STASK-030..033]` / `[ACCEPTED 已接受]` / `[REJECTED 已拒绝]` 等已入 resw 的锚点改为 `k in cs or k in copy`（copy 由 SlotTasksPage 实际 `UxText` 引用的 zh-CN 值拼成，缺 key 为空即失败）。
- Core tests：`SlotTasksViewTests.cs`、`ProviderViewTests.cs` 的 `Run` 首行加 `CoreUxTextTestCatalog.InstallZh()`；原有大量 exact `==` 中文期望值不改，由真实 zh-CN resw lookup 校验逐字等价。`ConstraintViewTests.cs` 不测页面文案，未改。
- 未删断言、未放宽 expected 值；未改 conftest / GATES / SELF_AUDIT。

## 验证证据（本机 2026-12-26）

| 检查 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_i18n_lint.py --check` | `{"ok": true, "xaml_untagged": 0, "cjk_code_literals": 512, "baseline_cjk_code_literals": 691}`，exit 0。本任务三页贡献 −97（33+33+31）；收尾 512 另含并发 f2 三页 −82；基线文件未改 |
| VS 2022 Community MSBuild `app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal -clp:Summary` | **exit 0，0 个警告 / 0 个错误**；生成 NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0 / PASS**（末行 `PASS: layout clamp/roundtrip + agent policy + ...`；含 SlotTasks/Provider 经 zh-CN resw 的逐字期望断言） |
| pytest：i18n_lint / i18n_resources / ux_i18n / 3 个 typed view / ux_states | **59 passed** |
| pytest：上述 + xaml_wellformed / quality_ratchet / internal_quality_ratchet / v6_pages / v6_page_behaviors | **88 passed** |
| pytest：`test_v6_45_e2e.py::test_q13_studio_static_accessibility_and_wiring`、`test_v6_49_e2e.py::test_15_studio_static_surface`、`test_v6_50_e2e.py::test_14_cli_parity_consent_studio_static` | **3 passed** |
| pytest：`test_windows_a04_blocks1_split.py` + `test_windows_ux_p2_appearance.py` + `test_windows_ux_p2_help.py` | **16 passed** |
| pytest：`test_windows_a04_block_split.py` + `test_windows_a04_blocks_3.py` | **8 passed** |
| `pytest app/tests -k typed_view`（全部 typed-view 静态门） | **413 passed**（9013 deselected） |
| `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)` |

## 遗留 / 设计偏差

- 未做真实 WinUI 运行态验证：未启动应用逐页点击、未切 en-US 实机走查、未跑读屏器/截图；证据为静态门 + MSBuild + Core 单测。英文译文手写，未经母语人工审校。
- 未跑 `app/tests` 全量；按相关面定向验证（见上表）。
- i18n lint 基线文件仍为 691（未 `--write`，遵循「不得调松」；实测 512 ≤ 691 通过）。按 E1/E2 批次惯例是否统一收紧基线由 lead 决定；当前 512 已是含 f2 的最终实测值（可直接 `--write` 收紧到 512）。
- `Domain/Ui/PageStateView.cs` 里 SlotTasks / Constraint 的共享空态工厂仍是中文（该文件是跨页共享 Domain/Ui；本批沿用 E1/E2 做法只迁本页专属 Domain 文案，未改它；Start 空态此前已迁）。其余服务/CLI 级中文消息不在本轮范围。
- 设计偏差：无接口/行为改动；文案结构因英文可翻译需要拆为模板/前后缀，zh 输出与旧代码逐字等价（Root 的 `{id,version,...}` 用 Get 拼接、CardHeader 的 stats 段保留代码拼接，均为避免字面花括号被 `string.Format` 误解析）。
- 并发：期间 `i02-i18n-f2` 完成 AssemblyView/Variables/Card（82 key、−82 CJK）；共享文件 resw、`test_windows_ux_i18n.py` 的双方改动均已合并且回读校验。开始时已有的 `GATES.json` / `SELF_AUDIT.json` 修改等未触碰。
- 临时校验/迁移脚本放在未跟踪的 `.ptc-tmp/`，未纳入交付。

## 本轮触及文件

- 改：`app/windows/src/NFStudio.App/Pages/SlotTasksPage.xaml.cs`、`ProviderPage.xaml.cs`、`ConstraintPage.xaml.cs`；`app/windows/src/NFStudio.App.Core/Domain/SlotTasks/SlotTaskText.cs`、`Domain/Provider/ProviderText.cs`；`Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw`（共享，本任务各 +88 key）。
- 改测试：`app/tests/test_windows_ux_i18n.py`、`test_windows_slottasks_typed_view.py`、`test_windows_provider_typed_view.py`、`test_windows_constraint_typed_view.py`、`test_v6_45_e2e.py`；`app/windows/tests/NFStudio.App.Core.Tests/SlotTasksViewTests.cs`、`ProviderViewTests.cs`。
- 新：本报告。
