# SUBAGENT A-04 报告：ADE 选节点写入 / FormPreview 形态渲染拆到 App.Core

- Timeline: `tree=tree-8e24d54d8f5d9ac3` / `task=a-04`
- 验证时 HEAD: `c2855a147`（A-01 已提交）；共享工作区，`GATES.json` / `SELF_AUDIT.json` / `test_windows_internal_quality_ratchet.py` 的改动来自并发 lead，不由本单提交。
- 本单未 commit、未 git reset；未改 baseline/threshold、`GATES` / `SELF_AUDIT` / conftest / CI tests list。

## 做了什么

### 1) ADE 选节点写入：页面 76 行分支 → Core 纯函数 + 协调器

新增 `app/windows/src/NFStudio.App.Core/Domain/Workbench/`：

- `AdePathPolicy.cs`：`IsWritableRef(dataHome, reference)` / `ResolveWritableRef(...)`，用 `DataRootPath.IsInside`（含链接解析）+ `File.Exists` 判定可写，非法路径返回 null。
- `AdeArtifactApplier.cs`：`AdeArtifactApplier.Apply(dataHome, nodeType, reference, text)` 读 before → `AtomicFile.WriteAllText` → `WorkbenchCodeOps.DiffLines`，返回 `{Ok, Message, Path, Before, Diff}`；被 coordinator 和 `ApplyAdeTaskSteps` 共用。
- `AdeApplyCoordinator.cs`：`AdeApplyRequest` / `AdeApplyResponse` / `IAdeApplyGateway` / `AdeApplyOutcome` / `AdeApplyCoordinator.TryApply(request, gateway)` / `AdeTraceStore.Write`。原 `ApplyAdeSelectedNode` 的 artifact/code/dataset、claim、annotation、block 分支、校验、回滚条目（`AdeRollbackEntry`）、状态文案（含回滚深度）、patch SHA256 digest、`WorkbenchJsonBoundary.AdePatchCompact/AdePatchJson` 和 trace 落盘整体搬到这里。返回 `Ok/Message/Diff/Rollback/RefreshDocument/SaveSession`。

`WorkbenchPage.Ade.cs` 现在：

- `ApplyAdeSelectedNode()` 只做 UI 状态守卫（任务/节点选择）+ 构造 `AdeApplyRequest` + `ShowAdeApplyOutcome(AdeApplyCoordinator.TryApply(...))`，21 行。
- `ShowAdeApplyOutcome(...)` 只落 `AdeStatus` / 回滚栈 / `AdeDiffText` / `OnDocSelected` / `SaveSession`（8 行）。
- 新增嵌套 `AdeServiceGateway : IAdeApplyGateway`：只保留 `_svc.IadeWorkspace.Require().ClaimList/Annotations/ClaimUpdate/UpdateAnnotation/UpdateBlock` 的适配和 `Ok/Error` 映射，真实服务调用面不变。
- `SaveAdeTrace` 改为 `AdeTraceStore.Write(...)`；`ApplyAdeTaskSteps` artifact 分支复用 `AdeArtifactApplier.Apply`。
- 顺手修真实缺陷：`"at_"/"pt_" + DateTime.UtcNow.Ticks.ToString("x")[..16]` 当前 ticks 只有 15 位十六进制，原代码会抛 ArgumentOutOfRangeException；改为 `.PadLeft(16, '0')`（固定 16 位），`AdeApplyTests` 加了回归 check。

### 2) FormPreview 形态渲染：页面 kind 分支/逐项文案 → Core Renderer + PreviewViewModel

新增 `app/windows/src/NFStudio.App.Core/Domain/FormPreview/FormPreviewRenderer.cs`：

- `PreviewViewModel`（`Kind/Aligned/ShowLongform/ShowCards/ShowQa`，摘要三行，`StatusLine`，`BlockLines/PageButtons/PageLines/QaLines/SourceItems/DefaultAnchor`）。
- `PreviewPageButton`（Content/Tag/AutomationName/TabIndex）、`PreviewSourceItem`（Anchor/Content/AutomationName）。
- `FormPreviewRenderer.Render(FormPreviewView p)`：形状分发（blocks/pages/list/未知）、摘要/逐项文案（`FormPreviewText.*`）、未对齐后缀、分页按钮描述（TabIndex 从 15 起递增）与来源项/默认锚点全部在 Core 计算。

`FormPreviewPage.xaml.cs` 现在：`Display` 调 `FormPreviewRenderer.Render(p)`；`RenderSummary/RenderItems/RenderSources` 变成对 `PreviewViewModel` 的控件绑定（`BlockList/PageList/PageNavPanel/QaList/SourceList`、Visibility、`StatusText`），`RenderItems` 22 行、`Display` 7 行。保留 `TabIndex = 15 + pageNavIndex++`（a11y 动态 TabIndex 门的锚点）。

### 3) 块行数（ratchet 口径，scripts/windows_internal_quality_ratchet.py `_member_blocks`）

| 块 | 改前 | 改后 |
|---|---:|---:|
| WorkbenchPage.Ade.cs `ApplyAdeSelectedNode` | 76 | **21** |
| WorkbenchPage.Ade.cs `ApplyAdeTaskSteps` | 47 | 43 |
| WorkbenchPage.Ade.cs `OnAdeApply` | 16 | 16（目标 <25） |
| FormPreviewPage.xaml.cs `RenderItems` | 56 | **22** |
| FormPreviewPage.xaml.cs `Display` | 9 | **7**（≤20） |
| FormPreviewPage.xaml.cs `RenderSources` | 19 | 11 |
| AppServices.cs `EnsureCore`（A-01） | — | 14（<30） |
| FormPreviewRenderer.cs `Render` | 新增 | 29 |
| AdeApplyCoordinator.cs `TryApply` | 新增 | 17 |
| AdeApplyCoordinator.cs `ApplyClaim/ApplyAnnotation/ApplyBlock/ApplyArtifact` | 新增 | 11 / 12 / 20 / 7 |
| AdeArtifactApplier.cs `Apply` | 新增 | 20 |
| AdePathPolicy.cs `ResolveWritableRef` | 新增 | 15 |

本单触碰的 6 个源码文件（Ade.cs / FormPreviewPage.xaml.cs / FormPreviewRenderer.cs / AdeApplyCoordinator.cs / AdeArtifactApplier.cs / AdePathPolicy.cs）成员块最大为 43 行（`ApplyAdeTaskSteps`），全部 ≤60。

### 4) App.Core.Tests（现有 console runner）

- 新增 `app/windows/tests/NFStudio.App.Core.Tests/AdeApplyTests.cs`：54 处 `check(...)` 断言调用；覆盖 `AdePathPolicy.IsWritableRef/ResolveWritableRef`（根内存在/缺失/根外/同前缀兄弟目录/`..` 逃逸/空引用/目录本身）、`AdeArtifactApplier.Apply`（写入/BOM 无关文本/Before/Diff/原子临时文件清理/拒绝路径不改外部文件/缺失文件）、`AdeApplyCoordinator.TryApply`（claim 成功/缺目标/失败；annotation 文档守卫/成功/默认 evidence/失败；block 文档/缺块/缺 task id/成功含 trace schema+patch id+task id/失败仍先写 trace/生成 pt_ id 回归；artifact 经 dataset/code；不支持类型；`AdeApplyOutcome.Reject`）。Fake `IAdeApplyGateway`，纯函数不依赖 WinUI/原生 core；artifact 用临时目录。
- 新增 `app/windows/tests/NFStudio.App.Core.Tests/FormPreviewRendererTests.cs`：34 处 `check(...)` 断言调用；覆盖 blocks/pages/list/未知形状 flags、各形状文案逐字等于 `FormPreviewText.*`、页按钮 `TabIndex` 15/16 与 Content/Tag/AutomationName、未对齐后缀（pages/list/blocks）、来源项与默认锚点、空数据。
- `Program.cs` 接线：`FormPreviewRendererTests.Run(Check)`、`AdeApplyTests.Run(Check)`。

### 5) Gate 锚点迁移（lead 已批准：只搬锚点、不删标准/不调阈值）

- `app/tests/test_windows_formpreview_typed_view.py`：`FormPreviewRenderer.cs` 加入 domain 文件清单；`FormPreviewText.*` 归属拆分（渲染类 16 个在 renderer 断言，`SourceResult/SourceStatus/VerifyResult/VerifyStatus` 4 个仍在 page 断言）；A-04 split 测试改为断言 `Display` → `FormPreviewRenderer.Render` → 三个 `PreviewViewModel` 绑定，renderer 内 kinds 分发与 VM 字段，保留 `TabIndex = 15 + pageNavIndex++`；`FormPreviewRendererTests.Run(Check)` 与覆盖 needles 接入 core-tests wiring 断言。
- `app/tests/test_windows_workbench_typed_view.py`：`DOMAIN_FILES` 加入 `AdePathPolicy.cs/AdeArtifactApplier.cs/AdeApplyCoordinator.cs`（仍受 UI-free / 禁 JsonNode 类型检查）；`WorkbenchAdePatch`、`WorkbenchJsonBoundary.AdePatchCompact(`、`AdePatchJson(` 在 pages+domain 合并面断言；被搬走的旧文案锚点（找不到 claim / claim patch 已应用 / annotation patch 已应用 / patch 已应用 / 先选文档）在 pages+domain 合并面断言；补 `AdeApplyTests.Run(Check)` 与覆盖 needles。
- 新增 `app/tests/test_windows_a04_block_split.py`（4 个测试）：锁定 Display≤20 / OnAdeApply<25 / EnsureCore<30、目标块≤60、6 个触碰文件成员块≤60；新 Core 类型存在且页面实质委派（页面不再含 SHA256/AdePatchJson( 构造、不再自行拼 BlockLine/PageBody/QaLine/CardsStatus）；两个新 Core.Tests 已接线且各 ≥4 条 `check(`。按约束未改 CI tests list，故该新文件暂未加入 `.github/workflows/app-native.yml` 的 pytest 列表。

## 验证（本机实测，最终状态）

1. `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests` → 退出 0，末行 `PASS: layout clamp/roundtrip + agent policy + code ops + export verify + data roots + setmarkdown + session store + print paginator + asset library`。
2. `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo` → 退出 0，产出 `NFStudio.App.dll` / `NFStudio.App.Core.dll`，0 error（App.Core `TreatWarningsAsErrors` 开启）。
3. `python scripts/windows_internal_quality_ratchet.py --check` → `WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline)`；`--self-test` → `self-test ok (3 regressions detected, decrease allowed)`。未改 baseline。
4. 相关 gate 群 `python -m pytest app/tests/test_windows_formpreview_typed_view.py test_windows_workbench_typed_view.py test_windows_quality_ratchet.py test_windows_internal_quality_ratchet.py test_windows_v6_pages.py test_windows_v6_page_behaviors.py test_windows_ux_*.py test_windows_docs_stats.py test_windows_xaml_wellformed.py test_windows_a02_app_json_cleanup.py -q`（22 文件）→ **133 passed**。
5. `python -m pytest app/tests/test_v6_37_e2e.py app/tests/test_windows_i18n_lint.py app/tests/test_windows_i18n_resources.py -q` → **25 passed**（core fixture 真实跑；静态面仍保留 blocks/pages/list 词与 TabIndex 锚点）。
6. 收尾重跑 `test_windows_a04_block_split.py test_windows_internal_quality_ratchet.py test_windows_quality_ratchet.py test_windows_docs_stats.py test_windows_i18n_lint.py test_windows_i18n_resources.py test_windows_xaml_wellformed.py -q` → **35 passed**。
7. `python scripts/windows_i18n_lint.py --check` → `ok true, xaml_untagged 0, cjk_code_literals 2009 == baseline 2009`（页面去掉 CJK 字面量后持平/未增，无新增页面字面量）。
8. `python scripts/windows_docs_stats.py --check` → `WINDOWS DOCS STATS: ok`，issues empty；advisory 里出现新文件 `test_windows_a04_block_split.py` 未被 README 静态门命令列出（与本次未改 README/tests list 一致，advisory 不阻断）。

## 遗留 / 未做

- 全局最大成员块仍是 `WorkbenchPage.Assemble.cs::RunAssemble` **89**（A-04 范围外的既有块；ratchet baseline 未动，仍 89，`--check` 绿）。其它 >60 的既有块：ProductionOrderService.BuildAddressStore 87、MainWindow.BeginStartupAsync 79、ReflowService.Start 74、NumberFormula.Build 70、ObjectModelerPage.BuildForm 67、WorkbenchPage.Agent.cs FillAdeNodes 67、RecipeCardService.StartDraft 65、FormTemplateParser.SampleVerify 63、ReaderPage.OnPrint 63、CapabilityCatalog.Load 61、ProjectEditor.Review 61。
- 新 gate `test_windows_a04_block_split.py` 未加入 app-native CI pytest 列表（按 lead「不动 tests list」约束）；需要 lead 统一把它列入。
- 未跑 WinUI 实际 UI / UiSmoke / 读屏；`AdeServiceGateway` 对真实 ServiceGraph 的接线只做了编译 + 静态锚点，coordinator 行为由 Fake gateway 单测覆盖；真实 core 的 IADE 写入链路未在本单做端到端点击验证。
- 没有改 `WorkbenchPage.xaml.cs`（保持 private `AdeRollback`/`AdeTaskStep` record）；outcome 的 rollback 用 Core 现有 `AdeRollbackEntry`，页面按字段映射回私有 record，持久化形状不变。

## 设计偏差（显式）

- 按 lead 批准，最小更新了两个既有 typed-view gate 的锚点归属（formpreview/workbench）并新增 A-04 gate；未删任何 semantic 检查、未调阈值。
- 顺手修了 tick 十六进制切片越界（PadLeft 16）；这同时修了 `OnAdeTask` 的 taskId 生成，属于 ADE 写链路可用的必要修正。
- 失败路径保持原语义：block 的 `UpdateBlock` 失败时 patch trace 已先写入（旧代码先写 trace 再调用服务）；成功才 push 回滚条目 / 返回 Diff。
- `FormPreviewRenderer` 把 `FormPreviewText.BlockLine/PageBody/QaLine` 以 lambda 调用保留字面锚点（gate 需要 `FormPreviewText.X(` 文本）；行为等价。
