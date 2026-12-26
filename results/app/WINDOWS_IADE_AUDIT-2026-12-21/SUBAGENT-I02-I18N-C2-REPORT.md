# SUBAGENT I-02 I18N-C2 报告 · Number / TaskCenter 页面及 Number Domain 文案迁入 resw

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：`Pages/NumberPage.xaml.cs`、`Pages/TaskCenterPage.xaml.cs`、`Domain/Number/*` 的 UI 文案与相关 resw key（`Domain/TaskCenter/*` 0 个 UI 字面量，未改）。
- 未 commit；未改 i18n lint 阈值/基线文件（仍 1268，未跑 `--write`）；未改 GATES/SELF_AUDIT/conftest。

## 做了什么

### 1) 两个页面 code-behind 全量资源化

| 页面 | 迁移前 CJK 字面量 | 迁移后 | 新增 key |
|---|---:|---:|---:|
| `NumberPage.xaml.cs` | 46 | 0 | `UxCode_Number_*`（页面 36 个） |
| `TaskCenterPage.xaml.cs` | 45 | 0 | `UxCode_TaskCenter_*`（35 个） |

- 沿用 `UxText.Get` / `UxText.Format` 模式：静态整句用 `Get`，插值句用带 `{0}`…占位符的整模板（如 `UxCode_Number_RootTextFormat`、`UxCode_Number_EvalSuccessStatusFormat`、`UxCode_TaskCenter_TaskStatusFormat`、`UxCode_TaskCenter_RootTextFormat`）。
- `zh-CN` 值由旧字面量逐字得到（空格/中点/全半角/代码路径原样）；`en-US` 为手写英文。`NumberPage` 4 处 `{{num:<id>}}` 模板用 `Format` 时按 `string.Format` 规则双写大括号（`{{{{num:{0}}}}}`），`Get` 的静态默认模板保持原样 `{{num:}}`。
- `TaskCenterPage` 额外迁走仅含全角标点的片段（`：`、`，already=`、`）`、` · fix：` 等）为模板/独立 key（如 `StatusPrefixSeparator`、`IssueColonSeparator`、`IssueFixLabel`），避免英文界面残留全角标点；英文对应改为半角 `: `。`NumberPage` 无此类残留。

### 2) Domain/Number 的 typed UI 文案走 CoreUxText（19 个字面量 → 0）

- `NumberFormula.cs`（10）：builder 报错（未知 op、缺 column、ratio/growth/yoy、where 非法 JSON）→ `CoreUxText.Format/Get("UxCode_Number_Formula*Format")`；`第二 where` 标签 → `UxCode_Number_FormulaWhereSecondLabel`。
- `NumberText.cs`（8）：`IssueLine` / `ValidateErrorText` / `TraceText` 标题 / `RecomputeText` / `RenderText` 标题与三格式说明 / `QuantityParseText` 中「与预览同值…」标签 → `CoreUxText.Get/Format`。
- `NumberPageViewModel.cs`（1）：渲染标题 `NF 可复算数字` → `UxCode_Number_RenderTitle`。
- `Domain/TaskCenter/*` 仅注释含中文、无 UI 字面量，实际 0 处需改；`Domain/Number/NumberViews.cs`、`NumberViewParser.cs` 同样 0 处。
- resw 中的 `where ... 如 {"region":"east"}` 经 `CoreUxText.Format`，源值写为 `{{"region":"east"}}`，输出与旧文案逐字一致。

### 3) resw 双语同步

- 向 `Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw` 各追加 **87** 个 key：`UxCode_Number_*` 52 个 + `UxCode_TaskCenter_*` 35 个。
- 写前重读磁盘（c1 已先写入 105 个 key，总数 3015），无 key 冲突；`os.replace` 原子落盘；XML 解析回读校验值精确相等。
- 落盘后 zh / en 各 **3102** 个 `<data>`，key 集合相等；`UxCode_` 共 1116 个，全部被代码 `UxText/CoreUxText.Get|Format` 引用（`test_windows_ux_i18n.py` 通过）。

### 4) 测试锚点改读 zh resw（未放松行为断言）

- `app/tests/test_windows_ux_i18n.py`：`MIGRATED` 追加 `NumberPage.xaml.cs`、`TaskCenterPage.xaml.cs`；末尾追加 `test_migrated_number_and_taskcenter_copy_routes_through_ux_text`（UxText 页面路由 + CoreUxText Number domain 路由 + 旧中文不再留在源码）。
- `app/tests/test_windows_number_typed_view.py`：新增 `_zh_copy(page)`，只读该页实际引用 key 的 zh-CN resw 值；旧中文锚点改为「源码/ XAML / zh 资源值」三处查；新增 `test_number_localized_copy_keys_are_bilingual_and_routed`（key 双语非空/en 无 CJK/zh≠en、数量下限、页面与 Domain 路由）。控件/事件/JSON 禁止/服务调用断言仍在原源码上。
- `app/tests/test_windows_taskcenter_typed_view.py`：同法合并 zh 资源值；把 `unavailable`（8 处）、4 个失败分支 gates、`AutomationProperties.SetName` 两处锚点更新为新代码字面量（断言仍是精确相等）；新增 `test_taskcenter_localized_copy_keys_are_bilingual_and_routed`。
- `app/windows/tests/NFStudio.App.Core.Tests/NumberViewTests.cs`：`Run` 首行加 `CoreUxTextTestCatalog.InstallZh()`，原中文逐字断言改由真实 zh-CN resw lookup 通过；未改任何期望值。

## 验证证据（本机 2026-12-26）

| 检查 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_i18n_lint.py --check` | `ok:true, xaml_untagged:0, cjk_code_literals:1127, baseline_cjk_code_literals:1268`，exit 0。基线未动；较基线实际下降 141（其中本任务页面 91；其余为并发 c1） |
| VS MSBuild `NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64` | **exit 0，0 个警告 / 0 个错误**；`NFStudio.CoreClient` / `NFStudio.App.Core` / `NFStudio.App` 均生成 |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0 / PASS**（含 NumberViewTests 经真实 zh-CN resw 的旧文案断言） |
| pytest：i18n_lint / i18n_resources / ux_i18n / windows_number_typed_view / windows_taskcenter_typed_view | **34 passed** |
| pytest：`test_v6_23_contract.py` + `test_v6_27_contract.py` | **14 passed** |
| pytest：全部 `test_windows_ux_*.py` + `test_windows_v6_pages.py` + `test_windows_v6_page_behaviors.py` + `*xaml*` + `*quality_ratchet*` | **133 passed**；`windows_internal_quality_ratchet.py --check` → `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)` |
| pytest：`test_v6_58_e2e.py` | **12 passed, 2 failed**：两失败均在 `scripts/nf_surface_matrix.py --check` 的 digest/行不一致（`repro-export`、`repro-rebuild`、`repro-verify`、`run-lock-*`），与本轮改动文件/ops 无关（本轮未改生成器与这些 op；见「遗留」） |

补充：首次用 `dotnet msbuild`（SDK 9.0.321）构建时因该 SDK 缺 `Microsoft.Build.Packaging.Pri.Tasks.dll` 报 MSB4062（环境缺 VS 打包任务），改用本机 VS 2022 Community 的 `MSBuild.exe` 后 exit 0 / 0 errors；不是源码错误。

## 遗留 / 设计偏差

- 未做真实 WinUI 运行态验证：未启动应用逐页点击、未切 en-US 实机走查、未跑读屏器/截图；证据为静态门 + MSBuild + Core 单测。英文译文为手写，未经母语人工审校。
- `test_v6_58_e2e.py` 的 2 个失败是既有 `nf_surface_matrix.py --check` 漂移（`repro-*` / `run-lock-*` op 行与 digest 不一致）。本轮没有改这些生成物/源；没有证据表明由本轮引起，但未在变更前单独取基线，故如实登记为未解决的红项，需由该面负责人重算/批准 surface matrix。其余 12 项 e2e 通过。
- 未跑 `app/tests` 全量；按相关面定向验证（见上表）。i18n lint 基线文件仍 1268（未 `--write`，留 lead 决定是否随最终统一轮再更新）。
- 设计偏差：无接口/行为改动；`CoreUxText` 路由使 Domain/Number 旧中文断言在未安装 lookup 时返回 key（Core 测试已按既有 `CoreUxTextTestCatalog.InstallZh()` 模式安装真实 zh-CN resw）。新增的 `StatusPrefixSeparator` / `IssueColonSeparator` 两 key 同为 `：`（各自 `en`: `: `），仅为消除英文界面全角标点。
- 工作区已有他人/并发改动（c1 的 Workbench/Consistency 相关文件与报告，以及开始前已存在的 `app/results/GATES.json`、`SELF_AUDIT.json` 修改）；本轮未触碰它们，也未 commit。

## 本轮触及文件

- 改：`app/windows/src/NFStudio.App/Pages/NumberPage.xaml.cs`、`Pages/TaskCenterPage.xaml.cs`；`NFStudio.App.Core/Domain/Number/NumberFormula.cs`、`NumberText.cs`、`NumberPageViewModel.cs`；`Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw`（本任务各 +87 key）。
- 改测试：`app/tests/test_windows_ux_i18n.py`、`test_windows_number_typed_view.py`、`test_windows_taskcenter_typed_view.py`；`app/windows/tests/NFStudio.App.Core.Tests/NumberViewTests.cs`。
- 新：本报告。