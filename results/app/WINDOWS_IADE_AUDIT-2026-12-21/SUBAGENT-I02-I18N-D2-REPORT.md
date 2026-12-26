# SUBAGENT I-02 I18N-D2 报告 · Recording / Impact / Regression 页面及 Domain 文案迁入 resw

- Timeline：`tree=tree-8e24d54d8f5d9ac3` / `task=i-02`
- 范围：`Pages/RecordingPage.xaml.cs`、`Pages/ImpactPage.xaml.cs`、`Pages/RegressionPage.xaml.cs` + `Pages/RegressionPage.States.cs`（同页小字面量），以及 `Domain/Recording/RecordingText.cs`、`Domain/Impact/ImpactText.cs`。
- 未 commit；未改 i18n lint 阈值/基线（仍 1127，未跑 `--write`）；未改 GATES/SELF_AUDIT/conftest、未改 XAML。

## 做了什么

### 1) 三个页面 + States 的 code-behind 全量资源化

| 文件 | 迁移前 CJK 字面量 | 迁移后 | 新增 key |
|---|---:|---:|---:|
| `Pages/RecordingPage.xaml.cs` | 42 | 0 | `UxCode_Recording_*` 29 个 |
| `Pages/ImpactPage.xaml.cs` | 42 | 0 | `UxCode_Impact_*` 30 个 |
| `Pages/RegressionPage.xaml.cs` | 39 | 0 | `UxCode_Regression_*` 35 个 |
| `Pages/RegressionPage.States.cs` | 2 | 0 | 复用 `UxCode_Regression_ServiceNotReadyFormat` / `TryAgainLater` 2 个（与页面合计 37） |

- 沿用既有 `UxText.Get` / `UxText.Format` 模式：整句静态文案用 `Get`，含变量的句子用带 `{0}`… 占位符的整模板用 `Format`（避免英文语序拼接问题）；`Format` 的参数个数/顺序按原拼接逐项对齐。
- 页面范围里的重复短句合并到同一 key（如 `UxCode_Recording_StartRecordingFirst` 复用于 stop/cancel/check/recompile/replay/save 的「先开始录制」），不新增未引用 key。
- `RegressionPage.States.cs` 原本还有 2 条 CJK 字面量（`样例回归服务未就绪：`、`请稍后重试`），一并迁走（该 partial 文件名不匹配 lint 的 `*.xaml.cs` glob，故不影响计数，但避免页面残留硬编码中文）。

### 2) Domain UI 文案走 CoreUxText

- `Domain/Recording/RecordingText.cs`：19 条 CJK 字面量 → 0；14 个 `UxCode_Recording_*` key（`StepLine` / `Banner` / `StepStatus` / `StepDetail` / `ReplayStatus` / `ReplayFailure` / `CheckIssues` / `RedactionsSuffix` / `SaveStatus`）。
- `Domain/Impact/ImpactText.cs`：26 条 CJK 字面量 → 0；21 个 `UxCode_Impact_*` key（`NoAffected` / `RebuildPlanEmpty` / `Summary` / `RebuildPlan` / `PreviewStatus` / `Detail` / `SourceDetail` / `SourceStatus` / `ShownStatus` / `ApplyResult` / `ApplyStatus` / `Verify` / `VerifyStatus` / `ReportList` / `ListStatus` / `SaveResult` / `SaveStatus`）。
- `Domain/Regression/*` 本身没有 UI 文案 CJK 字面量（仅注释），未改；其回归文案全部在页面侧。
- `ImpactText.NoAffected` / `RebuildPlanEmpty` 由 `const string` 改为 `static string =>` 属性（运行时 `CoreUxText.Get`），调用点与 Core 测试的 `ImpactText.NoAffected` 读取写法均保持可用。
- 模板中无花括号冲突；`UxCode_Impact_RebuildPlanHeaderFormat` 的 zh 值在 resw 中保留真实换行（旧代码是 `\n`）；`UxCode_Recording_RedactionsSuffixPrefix` 保留前导换行。

### 3) resw 双语同步（131 key）

- 向 `Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw` 各追加 **131** 个 key：Recording 43（页面 29 + Domain 14）、Impact 51（页面 30 + Domain 21）、Regression 37（页面 35 + States 2，含与页面复用 2 个）。
- 落盘时重读磁盘：当时两文件各 3195 条 data（已含并发 d1 新增的 93 key），追加后各 **3326** 条；追加前解析校验无 key 冲突，写入用临时文件 `os.replace` 原子替换；回读 XML 校验全部 131 key 的 zh/en 值与表逐字相等。
- 全部新 key 在 zh/en 同时存在、非空、zh≠en、en 无 CJK 字符；zh 值由旧字面量逐字得到（含空格/全角符号/中点/箭头/换行），en 为手写英文；占位符 `{N}` 集合 zh/en 一致。
- 落盘后 zh/en 各 **3326** 个 `<data>`，key 集合相等；`UxCode_` 共 **1340** 个，全部被代码 `UxText/CoreUxText.Get|Format` 引用（`test_windows_ux_i18n.py` 通过，无多余/缺失）。

### 4) 测试锚点改读 zh resw（未放松行为断言）

- `app/tests/test_windows_ux_i18n.py`：`MIGRATED` 追加四个文件；末尾追加 `test_migrated_recording_impact_regression_copy_routes_through_ux_text`（UxText 页面路由 + CoreUxText Domain 路由 + 旧中文不再留在源码字面量）。
- `app/tests/test_windows_recording_typed_view.py`：新增 `_resw`/`_zh_copy`（只读该页+Domain 实际引用 key 的 zh-CN 值，缺 key 即断言）；旧中文锚点改「源码或 zh 资源值」查；新增 `test_recording_localized_copy_keys_are_bilingual_and_routed`。
- `app/tests/test_windows_impact_typed_view.py`：同法合并 ImpactPage + ImpactText 的 zh 资源值；把一条 `r"...\n"` 旧锚点改为真实换行以对齐 resw 值；新增 `test_impact_localized_copy_keys_are_bilingual_and_routed`。
- `app/tests/test_windows_regression_typed_view.py`：同法合并 RegressionPage + States 的 zh 资源值；新增 `test_regression_localized_copy_keys_are_bilingual_and_routed`。
- `app/windows/tests/NFStudio.App.Core.Tests/RecordingViewTests.cs`、`ImpactViewTests.cs`：`Run` 首行加 `CoreUxTextTestCatalog.InstallZh()`，原中文逐字期望值不改，改由真实 zh-CN resw lookup 通过；已有大量 exact `==` 断言直接校验 CoreUxText 输出与旧文案逐字一致。

## 验证证据（本机 2026-12-26）

| 检查 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_i18n_lint.py --check` | `ok:true, xaml_untagged:0, cjk_code_literals:872, baseline_cjk_code_literals:1127`，exit 0。基线未动；较基线实际下降 255（其中本任务三页 42+42+39=123，其余 132 为并发 d1 的三页贡献） |
| VS 2022 Community `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal -clp:Summary` | **exit 0，0 个警告 / 0 个错误**；生成 `NFStudio.CoreClient` / `NFStudio.App.Core` / `NFStudio.App` |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests -c Release --nologo` | **exit 0 / PASS**（含 RecordingViewTests、ImpactViewTests 经真实 zh-CN resw 的旧文案逐字断言） |
| pytest：i18n_lint / i18n_resources / ux_i18n / windows_recording_typed_view / windows_impact_typed_view / windows_regression_typed_view | **45 passed** |
| pytest：全部 `test_windows_ux_*.py`（13 文件） | **95 passed** |
| pytest：`test_windows_v6_pages.py` + `test_windows_v6_page_behaviors.py` + `test_windows_xaml_wellformed.py` + `test_windows_internal_quality_ratchet.py` + `test_windows_quality_ratchet.py` | **29 passed** |
| `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` | `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)` |
| pytest：`test_v6_recording_contract.py` + `test_recording_cli.py` + `test_v6_19_contract.py` + `test_v6_19_e2e.py` + `test_v6_40_e2e.py` + `test_v6_42_e2e.py` | **64 passed, 1 failed**：唯一失败为 `test_v6_19_e2e.py::test_s5_perf_1000_objects_5000_edges_p95_and_stable_order` 的耗时预算（p95 323.3ms > 300ms，基准路径为 reference-impact，本轮未改该路径）；单独重跑该用例 **1 passed in 6.88s**，判定为并发负载下的计时抖动（如实登记） |

补充：首次 `dotnet run` 时并发会话正运行同名 Core 测试 exe，曾报 MSB3027/MSB3021 文件被占用；待其退出后重跑同一命令 exit 0 / PASS（非源码错误，未改任何源码来绕过）。

## 遗留 / 设计偏差

- 未做真实 WinUI 运行态验证：未启动应用逐页点击、未切 en-US 实机走查、未跑读屏器或截图；证据为静态门 + MSBuild + Core 单测。英文译文为手写，未经母语人工审校。
- 未跑 `app/tests` 全量；按相关面定向验证（见上表）。
- i18n lint 基线文件仍为 1127（未 `--write`，遵循「不得调松」；当前实测 872 ≤ 1127 通过）。是否在最终统一轮更新基线由 lead 决定。
- v6-19 性能用例在组合跑时一度超预算（323.3ms/300ms），孤立重跑通过；登记为环境负载敏感项，未修改任何预算/断言。
- 工作区存在并发 d1 的改动（ReadingSet/PackageSource/OfflineTaskPackage 页面、对应 typed-view 测试、test_v6_20_contract.py 及 resw 其 93 key）以及开始前已有的 GATES/SELF_AUDIT 修改；本轮未触碰、未 commit。最终全局 lint 872 含 d1 的 132 条贡献；本任务三页贡献 123。
- 设计偏差：无接口/行为改动；`ImpactText` 两个常量改属性以做 resw lookup。页面里部分短的前后缀/分隔符（如 `UxCode_Impact_DetailPrefix`、`UxCode_Impact_SourceStatusPrefix`、`UxCode_Recording_ReplayStatusPrefix`）仍是独立 key（英文带必要的尾随空格），结构化 ASCII 字段（`form=`/`kind=`/`path=`/`digest=` 等）保持代码拼接。
- 临时校验/迁移脚本放在未跟踪的 `.ptc-tmp/i02_d2_*`，未纳入交付。

## 本轮触及文件

- 改：`app/windows/src/NFStudio.App/Pages/RecordingPage.xaml.cs`、`ImpactPage.xaml.cs`、`RegressionPage.xaml.cs`、`RegressionPage.States.cs`；`app/windows/src/NFStudio.App.Core/Domain/Recording/RecordingText.cs`、`Domain/Impact/ImpactText.cs`；`app/windows/src/NFStudio.App/Strings/zh-CN/Resources.resw`、`Strings/en-US/Resources.resw`（本任务各 +131 key）。
- 改测试：`app/tests/test_windows_ux_i18n.py`、`test_windows_recording_typed_view.py`、`test_windows_impact_typed_view.py`、`test_windows_regression_typed_view.py`；`app/windows/tests/NFStudio.App.Core.Tests/RecordingViewTests.cs`、`ImpactViewTests.cs`。
- 新：本报告。
