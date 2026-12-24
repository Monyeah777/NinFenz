# SUBAGENT UX HOME REPORT — UX P1-1 主页 / 首次 3 步导览 / 试用样例

- Timeline：tree-9feff3696d8fd064；task=ux-p1-1（ux-home）
- 工作区：D:\NinFenz（共享工作区，未 commit；未改 baseline/threshold；未动 GATES / SELF_AUDIT / conftest / tests list；未改 8 入口与专家工作台结构）
- 结论：Home 落在 ImportPage 内（不新增 Page，82 页不变），首次运行 3 步导览 + 可清除的试用样例 + 待我处理 top3 + 最近使用已实现；MSBuild Release x64 0 error / 0 warning，Core 测试与静态门通过，UIA 运行时实测通过。

## 做了什么

### 1. 首屏 Home（仍在 ImportPage 内，82 页基线不变）
- `ImportPage.xaml` 仅加 `PageTitleText` / `HomeRoot` / `ImportSection` x:Name 与 ScrollViewer；x:Uid 仍 6、Button 仍 3、静态文本属性仍 7（逐项与旧一致，未新增 resw 键）。
- 新增 `ImportPage.Home.cs`（partial）：代码构建 HomeRoot ——
  - 标题区：运行期把 H1 设为 HomeCopy.Title()（中文「主页」/英文 Home）；页面副标题；
  - **你要做什么？**：新建生产单（→OrdersPage）/ 继续上次（取 AppSettings.RecentPages 第一个非 ImportPage，没有则禁用「继续上次（暂无记录）」）/ 导入已有资料（聚焦 PathBox 并滚入视口）；
  - **待我处理**：核心就绪后读取 `_svc.Orders.ListOrders()`，用 `HomeQueue.Build` 复用既有 `OrderListPresentation` 5 态派生，只列未交付的单，按 阻断→需要输入→草稿→运行中、再按更新时间取 top 3；行可点进 OrderDetailPage；`待处理 N 张 · 显示 M 张` + `还有 X 条…→`；空态/核心未就绪/错误均为用户语言；
  - **最近使用**：AppSettings.RecentPages 的前 4 项（排除 ImportPage）可点跳转；
  - **试用样例**：说明 + 生成 / 清除按钮 + 路径/状态；
  - 原有导入表单（路径/选择/样例/导入/状态/提示）收进 `ImportSection`，运行期文案本地化（原 XAML 是英文 Import/Browse/Load sample）。
- 原有 `OnSample` 改为调用 `CreateTrialSample()`，不再向 `AppContext.BaseDirectory` 写 sample.md；仍调 `_svc.Ensure()` 后走原 Workbench.Import 路径。

### 2. 首次运行 3 步 onboarding（只一次）
- `HomeOnboardingProgress`（Core，纯状态机）：StepCount=3；Next/Back/Skip/Complete/Restart；Current 返回 step（Eyebrow/Title/Body/Note/PrimaryAction）。
- 3 步内容：① 一张生产单（内置样例「批处理成本结论 · 长文 · 内置只读样例」，说明只读预览不写你的数据）→ ② 五段链 输入→做法→运行→产物→交付 → ③ 证据（输入来源 · 确认人 · 版本与回滚）。
- `AppSettings.HomeOnboardingDone` + `CompleteHomeOnboarding()` 写 settings.json（`HomeOnboardingDone` 字段）；在 RenderTour 中 `_tourReplay || !AppSettings.HomeOnboardingDone` 决定是否自动显示。完成导览或「跳过导览」都会写标记；写后只留「重看 3 步导览」链接。重看不会清 settings，可再次走 3 步，结束后仍不自动出现。
- 偏好读坏文件仍按默认值（未完成）。

### 3. 可撤销 / 清楚标注 / 不写用户真实根的试用样例
- `HomeSampleArea`（Core）：默认 `%TEMP%\NFStudio\home-sample`；构造时用 `HomePaths.Resolve().Root`（不建目录）校验，并与 `DataRootPath.IsInside` 两个方向比较，**只要与数据根重叠（相等或包含）就抛 InvalidOperationException**；从不触碰 orders/。
- `Ensure()` 幂等写 `sample.md`（内容自带「试用样例…不是你的真实数据；可随时在主页清除」）+ `NFSTUDIO-SAMPLE.txt` 标记（同样标注非真实数据 + 位置说明）；`Clear()` 只在标记存在时删除这两个自有文件，目录空了才删目录，不递归删任意内容；`IsSamplePath` 用于清空 PathBox 时确认是样例路径。
- 受限环境（本机沙箱里子进程不可写 %TEMP%）有可写候选兜底：`TryCreateWritable` 依次试 `%TEMP%\NFStudio\home-sample` → 数据根父目录下 `NFStudio-home-sample` → 带 pid 的 `NFStudio-home-sample-<pid>`；候选仍须通过「不在数据根内」校验；全部不可写时只显示用户语言提示（不再弹未处理错误对话框）。运行时探针即走兜底目录 `D:\NinFenz\NFStudio-home-sample`。
- 文案区分「独立样例区」而非固定说临时目录；无 `App.ReportUiException` 噪声（仅 OnHomeLoaded 异步事件保留兜底）。

### 4. 纯逻辑（Core，可单测）
- `NFStudio.App.Core/Home/HomeCopy.cs`：所有 Home/导览/样例中文基线 + 格式化 helper；`Home/HomeTranslations.cs` 按主题拆 3 个英文词典（避免把 Localization.En 的成员块撑过 60 行）；`Localization.LookupEnglish` 由 ux-responsive 接 `HomeTranslations.TryGet` 回退（互不改坏）。
- `Home/HomeOnboarding.cs`、`Home/HomeQueue.cs`、`Home/HomeSampleArea.cs`。

## 触及文件
- M `app/windows/src/NFStudio.App/Pages/ImportPage.xaml`
- M `app/windows/src/NFStudio.App/Pages/ImportPage.xaml.cs`
- A `app/windows/src/NFStudio.App/Pages/ImportPage.Home.cs`
- A `app/windows/src/NFStudio.App.Core/Home/HomeCopy.cs`、`HomeOnboarding.cs`、`HomeQueue.cs`、`HomeSampleArea.cs`、`HomeTranslations.cs`
- M `app/windows/src/NFStudio.App.Core/AppSettings.cs`（HomeOnboardingDone / CompleteHomeOnboarding / 内部 ResetForTests）
- M `app/windows/src/NFStudio.App.Core/NFStudio.App.Core.csproj`（`InternalsVisibleTo NFStudio.App.Core.Tests`，供 settings 测试钩子）
- A `app/windows/tests/NFStudio.App.Core.Tests/HomeUxTests.cs`；M `.../Program.cs` 注册 `HomeUxTests.Run(Check);`
- A `app/tests/test_windows_ux_home.py`（5 条静态合同，锁 Home 区/文案/一次性/样例隔离/只读待办）
- A `results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-UX-HOME-REPORT.md`（本文件）
- 探针与证据：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/ux-home-*.ps1|txt|log`（runtime/queue probe、msbuild log）
- 未改 `Localization.cs` 的 home.* 键（改由 HomeTranslations 承载）；`Localization.cs` 当前工作区改动是 ux-responsive 的 shell.nav_* + LookupEnglish。
- 未触碰 resw（x:Uid 静态字面量保持原样；见下方偏差）。未 commit。

## 验证证据（均为最终代码）
| 项 | 结果 |
|---|---|
| MSBuild `NFStudio.App.csproj -restore -p:Configuration=Release -p:Platform=x64` | exit 0；0 warning / 0 error；产出 NFStudio.App.Core / NFStudio.App x64 |
| Core tests `dotnet run --project NFStudio.App.Core.Tests -c Release` | exit 0，`PASS: layout clamp/...`（含新增 HomeUxTests：导览状态机、queue 排序/排除已交付/空态、样例 Ensure/Clear/数据根拒绝/兜底、settings 持久化重载） |
| `python -m pytest app/tests/test_windows_ux_home.py` | 5 passed |
| 相关静态门 12 个文件（ux_home, ux_shell, ux_terms, ux_design_gates, ux_responsive, i18n_lint/resources, xaml_wellformed, v6_pages/page_behaviors, quality/internal ratchet） | 65 passed |
| 全量 `app/tests/test_windows_*.py` | 152 passed, 1 failed：仅 `test_windows_gates_freshness.py::test_gates_freshness_green_blocking`（GATES/SELF_AUDIT.head=b8d1e8e… != 当前 HEAD 95e4aaa…，受约束未动 GATES/SELF_AUDIT，与 Home 无关，需 lead 收口） |
| `python scripts/windows_internal_quality_ratchet.py --check` | ok (20 metrics <= baseline)；未 `--write` |
| `python scripts/windows_i18n_lint.py --json` | ok:true，xaml_untagged 0，cjk_code_literals 2925 <= baseline 2926 |
| i18n_resources 门（PAGE_XUID 1893 / TEXT_PROPS 1939 / cjk 1505 / pages 82） | 通过（ImportPage.xaml 的 x:Uid/静态字面量未动） |

### UIA 运行时实测（Windows PowerShell + UIAutomationClient；`NFSTUDIO_HOME` 指向短路径的工作区临时数据根，避开探针沙箱对 results 子目录的写限制）
- 首屏：`PageTitleText.Name = 主页`；文本含「你要做什么？」「新建生产单」「继续上次（暂无记录）」「导入已有资料」「待我处理」「现在没有待处理的生产单。」「最近使用」「试用样例」「导入已有资料」「本地文件路径」等；「重看 3 步导览」链接存在。
- 导览：`下一步` → 第 2 步「五段链，一眼看到下一步」→ 第 3 步「每个结果，都有证据可查」→ `完成导览` → 出现「导览已完成。需要时可以重看。」+「重看 3 步导览」，settings.json 有 `HomeOnboardingDone: true`；再次启动：`secondRunAutoTour=False`、`secondRunReplayLink=True`、`secondRunTitle=主页`。
- 样例：点「生成试用样例」→ 状态「试用样例已放在独立样例区（非真实数据）：…\NFStudio-home-sample\sample.md」，`样例位置：…` 显示，「清除试用样例」→「已清除试用样例。你的生产单没有改动。」，状态回到「当前没有试用样例。」；未写任何订单。
- 待我处理（另起数据根复制 6 张真实 smoke 生产单）：显示「待处理 6 张 · 显示 3 张」+ 3 条「Smoke 生产单 · 需要输入 · 继续 →」；点第一条 → 进入「生产单详情」并显示五段（输入当前/需要绑定、做法未开始…），证明队列读取与跳转链真实可用。
- 探针脚本证据：`logs/ux-home-runtime-probe-result.txt`、`logs/ux-home-queue-probe-result.txt`、`logs/ux-home-msbuild.log`。
- 局限：探针数据根用短路径（`D:\NinFenz\ux-home-probe-data*），因为本会话的沙箱对 `results/...` 子目录写被拒（与本功能无关，PowerShell 自己可写）；探针根已清理。

## 设计偏差 / 残留
1. **H1/按钮的 XAML 静态字面量仍是英文旧值（Import / Browse… / Load sample），运行期由 HomeCopy 设为「主页 / 选择文件… / 生成试用样例并导入 / 导入」**。原因：i18n 资源门把 PAGE_TEXT_PROP_TOTAL=1939、PAGE_XUID_TOTAL=1893、cjk_keys=1505 钉死；改静态字面量或加 x:Uid/静态文本都会红且不允许改基线。因此 Home 文案全部来自 Core（i18n 的 LookupEnglish：En → HomeTranslations → zh），未新增 resw。
2. **导览里的「真实最小样例」是内置样例的只读描述（批处理成本结论 · 长文），没有在导览里实际调用 form-sample-show 读取注册表或用它创建订单**；导览不写盘、不展示敏感 digest，只用内置样例名讲「单 → 五段 → 证据」。真正的可操作样例是「试用样例」文档（临时/独立区，可清除），它不会进入订单列表。后续若要把内置样例做成可点开的只读单，可接入 FormTemplates.SampleShow + 只读面板。
3. **待我处理是异步读取，不缓存**：`OnHomeLoaded` await `_svc.EnsureAsync()` 后在 UI 线程调 `ListOrders()`（与 OrdersPage 同源同成本，会逐单走核心 order-check）；空数据根、6 单冒烟、110 单量级未做精确耗时。只读、不改单；已交付（Closed/Archived）不入列。
4. **「只出现一次」的标记在完成或跳过时写入**：若用户第一次打开后直接关窗、既没完成也没跳过，下次启动仍会显示（合理认为尚未完成首次导览）。若要「展示即永久不再出现」，需在首次展示时也写标记。
5. **「继续上次」/最近使用仍按页面类型名**（复用 AppSettings.RecentPages）：OrderDetailPage 等需要参数的页面从最近链接进入时没有 path（既有壳层最近面板同样如此）；本任务只过滤掉 ImportPage 自己。未改导航壳结构（约束）。
6. **样例默认目录 %TEMP% 在受限环境不可写时退到数据根旁的独立目录**（仍在数据根之外）：探针环境就落到 `D:\NinFenz\NFStudio-home-sample`；正常机器走 %TEMP%\NFStudio\home-sample。`SampleHint` 已改称「独立样例区（不在数据根内）」。没有提供把样例移入数据根/订单列表的入口（有意为之，避免污染真实根）。
7. **未跑**：完整 UiSmoke / e2e journeys（本轮为小范围 UIA 实测 + Core/静态门）；完整 test_windows 仅 gates_freshness 红（外部 HEAD/GATES，约束内不动）。未改任何 baseline / threshold / tests list / conftest / GATES / SELF_AUDIT。
8. 并发说明：ImportPage 由本任务收口（ux-states 已确认不再改 ImportPage 与 resw）；`Localization.cs` 的 shell.nav_* 与 LookupEnglish 由 ux-responsive 接入 HomeTranslations，互不覆盖；报告落盘时工作区还有其它 agent 未提交改动，提交/最终合并由 lead 负责。
