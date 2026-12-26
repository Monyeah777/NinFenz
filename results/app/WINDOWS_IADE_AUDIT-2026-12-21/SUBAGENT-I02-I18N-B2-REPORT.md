# SUBAGENT I-02 I18N-B2 报告 · Diff / Start 页面及 Start 状态文案迁入 resw

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：`DiffPage.xaml.cs`、`StartPage.xaml.cs` 及对应 Domain typed UI 文案（`Domain/Ui/PageStateView.cs` 中 Start 相关工厂 + 其依赖的通用 Loading/Error 默认文案）。
- 未 commit；未改阈值/基线文件（仍 1514）；未跑 i18n `--write`；未改 GATES/SELF_AUDIT/conftest（工作区已有其修改，非本轮触碰）。

## 做了什么

### 1) 两个页面 code-behind 全量资源化（CJK → 0）

| 页面 | 原 CJK 字面量 | 迁移后 | 新增 key |
|---|---:|---:|---:|
| `DiffPage.xaml.cs` | 62 | 0 | 39（`UxCode_Diff_*`） |
| `StartPage.xaml.cs` | 55 | 0 | 40（`UxCode_Start_*`） |

- 沿用 `UxText.Get` / `UxText.Format`（与上批 Dataset/Iade/Candidates 一致）：整句插值消息用带 `{0}`…占位符的整模板（如 `UxCode_Diff_RootTextFormat`、`UxCode_Start_OptionsLoadedFormat`、`UxCode_Diff_ExplicitlyAcceptedFormat`），参数表达式与顺序原样传入；纯静态文案用 `UxText.Get`。
- `zh-CN` 值由旧 C# 字面量逐字解码得到，旧中文含义/全半角标点/前导与尾随空格全部保留；`en-US` 为人工新增英文译文（无 CJK、非空、与 zh 不同，占位符编号集合与 zh 一致）。
- 含技术字段/错误码/状态词的文案只资源化中文说明部分或整模板，`NF-AD-*`、`line_diff`、`changed=`、`can_build` 等技术字段原样保留。原仅含全角标点的 3 个 UI 片段（`（report_id=`、`（v`、`step 1/3：state `）也随模板资源化，避免英文界面残留全角标点。
- `ShowChange` 的 Myers hunk / source_refs 等技术拼接未改写；`ClearDisplay` 空串等非文案字面量未动。

### 2) Domain typed UI 文案（PageStateView）

- 按 lead 确认范围：只迁 `Domain/Ui/PageStateView.cs` 的 Start 专用工厂（`StartNoTemplates` / `StartNoSamples` / `StartServiceUnavailable` / `StartLoadFailed`）及它们依赖的通用默认文案（`Loading` 后缀与消息、`Error` 兜底 headline、`ErrorMessage` 兜底消息与「怎么办：」拼接、`RetryLabel`）。其它页面专用工厂未动。
- 经已有 `CoreUxText.Get/Format` 桥读取同一套 resw（`App.xaml.cs` 已装 `CoreUxText.Lookup = UxText.Get`；Core 不依赖 XAML）。`RetryLabel` 由 `const` 改为只读静态属性，调用方/断言兼容。
- 新增 17 个 `UxCode_PageState_*` key。

### 3) resw 双语同步

- 向 `Strings/zh-CN/Resources.resw` 与 `Strings/en-US/Resources.resw` 各追加 96 个 key（39 + 40 + 17）。只 append、写前重读磁盘；与并发 `i02-i18n-b1`（AiActions/HumanConfirm，78 key）互不覆盖。
- 末次核对：zh / en 各 2910 个 `<data>`，两两 key 集合相等；本任务 96 key 在两语言均存在、en 值无 CJK/非空/≠zh、占位符编号集合一致。

### 4) 受影响测试的拷贝锚点同步（不放松行为断言）

- `test_windows_diff_typed_view.py` / `test_windows_start_typed_view.py`：新增 `_zh_copy(page)`——只读取该页 `UxText.Get/Format("key")` 实际引用的 zh-CN resw 值并断言 key 存在；旧中文文案锚点改为「页面源码 + zh 资源文本」查找；控件/事件/服务调用/禁用 JSON/确认闸/顺序断言仍在原 `page`/`xaml` 上。
- `test_v6_43_e2e.py`：DiffPage 静态锚点检查合并该页引用的 zh-CN 资源值（`[IDENTICAL]` 等旧文案锚点）；`AppServices.Diff.*` 行为锚点仍查 cs。
- `test_windows_ux_states.py`：`PageStateView.cs` 源码锚点里迁走的 2 条通用默认文案改为检查 `CoreUxText` 引用 + zh resw 中旧中文原文；Start 两个空态改为检查 `Empty(CoreUxText.Get("UxCode_PageState_Start*Headline")` 并校验旧中文仍在 zh resw。
- `test_windows_ux_i18n.py`：`MIGRATED` 追加 `DiffPage.xaml.cs` / `StartPage.xaml.cs`；新增本组路由断言（UxText / CoreUxText 桥）；与 b1 并发仅追加各自行/断言。
- `NFStudio.App.Core.Tests/UxStatesTests.cs`：`Run` 开头调用已由 top2 提供的 `CoreUxTextTestCatalog.InstallZh()`，使既有中文断言通过真实 zh-CN resw lookup 通过。

## 验证证据（本机 2026-12-26）

| 检查 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_i18n_lint.py --json` / `--check` | `ok: true, xaml_untagged: 0, cjk_code_literals: 1268, baseline_cjk_code_literals: 1514`，exit 0（1514→1268 实际下降 246；其中本任务 2 页 117→0；其余为并发 b1 页面） |
| MSBuild `app/windows/src/NFStudio.App/NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` | **exit 0**；`NFStudio.CoreClient` / `NFStudio.App.Core` / `NFStudio.App` 均生成（0 error） |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0 / PASS**（含 UxStatesTests 经 zh resw lookup 的 PageState 文案断言） |
| pytest 相关 Windows/v6 gates 28 文件 | **215 passed**（50.29s）：diff/start typed view、`test_v6_36_e2e`、`test_v6_43_e2e`、`test_v6_22_contract`、`test_v6_46_e2e`、i18n_lint、i18n_resources、ux_i18n、ux_states、ux_design_gates、ux_p2_illustration、ux_a11y_global、ux_a11y、ux_p2_appearance、ux_terms、xaml_wellformed、v6_pages、v6_page_behaviors、internal_quality_ratchet、quality_ratchet 及 PageStateView 相关 typed view（a03_order_detail_migration、domainpack_wizard、induction、rebuild、reflow、slottasks、stale） |
| `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)` |
| 迁移前后枚举 | 两页 `LITERAL.matches(CJK)`：Diff 62→0，Start 55→0；旧 CJK 字面量逐条验证仍原样存在于新 zh-CN resw 值（无改写/丢失） |

## 遗留 / 说明

- 未做真实 WinUI 运行态验证（未启动应用逐页点击、未切 en-US 实机走查、未做读屏器/截图）；本轮证据为静态门 + MSBuild + Core 单测。英文译文为本轮手写，未经母语人工审校。
- 未跑 `app/tests` 全量（按相关面定向 28 文件 215 项 + Core tests）；未做 PRI dump。
- `PageStateView.cs` 其它页面专用工厂（OrderDetail/Library/... 等）文案不在本轮范围，仍有中文原字面量；通用 Loading/Error 默认文案已 localize，但其它页 `Loading("中文 subject")` 传入的 subject 仍是各页未迁工厂里的中文（lead 批准只动 Start 相关 + 通用默认）。
- i18n lint 基线文件 `results/app/WINDOWS_IADE_I18N_LINT_BASELINE-2026-12-24.json` 仍为 1514（未 `--write`，留给 lead）；当前实际 1268，仍为棘轮下沿。
- 共享 resw 与 `test_windows_ux_i18n.py` 由并发 b1 同时编辑；最终 key 集合一致（2910/2910，相等）且 `test_ux_code_keys_exist_in_both_languages_and_are_all_referenced` 通过（无死 key / 无漏 key）。
- 未 commit；未改 GATES.json / SELF_AUDIT.json / conftest（其工作区修改在任务开始前已存在）。

## 触及文件

- 改：`app/windows/src/NFStudio.App/Pages/DiffPage.xaml.cs`、`Pages/StartPage.xaml.cs`；`NFStudio.App.Core/Domain/Ui/PageStateView.cs`；`Strings/{zh-CN,en-US}/Resources.resw`（本任务各追加 96 key，与 b1 共存）。
- 改测试：`app/tests/test_windows_diff_typed_view.py`、`test_windows_start_typed_view.py`、`test_v6_43_e2e.py`、`test_windows_ux_states.py`、`test_windows_ux_i18n.py`；`app/windows/tests/NFStudio.App.Core.Tests/UxStatesTests.cs`。
- 新：本报告。
