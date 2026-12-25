# SUBAGENT A-04 blocks-3 报告：MainWindow.BeginStartupAsync / NumberFormula.Build / ObjectModelerPage.BuildForm / FormTemplateParser.SampleVerify / CapabilityCatalog.Load / ProjectEditor.Review

- Timeline: `tree=tree-8e24d54d8f5d9ac3` / `task=a-04`（subagent `a04-blocks-3`）
- 验证时 HEAD: `c2855a147`。共享工作区；未 commit、未 git reset；未改 baseline/threshold、`GATES` / `SELF_AUDIT` / conftest / tests list。

## 做了什么

| 分配块 | 改前 | 改后 |
|---|---:|---:|
| `MainWindow.xaml.cs::BeginStartupAsync` | 79 | **16** |
| `NumberFormula.cs::Build` | 70 | **17** |
| `ObjectModelerPage.xaml.cs::BuildForm` | 67 | **10** |
| `FormTemplateParser.cs::SampleVerify` | 63 | **19** |
| `CapabilityCatalog.cs::Load` | 61 | **9** |
| `ProjectEditor.cs::Review` | 61 | **21** |

### 1) MainWindow.xaml.cs：BeginStartupAsync 79 → 16

- 保留唯一公开签名与启动三态守卫；try/catch 仍包住整条主链（`ReportStartupFailure` 5 行）。
- `RunStartupAsync`（21）：仍在首帧后并行发起 `Task.Delay(15000)` / `_svc.EnsureAsync()`，按原顺序读 boot 标记、`Task.WhenAny`、core_ready/core_failed 标记、失败回退。
- `ReadRecoveryFlagAsync`（13）：`Task.Run(() => StartupDiag.BeginBoot())` + 原异常吞掉记 crash + 恢复模式横幅与 `recovery_mode` 标记。
- `HandleStartupTimeout`（17）：原 core_timeout 标记、`CancelEnsure`、ShowCoreFailure、late-ready `ContinueWith` + `DispatcherQueue.TryEnqueue` 闭包逐行保留（含 CompleteBoot / FlushPendingActivation 顺序）。
- `FinishStartupAsync`（16）+ `WarmupAsync`（10）：清 ActionButton、设置 Ready/ABI、恢复模式跳过预热/正常预热（异常仍记 swallowed）、数据根提示、mark ready/CompleteBoot/FlushPendingActivation；顺序与原实现一致。

### 2) NumberFormula.cs：Build 70 → 17

- `where` / 第二 `where` / precision 仍在 op 分支前解析（错误优先级与旧页面一致），随后 `op switch` 分派。
- 按 op 拆成 `BuildAggregate`（4：sum/avg/min/max）、`BuildCount`（1）、`BuildRatio`（12）、`BuildScaled`（10：percent/round）、`BuildGrowth`（12）、`BuildYoy`（16）；所有异常文案与序列化形状逐字不变，`NumberFormulaForm` / `NumberFormulaBuilder.Build` 公开签名不变。
- 既有 `NumberViewTests` 的 sum/count/ratio/percent/round/growth/yoy 与错误文案断言全部继续通过。

### 3) ObjectModelerPage.xaml.cs：BuildForm 67 → 10

- `BuildForm` 只保留清字典/清面板/`_vm.SetForm`/循环字段/`FillForm`。
- 新增 `BuildFieldRow`（24）：label header、desc、AutomationProperties.Name、错误槽、三个字典登记；`BuildFieldEditor`（35）：checkbox/select/number/integer/文本（ref placeholder、Min/Max/MaxLength）的控件工厂，原参数映射与读屏文案不变。
- 页面仍保留全部 V6-21 / A-02 锚点；code-behind 780 行（A-02 上限 800）。

### 4) FormTemplateParser.cs：SampleVerify 63 → 19

- 新增 `ReadVerifyIssues`（12）、`ReadVerifyOpen`（7）、`ReadVerifyFormCheck`（4）、`ReadVerifyCanBuild`（6）、`ReadVerifyExport`（4）、`ReadVerifyFormats`（14）；字段顺序、空对象容忍与 `form_check` / `can_build` / `export` 嵌套形状不变。

### 5) CapabilityCatalog.cs：Load 61 → 9

- 新增 `ReadHeader`（15：顶层对象/schema/version/digest 64 位 hex/CanonicalDigest 校验，错误顺序与文案不变）、`ReadEntries`（10）、`ReadEntry`（23：name 缺失/重复校验 + StudioCapability 构造）、`ReadInputFields`（12）、`ReadSurfaces`（8）。
- 既有 registry 真实文件加载、摘要篡改拒绝、搜索等测试继续通过。

### 6) ProjectEditor.cs：Review 61 → 21

- 新增 `ReadProject`（13，解析失败仍返旧 NF-E-002 文案）、`BuildReviewed`（23，**internal static** 纯函数：status/review/history 追加，原对象不被改写）、`WriteReviewed`（14，临时文件 AtomicFile 写 + File.Move + 失败清理 + 旧 NF-E-004 文案）。
- canonical / project-validate 调用点与参数不变；评审人/意见/文件缺失校验仍最先。

### 新增测试 / 静态门（新增文件，提醒 lead）

- 新增 `app/windows/tests/NFStudio.App.Core.Tests/ProjectReviewDocumentTests.cs`：直接单测 `ProjectEditor.BuildReviewed` 的 approve/reject、status 保留与默认 authoring、reviewer/note/subject_digest、history 追加与旧项保留、raw 不被改动、ISO 时间。
- `app/windows/tests/NFStudio.App.Core.Tests/Program.cs`：仅在 `FormTemplateViewTests.Run(Check);` 后插入该 runner 的 1 处接线（其余并发接线未动）。
- 新增 `app/tests/test_windows_a04_blocks_3.py`：锁六个块 ≤60、六个文件所有成员块 ≤60、六个拆分 helper 名存在、ObjectModelerPage ≤800 行。

## 验证（本机实测）

1. `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo --artifacts-path .ptc-tmp/a04blocks3-artifacts` → 退出 0，末行 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`（含新增 BuildReviewed 单测）。用独立 artifacts 路径是因共享 bin 被并发 agent 的测试进程锁定；未改项目文件。
2. `& 'C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe' app/windows/src/NFStudio.App/NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo` → 退出 0，`0 个警告`、`0 个错误`。
3. `python scripts/windows_internal_quality_ratchet.py --check` → `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`；`--self-test` → `WINDOWS QUALITY RATCHET: self-test ok (3 regressions detected, decrease allowed)`。未改 baseline/threshold。最终共享状态全仓：`members.max_lines=58`、`ge_60=0`、`ge_100=0`（其它块下降来自并发 A-04 blocks 单）。六个分配文件当前最大成员块：MainWindow 36 / NumberFormula 17 / ObjectModelerPage 35 / FormTemplateParser 56 / CapabilityCatalog 34 / ProjectEditor 23。
4. 相关 gate（最终）：`python -m pytest app/tests/test_windows_a04_blocks_3.py app/tests/test_windows_a04_block_split.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_object_modeler_typed_view.py app/tests/test_windows_number_typed_view.py app/tests/test_windows_formtemplate_typed_view.py app/tests/test_windows_commandpalette_typed_view.py app/tests/test_capability_registry.py app/tests/test_v6_27_contract.py app/tests/test_v6_27_e2e.py -q` → **81 passed in 23.42s**。更早的关联批次 `test_v6_21_e2e.py` 全量里性能测试一次抖动失败（20.48ms > 20ms），单独重跑通过（1 passed in 4.14s）。`test_windows_quality_ratchet.py` / `test_windows_v6_pages.py` / `test_windows_xaml_wellformed.py` 均在此前批次通过。

## 遗留 / 设计偏差

- **既有 v6-21 静态断言失败（非本单引入）**：`app/tests/test_v6_21_contract.py::test_studio_modeler_ui_static_accessibility_and_links` 仍要求 `AppServices.cs` 含 `new ObjectTypeService(client, home)` 与 `ObjectTypes = objectTypes`。HEAD `c2855a147` 的 `AppServices.cs` 也已只剩 `ObjectTypes => ServiceGraph.Current.ObjectTypes`，当前真实接线在 `ServiceGraphBuilder.cs:69` 为 `_next.ObjectTypes = new ObjectTypeService(_client, home);`（经 `git show HEAD:...AppServices.cs` 核实）。本单未改 AppServices / ServiceGraphBuilder / 该 gate；该失败在 HEAD 已存在，属既有静态 gate 迁移遗留，建议 lead/A-01 处理。
- `test_v6_21_e2e.py` 的 50 字段性能预算在并发构建期间有一次抖动（20.48ms vs 20.0ms），重跑通过；非本单改动导致。
- 行为/公开签名无变化；仅新增 internal `ProjectEditor.BuildReviewed` 供直接单测，所有原 public 成员签名保留。新增了上述两个测试文件；未跑 WinUI 实机 UI smoke（不在本单验证面）。
- 未 commit；未改 baseline/threshold/`GATES`/`SELF_AUDIT`/conftest/tests list；未执行任何 stash/reset/checkout/clean。
