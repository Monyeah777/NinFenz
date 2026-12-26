# SUBAGENT I-02 I18N B1 报告 · AiActions / HumanConfirm 页面 UI 文案迁入 resw

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：`AiActionsPage.xaml.cs`、`HumanConfirmPage.xaml.cs` 及对应 Domain typed（`Domain/AiActions`、`Domain/HumanConfirm`）的 UI 文案 / resw。
- 未 commit；未改 `i18n lint` 基线/阈值、`app/results/GATES.json`、`app/results/SELF_AUDIT.json`、`conftest`；未跑 `i18n --write`（留给 lead）。

## 做了什么

### 1) 两页代码后置 CJK 字面量全部迁到 UxText / resw

| 页面 | 原 CJK 字面量 | 迁移后 | 新增 key |
|---|---:|---:|---:|
| `AiActionsPage.xaml.cs` | 65 | 0 | 36（`UxCode_AiActions_*`） |
| `HumanConfirmPage.xaml.cs` | 64 | 0 | 42（`UxCode_HumanConfirm_*`） |

- 沿用 `UxText.Get` / `UxText.Format` 模式，未新增 helper、未改 XAML、未改既有 `UxCode_*` 与页面 x:Uid 资源。
- 带动态值的整句改成 `{0}`… 位置占位模板（如 `AppliedVerdict`、`GateDecisionLine`、`ShowConfirmationLine`、`ListConfirmationLine`），参数表达式/字段顺序与旧拼接一致；纯静态文案（含帮助整段、`RootHint`、`RootHint2` 等）用 `Get`。
- 旧的固定技术字段/错误码（`kind=`、`before_digest=`、`NF-ACT-030`、`NF-HC-004` 等）原样保留在文案中；含中文的整句/片段全部资源化。
- `UxCode_HumanConfirm_RootHint2` 的 `principal{id,kind:human,name,role?}` 含字面花括号，走 `Get` 而非 `Format`，避免 `string.Format` 解析。
- zh-CN 值逐字保留旧 C# 字面量解码后的文案（含全半角标点、前导/尾随空格、`\n` 语义）；en-US 为新增人工译文，无 CJK、非空、与 zh 不同、占位符编号集合与 zh 一致。空格式参数数量/序号已静态核对（`Format` 实参个数 == 占位符最大序号+1）。

### 2) Domain typed UI 文案核查

- 对 `app/windows/src/NFStudio.App.Core/Domain/AiActions/*.cs` 与 `Domain/HumanConfirm/*.cs` 全部文件做了字符串字面量扫描：非 ASCII 字面量 **0**（CJK 只出现在 `///` 注释/说明中，不是 UI 文案）。
- 因此本轮未给 Domain 增加 `CoreUxText` 引用或 Domain key（无 CJK 字面量可迁），也未改这两个 Domain 文件。CoreUxText/Lookup 设施沿用上一批已入库实现。

### 3) resw 双语同步（共享文件，并发 b2 共存）

- 向 `Strings/zh-CN/Resources.resw` 与 `Strings/en-US/Resources.resw` 各追加本任务 78 个 key（36 + 42），均为 append（`git diff --numstat` 显示每个 resw `174 additions / 0 deletions` = 本任务 78 + 并发 `i02-i18n-b2` 96）。
- 每次写前重读磁盘并检查 key 不存在；用临时文件 + `os.replace` 原子替换。最终两语言各 **2910** 个 `<data>`，zh/en key 集合相等，本任务 78 个 key 在两种语言都在且值 round-trip 一致；b2 的 96 个 key 保留。
- 未改既有 `UxCode_*` 值和页面 x:Uid 条目。

### 4) 必要测试的拷贝锚点同步（不放松行为断言）

- `app/tests/test_windows_aiactions_typed_view.py`：新增 `_zh_copy(page)`（只读该页 `UxText.Get/Format("key")` 实际引用的 zh-CN resw，并断言 key 存在）；旧中文文案锚点改为 `anchor in page or anchor in copy`；V6-47 关键字 token 也允许命中 zh copy。方法/控件/确认门/`ShellActivity` 通知计数等行为锚点未改。
- `app/tests/test_windows_humanconfirm_typed_view.py`：同样新增 `_zh_copy(page)`；纯文案锚点改 `page or copy`；代码级锚点更新为新路由（`UxText.Get("UxCode_HumanConfirm_ServiceNotReady")` ×7、`SetName(..., UxText.Get("...NamePrefix") + ...)`、状态标签/括号标签的 `UxText.Get(...)` 分支），`_vm.Accept*`、服务调用签名、数量断言、`blocked`/`OkValue` 分支等行为断言保持不变。
- `app/tests/test_windows_ux_i18n.py`：MIGRATED 追加 `AiActionsPage.xaml.cs`、`HumanConfirmPage.xaml.cs`（与 b2 追加的 Diff/Start 行及 b2 的路由断言并存）。
- 未改 `test_v6_47_e2e.py` / `test_v6_56_e2e.py`：两处静态 studio 测试原样通过（旧关键字在 XAML 或 zh copy 中仍可命中）。

## 验证证据（本机 2026-12-26）

| 命令/门 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_i18n_lint.py --json` | `{"ok": true, "xaml_untagged": 0, "cjk_code_literals": 1268, "baseline_cjk_code_literals": 1514}`（HEAD 基线 1514 → 当前 1268，下降 246；其中本任务两页 129=65+64 → 0，其余 117 为并发 b2 的 Diff/Start/PageState 迁移） |
| `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` | **exit 0**：NFStudio.CoreClient / NFStudio.App.Core / NFStudio.App 全生成，0 error |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0 / PASS**（`PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`） |
| `python -X utf8 -m pytest app/tests/test_windows_aiactions_typed_view.py app/tests/test_windows_humanconfirm_typed_view.py app/tests/test_windows_ux_i18n.py app/tests/test_windows_i18n_resources.py app/tests/test_windows_i18n_lint.py -q` | 最终 **31 passed**（b2 追加一条后；本任务首次 30 passed） |
| `pytest test_windows_ux_undo.py test_windows_ux_a11y_global.py test_windows_ux_a11y.py test_windows_ux_p2_appearance.py test_windows_ux_terms.py test_windows_v6_pages.py test_windows_v6_page_behaviors.py test_windows_xaml_wellformed.py test_v6_22_contract.py -q` | **65 passed** |
| `pytest test_v6_47_e2e.py::test_q14_studio_static_accessibility_performance_and_regression test_v6_56_e2e.py::test_01_schema_fixtures_registry_docs_errors_studio_static -q` | **2 passed** |
| `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)` |

补充：变更前两页 `LITERAL.matches(CJK)` 分别 65 / 64；变更后逐页为 0。证据文件 `results/app/WINDOWS_IADE_I18N_LINT_BASELINE-2026-12-24.json` 仍为 `cjk_code_literals: 1514`（`git status` 显示该文件未修改）。

## 遗留 / 说明

- 未做真实 WinUI 运行态验证（未启动应用逐页点击、未切 en-US 实机走查、未做读屏器/截图）；本轮证据是静态门 + MSBuild + Core 单测。
- 英文译文为本轮新增，未经母语人工审校。
- 未跑 `app/tests` 全量（只跑上述定向 + 相关静态门 + v6_47 q14 / v6_56 test_01 + Core tests）；`app/results/GATES.json`、`app/results/SELF_AUDIT.json` 的修改在本轮开始前已存在，非本任务触碰；baseline 未重写，`i18n --write` 留给 lead。
- 本任务内容仅为字符串→resw 与锚点同步，未改任何业务分支/正确性/确认门/错误码逻辑；XAML 未改。

## 触及文件

- 改：`app/windows/src/NFStudio.App/Pages/AiActionsPage.xaml.cs`、`app/windows/src/NFStudio.App/Pages/HumanConfirmPage.xaml.cs`；`app/windows/src/NFStudio.App/Strings/{zh-CN,en-US}/Resources.resw`（共享，本任务各 +78 key；合计 +174 含 b2）；`app/tests/test_windows_aiactions_typed_view.py`、`app/tests/test_windows_humanconfirm_typed_view.py`；`app/tests/test_windows_ux_i18n.py`（MIGRATED 追加，b2 同文件追加）。
- 新：本报告。
- 未改：`results/app/WINDOWS_IADE_I18N_LINT_BASELINE-2026-12-24.json`、`scripts/windows_i18n_lint.py`、GATES/SELF_AUDIT/conftest、`Domain/AiActions/*`、`Domain/HumanConfirm/*`。
