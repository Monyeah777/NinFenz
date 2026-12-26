# SUBAGENT I-02 I18N-H1 报告 · Projection / MyActions / Rebuild 三页及对应 Domain 文案迁入 resw

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：`Pages/ProjectionPage.xaml.cs`、`Pages/MyActionsPage.xaml.cs`、`Pages/RebuildPage.xaml.cs`；对应 Domain：`Domain/Projection/ProjectionText.cs`、`Domain/MyActions/MyActionsPayloads.cs`、`Domain/Rebuild/RebuildText.cs`。
- 未 commit；未改 `scripts/windows_i18n_lint.py`、lint baseline（仍 369，未 `--write`）、`GATES.json`、`SELF_AUDIT.json`、`conftest.py`；未改 XAML。
- 并发：`i02-i18n-h2` 同时迁 Length / Mapping / WorkspaceBundle 与共享 resw / `test_windows_ux_i18n.py`。双方约定同用既有共享锁 `.ptc-tmp/i02_g_resw.lock`（O_CREAT|O_EXCL），锁内重读磁盘、只追加自己的 key / MIGRATED 行 / 自己的测试函数、原子 `os.replace`、保持 LF。

## 做了什么

### 1) 三页 code-behind 全量资源化

| 文件 | 迁移前 CJK 字面量 | 迁移后 | 新增 key（去重） |
|---|---:|---:|---:|
| `app/windows/src/NFStudio.App/Pages/ProjectionPage.xaml.cs` | 22 | 0 | 18 |
| `app/windows/src/NFStudio.App/Pages/MyActionsPage.xaml.cs` | 22 | 0 | 18 |
| `app/windows/src/NFStudio.App/Pages/RebuildPage.xaml.cs` | 21 | 0 | 20 |

- 页面用 `UxText.Get`（整句）与 `UxText.Format`（带 `{0}` 占位整句模板）；原拼接句改整句模板，参数顺序逐项对齐原拼接。
- 纯 ASCII 拼接片段（字段名、` · steps=`、` list_digest=`、` · INVALID `、` · FIX：` 之外的 ASCII 片段、` · effective_args=` 等）继续留在代码拼接，不新增 zh==en 资源。
- 原方法签名、控件名、事件、服务调用、访问修饰符均未改；`NF-MA-*` / `NF-RB-*` 等错误码与修复文案整句进入 resw。
- 复用：Projection 的两处 `请先加载投影` 共用 `UxCode_Projection_LoadFirst`；MyActions 两处 `写` / `只读` 分别共用 `UxCode_MyActions_StepWrite` / `UxCode_MyActions_StepReadOnly`。

### 2) 对应 Domain UI 文案

| 文件 | 迁移前 CJK 字面量 | 迁移后 | 新增 key |
|---|---:|---:|---:|
| `app/windows/src/NFStudio.App.Core/Domain/Projection/ProjectionText.cs` | 8 | 0 | 6 |
| `app/windows/src/NFStudio.App.Core/Domain/MyActions/MyActionsPayloads.cs` | 7 | 0 | 5 |
| `app/windows/src/NFStudio.App.Core/Domain/Rebuild/RebuildText.cs` | 13 | 0 | 12 |

- Domain 用 `CoreUxText.Get` / `CoreUxText.Format`（与 G2 `ReferenceImpactText` 同一模式）；三个 Domain 目录现在全部 `.cs` 均无 CJK 字符串字面量（`LITERAL` 同 lint 口径）。
- `ProjectionPageText`：`ListStatus`、`IssueLines`、`LoadedStatus`、`ImpactStatus`（含 INCOMPLETE 后缀）、`WriteStatus` 的 already 后缀改读资源；ListLine / SourceLine / PlacementLine / DetailSummary / ImpactLine / ChangedSources / PlacementDetail 等纯 ASCII 拼接保留。
- `MyActionSpecPayload` / `MyActionParamsPayload`：5 条错误文案改 `CoreUxText`；含字面量花括号的静态错误（`{name,description?,params?,steps}`、`{参数名: 值}`、`{"topic":"hello"}`）用 `Get` 保留单花括号原样；带 `ex.Message` 的 `JSON 解析失败` 用 `Format`，模板只有 `{0}`。
- `RebuildPageText`：`ReportVerdict`（3 条结论含义 + 整行模板）、`ReportDigest`、`EntryDetail` 的 equal 注记、`Listing` 头、`Verification` issue 行、`VerifyStatus` 三分支、`SavedStatus` 改 `CoreUxText`；StateTag / Pair / EntryLine / Blockers 的 ASCII 结构与 `first_diff` 行保持原样。
- `UxCode_Rebuild_EntryEqualNoDiffNote` 的 zh/en value 以真实换行开头，等价旧 `line += "\n（state=equal：...）"`；测试 `_zh_copy` 将 resw 换行还原为 `\\n` 以保留旧 C# 字面量锚点。

### 3) resw 双语同步（本任务 +79 key）

- 向 `app/windows/src/NFStudio.App/Strings/zh-CN/Resources.resw` 与 `Strings/en-US/Resources.resw` 各追加 79 条 `UxCode_*`：Projection 24（页面 18 + Domain 6）、MyActions 23（页面 18 + Domain 5）、Rebuild 32（页面 20 + Domain 12）。
- zh-CN 值逐字来自旧文案（全角标点、空格、` · `、`→`、`；`、`，`一致；模板占位符按原拼接顺序）；en-US 为手写英文、无 CJK；79 key 的 zh/en 占位符编号集合逐 key 一致、zh≠en、非空。
- 共享锁内写入：追加前 zh/en 各 3874 条；本任务写入后各 3953 条、`UxCode_` 1967。收尾快照（含 h2 后续 123 key）各 4076 条、`UxCode_` 2090；zh/en key 集合相等、`data` 数等于去重名数；本任务 79 key zh/en 逐字回读 `bad 0`；CRLF 0、无 BOM、末尾 `</root>\n`。
- 命名空间：`UxCode_Projection_*`、`UxCode_MyActions_*`、`UxCode_Rebuild_*`，均在 `UxCode_` 下，不占页面 x:Uid 命名空间。

### 4) 测试锚点与门（未放松断言）

- `app/tests/test_windows_projection_typed_view.py`、`test_windows_myactions_typed_view.py`、`test_windows_rebuild_typed_view.py`：新增 `_resw` / `_zh_copy(*sources)`（ET 解析 zh-CN resw，按各源码实际引用的 key 取值）；旧中文锚点 surface 改为源码 + zh resw 值；ASCII 锚点仍查源码。
- 每个 typed view 文件各新增 `*_localized_copy_keys_are_bilingual_and_routed`：key 数下限 24 / 23 / 32；zh/en 双存在非空、zh≠en、en 无 CJK、占位符编号一致；整组资源路由断言；页面 + Domain 源码零 CJK 字面量、Domain 目录 glob 零 CJK；旧中文不再在源码。
- Rebuild 的 `test_rebuild_page_keeps_handlers_controls_and_v6_39_anchors`：`NF-RB-001/021/022/025` 锚点改为在 page 源码 + zh resw 副本中断言（错误码仍在 zh/en 资源值中）；MyActions 的 payload 黑盒锚点测试改查 `payloads_src + _zh_copy(payloads_src)`。
- `app/tests/test_windows_ux_i18n.py`：`MIGRATED` 追加 `ProjectionPage.xaml.cs`、`MyActionsPage.xaml.cs`、`RebuildPage.xaml.cs`；文件尾追加 `test_migrated_projection_myactions_rebuild_copy_routes_through_ux_text`（路由 + 零 CJK + 三 Domain 目录零 CJK）。
- Core tests：`app/windows/tests/NFStudio.App.Core.Tests/ProjectionViewTests.cs`、`MyActionsViewTests.cs`、`RebuildViewTests.cs` 的 `Run` 首行加 `CoreUxTextTestCatalog.InstallZh();`；原中文逐字期望值全部保留，经真实 zh-CN resw lookup 校验（exact equality 证明输出逐字等于旧文案）。
- 未删除/弱化既有断言；新增的是双语非空/无 CJK/翻译差异/占位符一致/资源路由/零 CJK 门。

## 验证证据（本机 2026-12-26，最终工作区本任务文件 + 并发 h2 改动）

| 检查 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_i18n_lint.py --check`（本任务三页完成后、h2 页面改动落盘前） | `{"ok": true, "xaml_untagged": 0, "cjk_code_literals": 304, "baseline_cjk_code_literals": 369}`，exit 0。本任务三页贡献 −65（22+22+21），Domain 28 条不在 lint 计数内。基线文件未改（仍 369）。 |
| lint 收尾快照（h2 并发页面已落盘） | `{"ok": true, "xaml_untagged": 0, "cjk_code_literals": 242, "baseline_cjk_code_literals": 369}`，exit 0；242 中 h2 再降 62，非本任务贡献。 |
| MSBuild `app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal -clp:Summary` | **exit 0，0 个警告 / 0 个错误**（CoreClient → App.Core → App；24.68s）。 |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0 / PASS**；末行 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`。含三域经 zh-CN resw 的旧文案逐字断言。 |
| `python -m pytest app/tests/test_windows_projection_typed_view.py app/tests/test_windows_myactions_typed_view.py app/tests/test_windows_rebuild_typed_view.py -q` | **23 passed** in 0.91s。 |
| `python -m pytest app/tests/test_windows_ux_i18n.py -q`（本任务共享文件改动完成后） | **18 passed** in 0.71s（此时 h2 的 3 页 MIGRATED 条目 / 自己的测试函数尚未写入）。 |
| `python -m pytest app/tests/test_v6_30_e2e.py app/tests/test_v6_39_e2e.py app/tests/test_v6_60_e2e.py -q` | **39 passed** in 42.15s（含 Projection/MyActions/Rebuild 相关 v6 静态锚点与 e2e）。迁移前基线首轮 v6_30 perf 用例 `p95=0.2151s > 0.2s` 一次波动失败，迁移后复跑全过。 |
| `python -m pytest app/tests/test_v6_19_contract.py app/tests/test_v6_37_e2e.py app/tests/test_v6_31_e2e.py app/tests/test_v6_44_e2e.py app/tests/test_v6_62_e2e.py -q` | **58 passed** in 40.89s。 |
| `python -m pytest app/tests/test_windows_v6_pages.py app/tests/test_windows_v6_page_behaviors.py app/tests/test_windows_quality_ratchet.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_xaml_wellformed.py app/tests/test_windows_a04_block_split.py app/tests/test_windows_ux_a11y.py app/tests/test_windows_ux_states.py app/tests/test_windows_ux_undo.py -q` | **63 passed** in 8.92s。 |
| `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`，exit 0。 |
| `python -m pytest app/tests/test_text_hygiene.py -q` | **3420 passed** in 4.85s（UTF-8 无 BOM、LF）。 |
| `python -m pytest app/tests -k "typed_view or ux or i18n" -q`（本任务文件全部通过后的快照） | **568 passed, 6 failed, 8864 deselected**（14.15s）。6 个失败均在 h2 当轮正在改的 `test_windows_length_typed_view.py`（2）、`test_windows_mapping_typed_view.py`（2）、`test_windows_workspacebundle_typed_view.py`（2），是本任务未触及的文件；本任务三页及其它已迁移页全部通过。收尾时 h2 仍在运行，未代改其测试。 |
| resw 回读校验 | 本任务 79 key zh/en `bad 0`；收尾各 4076 条、UxCode 2090、key 集合相等、CRLF 0、无 BOM、末尾 `</root>\n`。 |
| `git diff --check` | 无输出（exit 0）。 |

## 遗留 / 设计偏差

- 未做真实 WinUI 运行态验证：未启动应用逐页点击、未切 en-US 实机走查/截图、未跑读屏器；证据为静态门 + MSBuild + Core 单测 + 相关 v6 e2e + Windows 静态/质量门。英文为手写译文，未经母语人工审校。
- 未跑 `app/tests` 全量，也未跑全部 v6 e2e；仅跑与本任务三页相关的 v6 30/39/60/19/37/31/44/62 与既有 Windows 静态/质量/可访问性/状态门。
- lint baseline 文件仍为 369（未 `--write`）；本任务交付时实测 304（−65），收尾并发快照 242。基线最终值留给 lead 统一更新。
- 并发：工作区含 `i02-i18n-h2` 的 Length / Mapping / WorkspaceBundle 页面、Domain Text/Payloads/VM、测试、Core tests 及共享 resw key（非本人改动）；截至收尾 h2 仍在运行且其 typed view 测试尚未全部跟着更新，故全量 `-k "typed_view or ux or i18n"` 快照有上述 6 个 h2 名下失败，不能算全绿。开始时已有的 `app/results/GATES.json`、`app/results/SELF_AUDIT.json` 修改及 untracked `.ptc-tmp/`、`.ptc-scan-tmp.py`、`SUBAGENT-A05-REPORT.md`、`ux-p2-share-out/` 未触碰。未 commit。
- 设计偏差：`MyActionsPayloads.cs` 静态错误用 `Get`（不用 `Format`）以避免解释 `{name,...}` / `{参数名: 值}` / `{"topic":"hello"}` 的字面量花括号；`RebuildText.cs` 的 equal 注记资源值带真实前导换行；测试 `_zh_copy` 把 resw 换行还原为旧 C# 字面量的 `\\n`，旧源码锚点因此仍逐字命中；`test_windows_ux_i18n.py` 为共享文件，本任务只在锁内追加自己的内容，未改 h2 的条目。

## 本轮触及文件

- 页面（改）：`app/windows/src/NFStudio.App/Pages/ProjectionPage.xaml.cs`、`MyActionsPage.xaml.cs`、`RebuildPage.xaml.cs`。
- Domain（改）：`app/windows/src/NFStudio.App.Core/Domain/Projection/ProjectionText.cs`、`Domain/MyActions/MyActionsPayloads.cs`、`Domain/Rebuild/RebuildText.cs`。
- 共享 resw（改）：`app/windows/src/NFStudio.App/Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw`（本任务各 +79 key；文件同时含 h2 追加）。
- 测试（改）：`app/tests/test_windows_projection_typed_view.py`、`test_windows_myactions_typed_view.py`、`test_windows_rebuild_typed_view.py`、`test_windows_ux_i18n.py`；`app/windows/tests/NFStudio.App.Core.Tests/ProjectionViewTests.cs`、`MyActionsViewTests.cs`、`RebuildViewTests.cs`（仅各 +1 行 `InstallZh()`）。
- 新：本报告。临时键表/编辑脚本/验证日志：`.ptc-tmp/i02_h1_*`、`.ptc-tmp/i02_h1_*.log`（未跟踪，不入库）。
