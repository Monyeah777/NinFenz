# SUBAGENT I-02 I18N-D1 报告 · ReadingSet / PackageSource / OfflineTaskPackage 页面及 Domain 文案迁入 resw

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：`Pages/ReadingSetPage.xaml.cs`、`Pages/PackageSourcePage.xaml.cs`、`Pages/OfflineTaskPackagePage.xaml.cs` 及 `Domain/ReadingSet`、`Domain/PackageSource`、`Domain/OfflineTaskPackage` 的 UI 文案。
- 未 commit；未改 `scripts/windows_i18n_lint.py`、lint baseline（仍 1127）、`GATES.json`、`SELF_AUDIT.json`、`conftest.py`。

## 做了什么

### 1) 三个页面的 CJK 字符串字面量全量迁移（44 × 3 = 132 → 0）

| 页面 | 迁移前 CJK 字面量 | 迁移后 | 新增 key |
|---|---:|---:|---:|
| `ReadingSetPage.xaml.cs` | 44 | 0 | `UxCode_ReadingSet_*` 29 个 |
| `PackageSourcePage.xaml.cs` | 44 | 0 | `UxCode_PackageSource_*` 33 个 |
| `OfflineTaskPackagePage.xaml.cs` | 44 | 0 | `UxCode_OfflineTaskPackage_*` 31 个 |

- 沿用 `UxText.Get`（静态整句）/ `UxText.Format`（带 `{0}`… 占位符的整句模板）模式；页面 code-behind 无 CJK 字符串字面量。
- `zh-CN` 值逐字来自旧拼接（逐字检查：132 个旧 CJK 字面量片段均可在新增 zh 资源值中找到）；`en-US` 为手写英文、无 CJK，技术字段名/占位符顺序与 zh 模板一致。
- `OfflineTaskPackagePage` 额外把仅含全角冒号的 issue/invalid 行迁为模板：`UxCode_OfflineTaskPackage_IssueLineFormat`、`UxCode_OfflineTaskPackage_InvalidLineFormat`（zh 保留全角 `：`，en 用 `: `；代码保留 `"\n"` + Format）。
- `ShowError` 中 `FailureReasonText.Text` 与 `AutomationProperties.SetName(FailureReasonText, ...)` 复用同一次 Format 结果，读屏文案不变。
- ReadingSet 门禁结果后缀 ` · 放行` / ` · 不放行（blocked）` 改为独立资源 key，`allowed` 判定逻辑不变。

### 2) 对应 Domain 的 UI 文案核查

- 用字符串字面量正则扫描 `Domain/ReadingSet`、`Domain/PackageSource`、`Domain/OfflineTaskPackage` 全部 `.cs`：CJK 字符串字面量均为 **0**（三个目录中的中文只存在于 XML doc 注释）。
- 因无 UI 字面量，本轮未改这三个 Domain 的源码、未新增 `CoreUxText` key；在三份 typed-view 测试的本地化用例中加入了 Domain 字符串字面量扫描（CJK 必须为 0），防止以后回潮。

### 3) resw 双语同步

- 向 `Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw` 各追加 **93** 个 key（两文件各 data 3102 → 3195；合并并发 d2 后收尾快照各 3326，UxCode_ 1340；本任务的 93 个 key 在两语言中逐个校验非空、无重名、已保留）。
- 每页引用的 key 集合与该页资源完全一致；`UxCode_` 资源与代码引用集合一致（`test_windows_ux_i18n.py` 通过）。

### 4) 必要测试锚点更新（不放松行为断言）

- `app/tests/test_windows_readingset_typed_view.py`：新增 `_zh_copy(page)` 从真实 zh-CN resw 读取该页引用的资源值；旧中文锚点改为源码/zh 资源值均可查；旧拼接代码锚点改成对应的 `UxText.Format(...)` 调用与参数顺序；新增双语/路由测试与 Domain 字面量检查。
- `app/tests/test_windows_packagesource_typed_view.py`：同法合并 zh resw 文案；`old_copy` 与旧文案锚点走 zh 资源值；新增双语/路由测试与 Domain 字面量检查。
- `app/tests/test_windows_offlinetaskpackage_typed_view.py`：同法；失败分支、unavailable、`FailureReasonText` SetName 锚点更新为新 `UxText` 代码；issue 锚点从 `"\n[ISSUE] "` 改为检查 zh 模板 `[ISSUE] `（代码仍以 `"\n" + UxText.Format(...)` 拼接）；新增双语/路由测试与 Domain 字面量检查。
- `app/tests/test_windows_ux_i18n.py`：`MIGRATED` 追加三个页面；新增 `test_migrated_readingset_packagesource_offlinetaskpackage_copy_routes_through_ux_text`，断言页面走资源且旧中文不再留在源码。
- `app/tests/test_v6_20_contract.py`：`PackageSourcePage.xaml.cs` 的静态 `verdict=` 锚点改为可命中该页通过 `UxText` 引用的 zh-CN 资源值（`copy` 只由该页实际引用的 key 拼成；未删 token 断言）。
- Core tests 无需改锚点：三个 Domain 没有 UI 字面量，既有 typed view/parser 测试不变。

## 验证证据（本机 2026-12-26）

| 检查 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_i18n_lint.py --check`（本任务三页迁移完成时） | `ok:true, xaml_untagged:0, cjk_code_literals:995, baseline:1127`，exit 0；本任务贡献 −132 |
| 同上（收尾工作区快照，含并发 d2 的 Recording/Impact/Regression） | `ok:true, xaml_untagged:0, cjk_code_literals:872, baseline:1127`，exit 0；基线文件未改 |
| VS 2022 Community MSBuild `NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -v:normal` | **exit 0，0 个警告 / 0 个错误**（`NFStudio.CoreClient`、`NFStudio.App.Core`、`NFStudio.App` 生成；normal 日志中 warning/error 诊断行均为 0；构建发生在并发 d2 源码落盘之后） |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0 / PASS**（末行 `PASS: layout clamp/roundtrip + ...`） |
| pytest：i18n_lint / i18n_resources / ux_i18n / 三个 typed-view 测试 | **42 passed**（初次合并前） |
| pytest：全部 `test_windows_ux_*.py` + `test_windows_v6_pages.py` + `test_windows_v6_page_behaviors.py` + `test_windows_xaml_wellformed.py` + `test_windows_quality_ratchet.py` + `test_windows_internal_quality_ratchet.py` + i18n_lint/resources + 三个 typed-view 测试（并发 d2 合并后重跑） | **167 passed** |
| pytest：`test_v6_20_contract.py` + `test_v6_53_e2e.py` + `test_v6_54_e2e.py`（合并后重跑） | **34 passed**（7 + 27） |
| `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)` |
| resw 回读校验（收尾） | zh-CN / en-US 各 3326 data、无重复；本任务 93 key 两语言均存在且非空（ReadingSet 29 / PackageSource 33 / OfflineTaskPackage 31） |

## 遗留 / 设计偏差

- 未做真实 WinUI 运行态验证：未启动应用逐页操作、未切 en-US 实机走查、未跑读屏器/截图；证据为静态门 + MSBuild + Core 单测。英文译文为手写，未经母语人工审校。
- 未跑 `app/tests` 全量及所有 v6 e2e（如 `test_v6_58_e2e.py` 等与这三页无关的旧面），按相关面定向验证（见上表）。
- 收尾工作区含并发 `i02-i18n-d2` 的 Recording/Impact/Regression 改动与本人改动共用两个 resw 和 `test_windows_ux_i18n.py`；我写后重读过并在其落盘后重跑 lint / 167 静态门 / 34 个 v6 门 / MSBuild / Core tests。若 d2 在我最后验证后仍有源码改动，请 lead 以最终合并树重跑一次 build/gates。
- 基线文件仍为 1127（未 `--write`，按要求未调松 lint 也未改 baseline）；当前实测 872，待 lead 决定是否在最终统一轮更新基线。
- 工作区原有/并发的 `app/results/GATES.json`、`app/results/SELF_AUDIT.json` 修改及 untracked 文件本轮未触碰、未 commit。
- 设计偏差：无接口/行为改动；全角标点仅在英文译文改为半角（OfflineTaskPackage issue/invalid 行的中文 `：` 保留在 zh 模板）；所有旧中文文案含义与技术字段均保留。

## 本轮触及文件

- 改：`app/windows/src/NFStudio.App/Pages/ReadingSetPage.xaml.cs`、`PackageSourcePage.xaml.cs`、`OfflineTaskPackagePage.xaml.cs`；`Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw`（共享文件，本任务各 +93 key）。
- 改测试：`app/tests/test_windows_readingset_typed_view.py`、`test_windows_packagesource_typed_view.py`、`test_windows_offlinetaskpackage_typed_view.py`、`test_windows_ux_i18n.py`（共享，合并 d2）、`test_v6_20_contract.py`。
- 未改：三个 Domain 源码（无 UI 字面量）、lint 脚本/基线、GATES/SELF_AUDIT/conftest。
- 新：本报告 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-I02-I18N-D1-REPORT.md`。
