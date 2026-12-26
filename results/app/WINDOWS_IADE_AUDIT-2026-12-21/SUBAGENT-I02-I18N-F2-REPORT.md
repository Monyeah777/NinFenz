# SUBAGENT I-02 I18N-F2 报告 · AssemblyView / Variables / Card 三页及对应 Domain 文案迁入 resw

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：`Pages/AssemblyViewPage.xaml.cs`、`Pages/VariablesPage.xaml.cs`、`Pages/CardPage.xaml.cs`；对应 `Domain/Variables/VariablesText.cs`（VariablesPageText）、`Domain/Card/CardPageText.cs`；`Domain/AssemblyView` 无 CJK UI 字面量（本轮复核并锁零）。
- 未 commit；未改 `scripts/windows_i18n_lint.py`、lint baseline 文件（仍 691，未 `--write`）、`GATES.json`、`SELF_AUDIT.json`、`conftest.py`；未改 XAML。
- 并发：`i02-i18n-f1` 同时在迁 SlotTasks / Provider / Constraint 与共享 resw / `test_windows_ux_i18n.py`；按双方约定只追加自己的 key 和测试块，baseline 最终更新留给 lead/f1。

## 做了什么

### 1) 三页 code-behind 全量资源化

| 文件 | 迁移前 CJK 字面量 | 迁移后 | 新增 key |
|---|---:|---:|---:|
| `Pages/AssemblyViewPage.xaml.cs` | 28 | 0 | 17 |
| `Pages/VariablesPage.xaml.cs` | 27 | 0 | 14 |
| `Pages/CardPage.xaml.cs` | 27 | 0 | 20 |

- 沿用既有 `UxText.Get`（静态整句）/ `UxText.Format`（带 `{0}` 占位符的整句模板）模式；含变量的原拼接句改为整句模板，参数个数/顺序与原拼接逐项对齐；纯 ASCII 拼接片（字段名、分隔符、`digest=`、`eligible`/`disabled`、`task_id=` 等）继续留在代码拼接，不新增 zh==en 的资源。
- `VariablesPage` 的 RootTextFormat 内含字面花括号路径 `root/runtime-variables/{{active,declaration,<rv_id>}}.json`：按 .NET `string.Format` 规则在模板里双写 `{`/`}`，填充后输出旧文案的单花括号原样；测试 `_zh_copy` 把 `{{`/`}}` 还原为字面花括号以继续锚旧中文。
- `VariablesPage` 摘要注释 `NF-VAR-005/006` 改为 `NF-VAR-005、NF-VAR-006`，保留 v6_44 对 `NF-VAR-006` 的静态锚点（仅注释，无行为改动）。
- 未新增接口/行为；页面仍调同一 AssemblyViewService / VariablesService / CardService 方法与入参次序。
- 新 key 总数：17 + 14 + 20 = 51 个页面 key，全部直接以 `UxText.Get/Format("UxCode_…")` 字面量引用。

### 2) 对应 Domain UI 文案

- `Domain/Variables/VariablesText.cs`（`VariablesPageText`）：39 个 CJK 字面量 token → 0；新增 23 个 `UxCode_Variables_*` key。Manifest 头、未声明 used_by 提示、UsedBy 行、Digest、ResolveStatus、Listing 头、Usage 头与 3 个状态、空位置提示、Audit 头/匹配/issue/未检查提示、Receipt 及 unchanged 后缀均改 `CoreUxText.Format/Get`；纯 ASCII 的 summary/snapshot/run/invalid 行继续代码拼接。
- `Domain/Card/CardPageText.cs`：10 个 CJK 字面量 token → 0；新增 8 个 `UxCode_Card_Domain*` key（ListStatus / RuleStatus / IssuesText / LoadedStatus 两分支 / DiffLines 的 [UNCHANGED] 行 / DiffStatus / WriteStatus already 后缀）；DeckLine、CardTag、CardLine、DeckDigestLine、CardDetail、Diff 的 [ADDED]/[REMOVED]/[CHANGED] 行等纯 ASCII 片段保留。
- `Domain/AssemblyView`：4 个 .cs 的 CJK 字符串字面量为 0（中文只在注释），本轮未改源码，测试锁零。
- 服务/CLI 级中文消息（AssemblyViewService、VariablesService、CardService 等）不在 `Domain/` 也不在本轮 lint 计数内，未动。

### 3) resw 双语同步（本任务 +82 key）

- 向 `Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw` 各追加 82 个 `UxCode_*` key：AssemblyView 17 + Variables 页面 14 + Variables Domain 23 + Card 页面 20 + Card Domain 8。
- 合并时读取当前磁盘（当时 zh/en 各 3518 条 `<data>`、`UxCode_` 1532 个，含并发 E2 结果），本任务后各 3600 条 / `UxCode_` 1614；收尾时点含并发 f1 的 +88 key 为各 3688 条 / `UxCode_` 1702，zh/en key 集合相等。
- 追加方式：只在 `<root>` 前追加自己的 `<data name=… xml:space="preserve"><value>…</value></data>` 行，不重写既有条目；用临时锁串行化、临时文件 `os.replace`、写后回读，并在并发覆盖时重试补齐。
- 回读校验：本任务 82 key 在 zh/en 均存在、非空、zh≠en、en 无 CJK、占位符集合 zh/en 一致；收尾 verify 为 missing 0 / bad 0；XML 解析通过，zh/en 各 3688 条且 key 集合相等。
- zh-CN 值逐字来自旧字面量（全角标点、` · `、`→`、`↳`、换行、`<root>`/`<rv_id>` 等；resw 内按 XML 规则转义 `<`/`>`）；en-US 为手写英文、无 CJK。

### 4) 测试锚点改读 zh resw（未放松行为断言）

- `app/tests/test_windows_assemblyview_typed_view.py`：新增 `_resw` / `_zh_copy`；旧中文锚点改从页面实际引用的 zh-CN resw 值读回；原节点 AutomationName 拼接锚点改为模板文案锚点，并新增各 UxText 路由断言；新增双语/路由/页面零 CJK 与 AssemblyView Domain 零 CJK 测试。
- `app/tests/test_windows_variables_typed_view.py`：新增 `_resw` / `_zh_copy`；`VariablesText` 与页面旧文案锚点改为源码 + 实际引用 key 的 zh-CN 值（模板花括号还原）；新增双语/路由/页面与 Domain 零 CJK 测试。
- `app/tests/test_windows_card_typed_view.py`：新增 `_resw` / `_zh_copy`；`CardPageText` 与页面旧文案锚点改读 zh resw；V6 契约 token 循环改用 page+text+zh 资源 surface（V6-30/V6-26 已随 RootText 迁入 resw）；新增双语/路由/页面与 Domain 零 CJK 测试。
- `app/tests/test_windows_ux_i18n.py`：`MIGRATED` 追加三页（锚点行内插入，未重写他人条目）；文件尾追加 `test_migrated_assemblyview_variables_card_copy_routes_through_ux_text`（路由、零 CJK、旧中文不在源码）。
- `app/windows/tests/NFStudio.App.Core.Tests/CardViewTests.cs`、`VariablesViewTests.cs`：`Run` 首行加 `CoreUxTextTestCatalog.InstallZh();`；原中文逐字期望值不改，经真实 zh-CN resw lookup 校验（exact equality 断言验证 CoreUxText 输出与旧文案逐字一致）。`AssemblyViewViewTests.cs` 不涉 Domain CJK，未改。
- 未重命名/删除/放松既有断言；旧中文锚点仍全部存在（现同时从 zh-CN resw 读回）；新增双语非空/无 CJK/翻译差异检查。

## 验证证据（本机 2026-12-26，最终合并工作区；含并发 f1 改动）

| 检查 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_i18n_lint.py --check` | `{"ok": true, "xaml_untagged": 0, "cjk_code_literals": 512, "baseline_cjk_code_literals": 691}`，exit 0。基线文件未改（仍 691）；开始时 691，本任务三页贡献 −82（仅本任务 → 609），收尾含并发 f1 的 SlotTasks/Provider/Constraint 97 条 → **512**。 |
| VS 2022 Community `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal -clp:Summary` | **exit 0，0 个警告 / 0 个错误**（NFStudio.CoreClient → NFStudio.App.Core → NFStudio.App 生成；1.95s）。 |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0 / PASS**（末行 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`；含 CardViewTests / VariablesViewTests 经 zh-CN resw 的旧文案逐字断言）。 |
| `python -m pytest app/tests -k "typed_view or ux or i18n" -q` | **562 passed, 8864 deselected**（11.78s）。 |
| `python -m pytest app/tests/test_v6_31_e2e.py app/tests/test_v6_44_e2e.py app/tests/test_v6_62_e2e.py -q` | **37 passed**（35.58s）。 |
| `python -m pytest test_windows_v6_pages.py test_windows_v6_page_behaviors.py test_windows_quality_ratchet.py test_windows_internal_quality_ratchet.py test_windows_xaml_wellformed.py -q` | **29 passed**（5.91s）。 |
| `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`。 |
| resw 回读校验（合并脚本 verify） | zh/en 各 **3688** 条 `<data>`；key 集合相等；`UxCode_` **1702**；本任务 82 key missing 0 / bad 0（zh/en 值逐字等于同一表）。 |
| `git diff --check` | 无输出（exit 0）。 |

## 遗留 / 设计偏差

- 未做真实 WinUI 运行态验证：未启动应用逐页点击、未切 en-US 实机走查/截图、未跑读屏器；证据为静态门 + MSBuild + Core 单测 + 相关 v6 e2e。英文为手写译文，未经母语人工审校。
- 未跑 `app/tests` 全量，也未跑全部 v6 e2e（仅与本任务三页相关的 V6-31 / V6-44 / V6-62 与既有 Windows 静态/质量/页面门）。
- lint baseline 文件仍为 691（未 `--write`）；当前实测 512 < 691。按与 f1 的约定由 lead/f1 统一更新最终 baseline。
- 工作区含并发 `i02-i18n-f1` 的 SlotTasks/Provider/Constraint 页面、其 Domain Text、测试及 resw key（非本人改动），以及开始时已有的 `app/results/GATES.json`、`app/results/SELF_AUDIT.json` 修改与 untracked 文件；本轮未触碰这些非共享改动，未 commit。共享 resw 与 `test_windows_ux_i18n.py` 的并发改动均已合并并回读验证（本任务 82 key 全部在位）。
- 设计偏差：无接口/行为改动；占位符用整句模板（参数字典序与 zh 一致，英文可自然换语序）；原纯 ASCII 拼接片保留；`VariablesPage` 只改了一条摘要注释的代码列举格式；Variables RootText 的资源模板按 `string.Format` 双写花括号。

## 本轮触及文件

- 改：`app/windows/src/NFStudio.App/Pages/AssemblyViewPage.xaml.cs`、`VariablesPage.xaml.cs`、`CardPage.xaml.cs`；`app/windows/src/NFStudio.App.Core/Domain/Variables/VariablesText.cs`、`Domain/Card/CardPageText.cs`；`Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw`（共享，本任务各 +82 key）。
- 改测试：`app/tests/test_windows_assemblyview_typed_view.py`、`test_windows_variables_typed_view.py`、`test_windows_card_typed_view.py`、`test_windows_ux_i18n.py`；`app/windows/tests/NFStudio.App.Core.Tests/CardViewTests.cs`、`VariablesViewTests.cs`。
- 新：本报告。临时校验/迁移脚本：`.ptc-tmp/i02_f2_*`（未跟踪，不纳入交付）。
