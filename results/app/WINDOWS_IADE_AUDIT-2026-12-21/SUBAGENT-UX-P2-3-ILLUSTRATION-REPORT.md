# SUBAGENT UX P2-3 ILLUSTRATION REPORT — 空状态轻量矢量插画

- 时间线：`tree=tree-9feff3696d8fd064`；`task=ux-p2-3`（agent `ux-illustration`）
- 仓库：`D:\NinFenz`；**未 commit / reset / stash**；未改 baseline / threshold / `GATES` / `SELF_AUDIT` / conftest / tests list；未改任何 resw、Page XAML、Page 数量、button / x:Uid / 静态文本计数。
- 结论：新增轻量矢量空态插画控件 `StateIllustration`（4 个场景，全部 ThemeResource 语义色，可随 Light/Dark 切换）；Core `PageStates` 带可选插画键；`StateView` 作为唯一宿主自动接入现有 Library/Search 空态，CTA、文字、AutomationProperties 与既有门全部保持。

## 做了什么

### 1. Core：空态插画键（纯展示，不引入 XAML 依赖）

- `NFStudio.App.Core/Domain/Ui/PageStateView.cs`
  - 新 `enum StateIllustrationKind { None, Empty, EmptyLibrary, EmptySearch, EmptySearchNoHits }`。
  - `PageStateView` 新增 `public StateIllustrationKind Illustration { get; init; }`（默认 `None`）；原六参 record 主构造签名未变。
  - `PageStates.Empty(...)` 默认 `Illustration = Empty`（任何未来的 StateView 空态自动有通用插画）；`Loading` / `Error` 保持 `None`，仍显示原 `◌` / `⚠` glyph。
  - `LibraryEmpty()` → `EmptyLibrary`、`SearchInitial()` → `EmptySearch`、`SearchNoHits()` → `EmptySearchNoHits`，用 `with { Illustration = ... }` 追加，只改装饰键；三条空态文案、`ActionLabel` 与非空 CTA 契约逐字不变。

### 2. 新控件 `Controls/StateIllustration.xaml(.cs)`

- 轻量 XAML 矢量：一个 `Viewbox`（220×132，`Stretch=Uniform`）+ `Canvas`（200×140）+ 四个 `Canvas` 场景，只用 `Path` / `Ellipse` / `Rectangle`；无 `Image`、无位图、无网络资源、无动画。
- 四个场景：通用空托盘（加号）、资料库叠页（加号徽标）、搜索初始（有内容文档 + 放大镜）、搜索无命中（虚线空文档 + 放大镜叉号）；搜索初始/无命中形状明显不同。
- 主题色适配：所有 `Fill` / `Stroke` 只用 `{ThemeResource ...Brush}`（无 hex、无 `Background`/`Foreground` 硬编码）；用到的 11 个键均在 WinUI `Microsoft.WindowsAppSDK 1.7.250606001` 的 `generic.xaml` 中存在（`AccentFillColorDefaultBrush`、`TextFillColorSecondaryBrush`、`TextFillColorTertiaryBrush`、`ControlFillColorDefaultBrush`、`ControlFillColorSecondaryBrush`、`ControlStrokeColorDefaultBrush`、`ControlStrokeColorSecondaryBrush`、`CardBackgroundFillColorDefaultBrush`、`CardStrokeColorDefaultBrush`、`SolidBackgroundFillColorSecondaryBrush`、`SolidBackgroundFillColorTertiaryBrush`）。
- 可访问性：插画整块 `AutomationProperties.AccessibilityView=Raw`、`IsHitTestVisible=False`、`IsTabStop=False`；内部无文字、无交互控件、无 x:Uid、无 CJK 文案；读屏仍只读 StateView 既有的标题 / 说明 / CTA 名称。
- `Show(StateIllustrationKind kind)` 显式切四个场景的 `Visibility` 并设 `Visibility` 根；`Hide()` 收根；`None`/未知键只隐藏不回退。

### 3. `StateView` 接入（不改旧契约）

- `StateView.xaml`：在 `StateGlyph` 上方加入 `<controls:StateIllustration x:Name="StateArt" />`；原 `StateGlyph` / `StateHeadline` / `StateMessage` / `StateAction` 名称与结构全部保留，CTA 仍是唯一交互控件（HyperlinkButton，`Click=OnActionClick`）。
- `StateView.Show(state)`：`StateArt.Show(state.Illustration)`；有插画时隐藏旧 `◇` glyph 避免「字形 + 插画」重复装饰，`Loading` / `Error`（`Illustration=None`）仍显示 glyph；`Hide()` 同时收插画并还原 glyph 可见性。
- `ActionInvoked`、`StateAction.Content/Visibility`、`AutomationProperties.SetName` 均未改。
- 现有 5 个 `StateView` 实例未改页面 XAML；经现有 StateView 空态自动得到插画：`LibraryPage.EmptyState`（`PageStates.LibraryEmpty()`）、`SearchPage.EmptyState`（`SearchInitial()` / `SearchNoHits()`）。没有改 Pages、没有增加 Page。

### 4. 新测试

- Core：`app/windows/tests/NFStudio.App.Core.Tests/UxIllustrationTests.cs`（空态默认通用键、3 个页面工厂键、进度/错误为 None、CTA/headline 未变、键唯一）；由已注册的 `UxStatesTests.Run(check)` 调用（未改 Program.cs）。
- 静态：`app/tests/test_windows_ux_p2_illustration.py`（6 条）锁定：矢量/轻量主题控件（Viewbox、仅形状、无文字/交互、仅 ThemeResource、无 hex、Raw/非焦点）、四场景显式切换、Core 键映射与既有空态 CTA 文案逐字保留、StateView CTA/文字/AutomationProperties 契约、现有 StateView 空态可达且 Pages 不直接拼插画、Core 测试已注册。

## 触及文件

新增：
- `app/windows/src/NFStudio.App/Controls/StateIllustration.xaml`
- `app/windows/src/NFStudio.App/Controls/StateIllustration.xaml.cs`
- `app/windows/tests/NFStudio.App.Core.Tests/UxIllustrationTests.cs`
- `app/tests/test_windows_ux_p2_illustration.py`
- `results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/ux-p2-3-*`（本报告下面的证据日志、探针和截图）
- 本文件

修改：
- `app/windows/src/NFStudio.App.Core/Domain/Ui/PageStateView.cs`
- `app/windows/src/NFStudio.App/Controls/StateView.xaml`、`StateView.xaml.cs`
- `app/windows/tests/NFStudio.App.Core.Tests/UxStatesTests.cs`（仅 +1 行调用 `UxIllustrationTests.Run(check);`）

未触碰：任何 baseline / threshold / `GATES` / `SELF_AUDIT` / conftest / tests list；任何 `Pages/*.xaml`、resw、Page 静态文本/x:Uid/button 计数；其他并行 agent 的 appearance / screenshot / sharing / orders 等文件。

## 验证证据（最终代码快照，实跑）

| 项 | 结果 | 日志 |
|---|---|---|
| VS 2022 Community `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` | **exit 0；0 error；0 warning**；产出 `NFStudio.App.dll` | `logs/ux-p2-3-msbuild.log` |
| `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo`（TEMP/TMP 指到仓库临时目录，结束后清理） | **exit 0；PASS**（含 `UxIllustrationTests`，经 `UxStatesTests`） | `logs/ux-p2-3-core-tests.log` |
| `python scripts/windows_internal_quality_ratchet.py --check` | **ok (20 metrics <= baseline)** | 终端输出；无 baseline 写入 |
| `python scripts/windows_i18n_lint.py --check` | **ok true**；`xaml_untagged 0`；`cjk_code_literals 2623 == baseline 2623` | 终端输出 |
| `python scripts/windows_docs_stats.py --check` | **ok**（README numbers == code；ui.* matches baseline） | 终端输出 |
| 聚焦门：`pytest test_windows_ux_p2_illustration.py test_windows_ux_states.py test_windows_ux_design_gates.py -q` | **22 passed**（新增 6 条全过） | `logs/ux-p2-3-related-gates.log` |
| 全部 Windows 静态门：`app/tests/test_windows_*.py`（排除 `test_windows_e2e_journeys.py`、`test_windows_gates_freshness.py`） | **228 passed**（38 个文件） | `logs/ux-p2-3-all-windows-static.log` |
| 新测试 alone | **6 passed** | `logs/ux-p2-3-new-test.log`（本轮早期快照；最终随 22 passed 复跑） |

### 运行期实测（UIA + PrintWindow 截图）

探针：`logs/ux-p2-3-runtime-probe.ps1`；以 `NFSTUDIO_HOME=<仓库内临时数据根>` 启动 Release `NFStudio.App.exe`，最大化窗口，UIA 调用一级导航「资料」→ Library 空态。结果（`logs/ux-p2-3-runtime-probe-result.txt` 深色、`logs/ux-p2-3-runtime-probe-light-result.txt` 浅色）：

- `library_nav_invoked=true`
- `library_empty_headline=True`（还没有项目）
- `library_empty_message=True`（导入一份 Markdown 并装配后，项目会出现在这里。）
- `library_empty_cta=True`（去导入资料）
- `printwindow=True`；探针退出 0，临时数据根已清理。

截图（已目视核对：深色与浅色下插画叠页 + 强调色加号可见，标题/说明/CTA 与边框保持）：
- `logs/ux-p2-3-library-empty-dark.png`（settings Theme=Dark）
- `logs/ux-p2-3-library-empty-light.png`（settings Theme=Light；内容面板转浅色，插画线条与文字随 ThemeResource 切浅色，放大镜强调色仍可辨）

说明：截图是 `PrintWindow(PW_RENDERFULLCONTENT=2)` 抓应用窗口本身；第一次用 CopyFromScreen 只抓到桌面，已改 PrintWindow 并重新取证。UIA 只把 StateView 的标题/说明/CTA 放进 Control view；`StateArt` 按设计为 `Raw`，因此不依赖可访问名称断言，由静态合同 + 截图核对。

## 遗留（如实）

1. **只接现有 StateView 空态**：目前 3 个 StateView 空态（LibraryEmpty / SearchInitial / SearchNoHits）自动获得插画；通用 `PageStates.Empty(...)` 默认有通用空托盘插画（供以后接入新空态）。`OrdersPage` 自己的内联 `EmptyStatePanel`（＋/⌕）仍用旧 glyph、未接插画；design-gate 旧式内联占位 28 + 3 也未动（不在本批范围，避免改 Pages 计数/并行冲突）。
2. **只做空态**：Loading / Error 仍用 `◌` / `⚠` 字符 glyph，无插画；没有为错误/加载/成功等增加场景。四个场景是固定矢量画，不做动画/过渡，因此未涉及 reduced-motion 分支；也没有新增 hover/交互（插画 `IsHitTestVisible=False`）。
3. **运行期只截图验证 LibraryEmpty**：Search 初始/无命中、通用 Empty 托盘未逐一截图；只在 2582×1622 最大化窗口、100% 字体下验证了深/浅两主题，未做 1366×768、200% zoom、Narrow 窗口、高对比度（强制颜色）或 Narrator 逐项验证。Viewbox 会等比缩放但无几何测试。
4. **主题适配依赖标准 WinUI 1.7 ThemeResource 键**：已核对 11 个键在包内 generic.xaml 存在并在真机深/浅主题看到效果；未为高对比度另做专用画笔/调整。插画是装饰（Raw），不参与 WCAG 文本 4.5:1 计算，没有对装饰图形对比度做数值审计。
5. **未跑全量 `test_windows_e2e_journeys.py`、`test_windows_gates_freshness.py`、完整 UiSmoke**；静态门 228 passed 且 MSBuild/Core tests 为真。`gates_freshness` 由 lead 收口（HEAD 为 `37bafacbf`；`GATES.json` / `SELF_AUDIT.json` 在本批开始前已带并行改动，未被我触碰）。
6. **共享工作区并发**：验证期间其他 agent 在改 appearance / screenshot / sharing / orders / settings 等文件，最终 MSBuild/Core/静态门是在当时共享工作区快照上跑过的，不是干净独立分支；本报告只把上述本批文件认领为自己的改动。lead 在合并/收口后可按同一命令复跑。

## 设计偏差 / 取舍

- 用 **独立 UserControl `StateIllustration` + `StateView` 唯一宿主**，页面不直接引用插画，避免复制装饰层；`StateView` 的空态 glyph 被隐藏（仅空态；Loading/Error 不变），避免「◇ + 插画」重复，`StateGlyph` 元素和 `StateGlyph.Text` 赋值保留以兼容既有静态/运行时契约。
- `PageStateView` 保持原六参 record 构造不动，插画是 init-only 装饰属性；既有 `new PageStateView(...)` 调用、`PageStates.Empty(...)` 精确调用字符串和 CTA 文案都不变；三条页面工厂用 `with` 覆盖为具体键。
- 颜色只走系统语义画笔而不是自建 Light/Dark 色表，故没有第二套主题覆写；视觉上浅色主题中插画会自然变淡（已截图确认仍可辨），深色主题用半透明强调色保持克制。
- 由于不新增页面/不写 Pages 静态文本/x:Uid，本批未碰 i18n 资源门计数；插画自身无文案，读屏语义仍由 StateView 标题/说明/CTA 承担。
