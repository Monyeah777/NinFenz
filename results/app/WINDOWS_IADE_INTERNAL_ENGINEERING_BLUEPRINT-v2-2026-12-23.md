# Windows IADE · 内部工程卓越蓝图 v2（2026-12-23）

> v1（[WINDOWS_IADE_INTERNAL_ENGINEERING_BLUEPRINT-2026-12-22.md](WINDOWS_IADE_INTERNAL_ENGINEERING_BLUEPRINT-2026-12-22.md)）是地图；**v2 是施工图**——每个维度逐个深入：现状 → 优秀线 → 目标蓝图（模块/类型/文件）→ 工作包 → 验收门 → 度量。
> 基线 HEAD `2fb58146c`；数字沿用 v1 实测。本文只谈内部可建的东西。
> 原则：底层要「深、窄、稳」：**深模块窄接口**（John Ousterhout《A Philosophy of Software Design》）、**让非法状态不可表示**（类型先在编译器里赢）、**单一真源**、**默认拒绝**、**失败是类型**、**timeout/cancel 默认**、**没有门的宣称不算数**、**棘轮只许降**、**文档即代码**。

## 目录

- A. 十条底层设计公理
- B. 代码质量（复杂度、巨型块、async、空 catch、!、重复）
- C. 架构（分层、依赖规则、boundary、ViewModel、DI）
- D. 功能完整度（需求账、覆盖矩阵、golden path）
- E. 状态/数据/失败语义（typed model、invariant、迁移）
- F. 并发、取消与进程生命周期
- G. 流畅度与真实性能（SLO/基准/测量）
- H. 测试与质量系统（金字塔、coverage、诚实门）
- I. 可观测性与诊断
- J. i18n / a11y
- K. 依赖、构建、CI 与发布内部一致性
- L. 文档、契约、traceability
- M. 安全工程（内部）
- N. 风险台账、变更管理与反例红队
- O. 分阶段路线（0→90 天）与退出标准

## A. 十条底层设计公理（以后每个 PR 用它们判断「够不够干净」）

1. **一个模块一个可一句话说清的责任**；模块的接口要窄于实现（deep module）。
2. **显式依赖，绝不在业务函数里 new 全局**；composition root 是唯一装配点。
3. **typed boundary**：CoreClient 之外不出现 raw JsonObject；状态用 enum/record；非法状态在构造函数就拒绝。
4. **失败是类型**：Expected error = Result/enum；意外 exception 只在边界被捕获并记录；空 catch 是禁词。
5. **timeout 与 cancellation 是参数，不是可选**；UI 线程只做 <16ms 的工作。
6. **一份真源**：契约、错误码、数字、状态都在 generator 的真源里；生成物手改 = lint 红。
7. **没有可复跑判据的「完成」不算完成**；每个 gate 必须有故意违规的反例自测。
8. **棘轮单向**：复杂度/重复/空 catch/!!/async void 只许下降；新代码不可新增。
9. **数据不变量有测试**（属性/迁移/坏输入）；不依赖记忆。
10. **文档、注释与代码同 PR 改**；过时的注释是 bug（数字由生成器写）。

## B. 代码质量（逐个深挖）

### B1. 现状硬数据（v1 实测复述 + 更深）

- 36,190 行 C# / 217 文件；2,347 个成员块；最大块 165/143/116 行；≥100 行 3 块、≥60 行 26 块。
- async void **44**；! 356；CancellationToken 7；Task.Run 9；lock 5；ConcurrentDictionary 0；GetAwaiter().GetResult() 5；Thread.Sleep 2；空 catch 6（ratchet 只查 5）。
- JsonObject 2,305 / JsonNode 192 / GetValue< 276 / new CoreError 97。
- 重复低（8 行块 27/18,515 ≈0.15%）；TODO 0。

### B2. 优秀线（每一块都要过）

| 量 | 硬门 | 优秀 |
|---|---:|---:|
| 成员块（遮罩扫描） | ≤100 行 | ≤60 行且 0 块 >60 |
| 圈复杂度 | ≤20 | ≤10（用 Roslyn/CA1502 或等效） |
| 文件 | ≤1000 行 | ≤800 行（生成物豁免） |
| async void | 0 | 0 |
| ! (null-forgiving) | 0 新增 | 总量 0 |
| 空 catch（所有形式） | 0 | 0 |
| GetAwaiter().GetResult() | 0（app） | 0（全仓） |
| UI 线程 Thread.Sleep | 0 | 0 |

### B3. 三个巨型块的具体拆法（施工图）

**① AppServices.EnsureCore 165 行（同时暴露事务性 bug）**

现状还发现两个具体缺陷：
- **缩进已经乱了**（167 行起一堆半缩进、后面又缩进 8 格）——说明是无审的堆叠。
- **「一次性发布」不是原子**：逐条写 63 个 `public static` 属性；`Ensure()` 外面读 `ServiceGraph.Current.Orders` 的线程不拿锁，可能看到半套服务图。注释宣称的「读者要么全 null 要么完整」并不成立。

目标拆法：
1. `CoreBootstrapper.TryLoad(path) -> CoreLoadResult`：找 dll、ABI 校验、OCR 环境变量（现在与业务服务无关）。
2. `ServiceCatalog.Build(client, home) -> ServiceCatalog`：一个 record/class 持有 63 个服务（按 Domain 分组：Orders/Delivery/Iade/Ai/…）；`Validate()` 检查非空。
3. `ServiceCatalogRegistry.Publish(catalog)`：单个 `volatile/lock` 的不可变快照替换（`Interlocked.Exchange` 或 `Volatile.Write` 一整个 `ImmutableServiceGraph`），读者只读一个引用 → 真正 atomic。
4. 失败：`CoreEnsureResult(Ok, ErrorCode, Message, Stage, ElapsedMs)`。
5. `EnsureCore` 应缩成 <30 行编排，上面 4 块各自单测；缩进统一。

**② WorkbenchPage.Ade.cs OnAdeApply 143 行**

拆法：
- `AdePathPolicy.IsWritableRef(root, ref) -> bool`（纯函数、有测试）
- `AdeArtifactApplier.Apply(step) -> AdeApplyOutcome`（读 before → AtomicFile写 → diff；返回 `before/after/result`）
- `AdeHistory.record(...)` 已存在：改成不可抛的 value。
- `AdeApplyOutcome` 字段：`Kind/Ok/Diff/Err`
- 页面 handler 只：取 step → 调 use case → 更新 3 个 TextBlock。
- 验收：`OnAdeApply` <25 行；`AdeApplyCoordinator.TryApply(step) -> Outcome` 有 4 条单测（路径、文件不存在、成功、异常）。

**③ FormPreviewPage.Display 116 行**

- `FormPreviewRenderer.Render(JsonObject preview) -> PreviewViewModel`（纯映射、无 UI 类型）。
- 组件：`RenderState` / `RenderFields` / `RenderValidationSummary`。
- 页面改成 `ApplyViewModel(vm)` 15 行。
- 加 golden：固定输入 → `PreviewViewModel` 快照（record equality）。

### B4. 语言级别的卫生规则（要写进 analyzer/静态门）

- `_svc.*!`：把 `ServiceGraph` 的 props 从 nullable 改成「Ensure 后必有」的类型（C# 11 的 required/不可空 interface）。
- 失败状态：`CoreError` 加 `Kind: enum(InvalidInput|NotFound|Conflict|Surprise|Permission)` + `Retryable`。
- 不要 `catch(Exception)` 200 处：在页面边界只 catch 一种 `UiOperationException`；服务返回 `Result<T,E>`。
- `async void` 只允许在 WinUI event 签名；提供 `SafeAsync(Func<Task>)` helper 把异常交 ReportUiException，页面里写 `async void OnClick(...) => await SafeAsync(...)` 为一个统一模式（或 0 async void + 事件转发到 `AsyncCommand`）。
- 禁止 UI 线程 `Thread.Sleep`：改 `await Task.Delay(ms, ct)`。
- 用 `ConfigureAwait` 决策清楚（UI 层保留 context；库层 false）。

## C. 架构（分层与边界）

### C1. 现状：方向对、边界弱

- 方向（好）：`Rust core → C ABI → CoreClient → App.Core services → ServiceGraph → pages`。
- 已做：ServiceGraph 63 属性真实存储；pages 不再 AppServices 引用；82 页通过导航参数拿 `_svc`；PageUi/CallOp/CoreOps 去重；WorkbenchPage 4 partial。
- 坏在哪里（逐条）：
  1. **JSON 横切**：`JsonObject` 2,305 次、`GetValue<` 276 —— 没有 domain type；每页 `S()` 解析；字段拼写是运行时错误。
  2. **横切关注复制**：`_svc.Ensure()` 104 次；`ReportUiException` 44；`IsEnabled/StatusText` 每页自己写。
  3. **UI 承载业务**：24,636 行 .cs（> App.Core 11,198）；Ade apply、Form preview 的 policy 在 page。
  4. **DI 不彻底**：`ServiceGraph.Current` 单例 + `as ServiceGraph ?? _svc` fallback；63 个 nullable 属性 → 356 个 `!`；无 interface、无 scope。
  5. **无模块边界**：82 页同命名空间、120 service 同命名空间；无「每模块 public API」概念。
  6. **无 ViewModel/状态层**：页面私有字段就是状态；不可测；导航参数 = 状态传递。
  7. **无并发模型**：lock 5、Interlocked 2、Task.Run 9；没约定谁在 UI 线程。
  8. **发布不原子**：EnsureCore 逐条写 static 属性（B3①），对锁外读者不是原子。
  9. **模块太大**：`NFStudio.App` 的 page 类仍有 1019/924/881 行。

### C2. 目标架构（一条线，五个层）

```
                 ┌──────────── NFStudio.App (WinUI) ────────────┐
                 │ Pages (XAML + 事件转发) → ViewModels (可测)      │
                 │               ↓ (只调 UseCase/Service)         │
┌────────────────┴── NFStudio.App.Core (domain) ───────────────┐
│ UseCases (typed in → typed out) → Services → typed adapters    │
│ (orders / assembly / delivery / iade / ai / data … 子命名空间) │
└────────────────┬──────────────────────────────────────────────┘
                 │  NFStudio.CoreClient (C ABI, 唯一 extern)
                 ▼
         nf_app_core.dll (Rust core, truth)
```

**边界规则（写成 analyzer/测试，而不是嘴巴说）**：

1. `NFStudio.App/Pages/**` 不可 `using System.Text.Json` / 出现 `JsonObject`（迁完后 = 0）。
2. `NFStudio.App.Core` 不 `using Microsoft.UI.Xaml`（domain 不知道 UI）。
3. `NFStudio.CoreClient` 只有 CoreClient 一个公开类型 + envelope record。
4. 任何页面直接 `_svc.Ensure()` = 0（由 `PageScope.Run` 或 ViewModel 的 `Guard()` 统一处理）。
5. `ServiceGraph.Current` 只允许 `CompositionRoot` / tests 用（用 `InternalsVisibleTo` 或 analyzer）。
6. 模块间调用只经过该模块的 `public sealed record XxxModule` 暴露的接口，不许跨模块摸别人内部。

### C3. DI 的具体升级（三步落地）

1. **接口化**：为高频服务抽 `interface IOrdersService / IDeliveryService / IRecipeCardService / IIadeWorkspaceService …`（只抽 UI 真正调的方法，不要一次性 63 个）。
2. **scope 注入**：`PageScope(ServiceGraph graph)` 由 `MainWindow.Navigate` 传给页面；页面 `OnNavigatedTo` `_svc = e.Parameter as ServiceGraph ?? throw InvalidOperationException(...)`（删 fallback）。
3. **测试替身**：`FakeOrdersService : IOrdersService`；ViewModels 用 fake 可跑单测 → 覆盖「未确认不写」「错误显示」等，不依赖 core/窗口。

### C4. ViewModel 的规范（一个页一个）

```csharp
public sealed class OrderDetailViewModel
{
    private readonly IOrdersService _orders;
    public OrderDetailView State { get; private set; } = OrderDetailView.Loading;
    public void OnLoaded(OrderId id) { ... } // 纯状态更新
    public Task<UiResult<OrderDetailView>> RefreshAsync(CancellationToken ct) { ... }
}
```

- 页面 code-behind 只：控件命名、绑定、`await _vm.XAsync`、把 `viewState` 映射到可视状态。目标每页 code-behind ≤150 行。
- `OrderDetailView` 是 record：`State(enum), Title, Steps(ReadOnlyList<StepView>), Evidence(…), NextAction`。
- 测试：`OrderDetailViewModelTests` 用 fake service → 覆盖 Loading/Loaded/Error/Confirm…。

## D. 功能完整度（把「做完了」变成可数）

### D1. 现状

- 82 页 / 77 导航 / 431 op；49 V6 页只有静态契约，44 个 nav UIA 打开 smoke，25 旧页 smoke（74/82? 部分）。**没有逐页行为断言**。
- `APP_FEATURES.md` 自述 114 feature cell：done 15 / code 92 / author 7。这个账不是 Windows 的，但它说明「什么算完成」不统一。
- 没有 `requirement page ↔ 测试 ↔ op` 的 traceability 表。
- 0 个 NotImplemented / TODO（好）。

### D2. 目标：Feature Ledger v2（每条功能 8 列）

| 列 | 例 |
|---|---|
| `id` | V6-05-can-build |
| `title` | 可满足性预检 |
| `requirement` | 「开跑前回答有没有可行方案」 |
| `page/op` | OrderDetailPage / can-build |
| `status` | done / partial / stub / not-started |
| `acceptance` | 2 条可执行断言（成功/失败） |
| `tests` | `CanBuildTests::...` + UiSmoke 标签 |
| `owner / since` | 谁、那一版 |

- generator：从这个 ledger 算 `status` 摘要；交付门 = 所有 P0 功能 `done` 且每条都有测试引用。
- 三张核心 journey 的 E2E 断言：
  1. 新单 → 交付表 → 输入 → 做法 → 运行 → 产物 → 交付打包/回执；
  2. 从目标倒推 → 候选 → 建单 → 阻断提示 → 修 → 再预检；
  3. 导入旧 IADE → 签名 receipt → 校验/失配提示 → 回滚。
- 每一页的 happy + error 路径各 1 条（不是只有「打开不崩」）。
- 未做的功能必须 `not-started` 显式，不许一个 `not implemented` 都不写就自称完整。

### D3. 覆盖分母（硬门）

- `feature_Ledger 的 done/总数`；Windows 目标功能 = 49 V6 + 33 基线 = 82 页（+ cross-page flows）。
- 每个 op（431）有 documented 标记；`documented:false = 0`。
- 每页：x:Uid 完成；无缺失 handler；有 AutomationProperties；有至少 1 条行为测试/页面。

## E. 状态/数据/失败语义

### E1. 现状

- 状态从 `JsonObject` 的 `state` 字符串取（`Str(doc["state"])`）；无常量/枚举。
- CoreResponse 的 `Result?` + `Error?` 二泛：成功无类型；错误没有分类。
- 失败有 `Err(..)/new CoreError(..)` 两种写法（97 次）。
- 文件数据 + AtomicFile（50 处）是好的；但 **未见 schema 迁移/版本升级** 的系统方案；旧数据读兼容性未测试。

### E2. 目标蓝图（typed & migration）

```csharp
public enum OrderState { Draft, Released, … }
public sealed record OrderView(OrderId Id, string Title, OrderState State, int Revision, string NextActionKey, DateTimeOffset UpdatedAt);
public enum FailureKind { InvalidInput, NotFound, Conflict, Permission, Retryable, Internal }
public sealed record Failure(FailureKind Kind, string Code, string Message, string? Fix, bool Retryable = false);
public readonly record struct Result<T>(bool Ok, T? Value, Failure? Error);
```

- 在 App.Core 加 `Domain/Orders/OrderModels.cs`；`OrderParser.Parse(JsonObject) -> Result<OrderView>`（唯一允许碰 JSON 的地方）。
- UI 不再 `GetValue`；错误按 `Kind` 决定「重试 / 改输入 / 找权限」，不是只贴字符串。
- 每个 domain enum 一张 transition 表；非法 transition → `Failure(Conflict)`；tests：属性测试。
- 版本迁移：`DataMigrator` 读 `schema`；`schema` 缺失/旧 → 迁移测试 fixture（v1→v2）。启动 `Ensure` 前检查并备份。
- 不允许 `!` 越过 domain 不变量 → 由 nullable + parser 保证。

## F. 并发、取消、进程生命周期

**现状（数字）**：44 async void；CancellationToken 7；Task.Run 9；Process 调用 2 处同步读 stdout；曾观测到 3h+ 孤儿 python 进程；App.xaml.cs:114 startup GetAwaiter().GetResult()。

**目标**：

1. `ProcessRunner.RunAsync(psi, ct, timeout) -> Result<ProcessResult, Failure>` 唯一入口；`ProcessRegistry.Track(pid)`；`Dispose` 或关窗 `Kill(entireProcessTree: true)`。
2. 每个页面 `LoadAsync(ct)`：`CancellationTokenSource` 在 `OnNavigatedFrom` `Cancel`；导航之后 stale 回调直接 return。
3. `async void` 归零：事件 → `AsyncCommand`/`SafeAsync`；异常边界一个。
4. `Task.Run` 只用于明确的 CPU/blocking 区；默认 `await`；无 `Thread.Sleep`。
5. **不能**跨线程写 WinUI 控件：用 UI dispatcher 或 viewmodel 更新。
6. 测试：`ProcessRunnerTests`（超时会 cancel+杀）、`NavigationCancellationTests`（离开页面取消）。
7. **孤儿** 例子作为回归：`EnsureProgress.CatalogAsync` 离开页面后的进程结束。

## G. 流畅度与性能

**现状**：无 Windows 实测；perf budget 文档无数据；SR-23 O(n·m) LCS；完整列表 105 条无分页；`Thread.Sleep` UI；startup blocking。

**目标 SLO（建议初始值，量完再调）**：

| 操作 | 目标 |
|---|---:|
| 冷启动到可交互 | p95 ≤ 1.5s |
| 切页（缓存/正常） | ≤ 100ms |
| 列表 1,000 条滚动 | ≥ 55fps；初始加载 ≤ 300ms |
| diff 1MB | ≤ 500ms 或后台 + 进度 |
| 任一 UI 线程同步段 | < 16ms（无 `Thread.Sleep`） |
| 子进程等待 | 默认 timeout + cancel，不阻塞 UI |

**必须做**：

- `Perf/` framework：`Stopwatch` + event id，输出 `perf.json`（每操作 p50/p95/次数）。
- CI microbench：`startup_bench` 已有脚本；接入 pipeline，每 PR 与 baseline 比 >10% 红。
- `WorkbenchCodeOps.DiffLines`：用 Myers diff 或先 sharding；只对 ≤N 行同步；大文件后台。
- `OrdersPage`：`VirtualizingStackPanel`/分页，搜索 debounce；先量。
- warm/cold 状态缓存；navigation cache。

## H. 测试与质量系统（金字塔、coverage、诚实门）

### H1. 现状

- `app/tests` 8,734 tests / 305 files；本机 3h19m→89%（86F/6 skip，被外部重置杀）；约 0.65 test/s。
- Windows tests：8 项目 / 2,310 行 vs 36,190 行 src（6.4% 行数比，非 coverage）。
- 无 C# coverage 数字/门；Dependabot 无 nuget；coverage workflow 不含 dotnet；app-native 30min timeout 只跑 4 个 Windows 静态 pytest 文件。
- UiSmoke 是真实桌面 + fallback 条件绿；一些检查会 SKIP（剪贴板）或随前台被抢失败。

### H2. 目标测试金字塔（具体到层）

| 层 | 内容 | 目标速度 | 占比 |
|---|---:|---:|---:|
| T0 Unit | 纯函数（parser、renderer、validator、state transitions） | <1s 每条 | ~70% |
| T1 Service | fake client / in-memory home 的 App.Core 服务 | <5s 每组 | ~20% |
| T2 Integration | 真 core + 临时 data root（Contract/golden） | 每 group <60s | ~8% |
| T3 UI(ViewModel) | 无窗口的 VM 状态机测试 | <1s 每条 | 新增 |
| T4 UiSmoke | 真窗口，少量关键页/主路径 | 整轮 <5min | ~2% |

- **全量 <10 分钟**：`pytest-xdist -n 8` / 分 group / 将 slow 分到 nightly；默认 CI 只跑 PR 必需集。
- **覆盖率**：`dotnet test --collect:"XPlat Code Coverage"` 或 coverlet；线 ≥80%（逐模块）、branch ≥70%；新建/改动代码 ≥90%；CI gate 只升不降。
- **反例门**：对每个新 gate 写 `gate_counterexample_test`（注入违规必须红）。
- **不静默跳过**：`pytest.mark.skip` 必须带 `reason` 与 tracking id；SKIP>0 要日报。flaky 重试 ≤1 并标 `flaky`。
- **测试命名/结构**：Arrange-Act-Assert；`Should_…_When_…`；fixture：`TempHome` / `FakeCoreClient` / `GoldenFile`。
- **Mutation/property（优秀）**：核心 state machine 用属性测试；每 domain 至少一个「同输入必同输出」。
- **当前 86F 处理流程**：全量重跑拿清单 → 按 file 分桶 → 严重度 → 修/标 skip 带 tracking id → 归档 `pytest-full.log`；才算 0F。

## I. 可观测性与诊断（内部）

**现状**：`StartupDiag` 写本地 crash JSON、Mark 点、轮转 20 个；但无 duration/result 字段；无 correlation；无诊断包导出。

**目标**：

- `Diagnostics.Event(name, data, ms, result)` 结构化事件（JSONL），滚动 50 个文件 × 10MB。
- 每个 op 有 `op id, duration, ok, errorCode`；`runId` 跨一次操作串起来。
- `诊断包 `copy/export`：选最近 N 条 + 版本 + ABI + OS；不泄露 secret（脱敏器 + 测试）。
- `StartupDiag.Mark` 升级成 `Span`；Startup read 从 first frame to interactive。
- 性能与诊断同源：`perf.json`。

## J. i18n / a11y

- **i18n**：resw 2 键 → 主界面 100% `x:Uid`；动态文案统一 `Localization.Get("key")`；`NFSTUDIO_LANG` 决定；简体中文+英文必达；不出现硬编码 CJK（静态 lint）；日期/数字 CultureInfo。
- **a11y**：每页 `AutomationProperties.Name` 已多；补 WCAG 2.2 AA 对照：Keyboard、Focus、Contrast 4.5:1、200% zoom、Not use color only、Screen reader heading。
- **门**：枚举 XAML 静态文本 → 必须配对 resw key；自动检查 font size、对比度（可脚本计算）；UiSmoke 增加 keyboard-only 路径。

## K. 依赖、构建、CI、发布内部一致性

- **依赖**：dependabot 增加 `nuget`；`packages.lock.json`；`dotnet list package --vulnerable --include-transitive` =0；每季度升级；SBOM（`dotnet sbom` 或 CycloneDX）。
- **构建**：`global.json` 钉 SDK；`Directory.Build.props` 统一 analyzer（MinVer?）；`TreatWarningsAsErrors` 已开；加 `Microsoft.CodeAnalysis.NetAnalyzers` 的 CA 规则；`dotnet format --verify`。
- **CI**：app-native 30min timeout 已有；补 coverage job、UI smoke job（或 nightly）、perf job；CI 缓存；失败可复现日志。
- **发布内部一致性**：publish 的 `staging→check xbf→replace` 已有（好）；发版后 `RELEASE-ARTIFACTS` 的 sha 必须对应当前 HEAD；dist 不在 git；有 `ArtifactsManifest.Calculate` 命令。
- **不需要**：签名证书/商店/安装器（外部条件）——本蓝图不把它们当门槛。

## L. 文档、契约、traceability

- `WINDOWS_IADE_ARCHITECTURE.md` 139KB：应该变成 `docs/win/architecture.md` + `docs/win/adr/` 的短篇组合；每篇 ≤ 2 页。
- **数字生成器**：`scripts/windows_docs_stats.py --write/--check` 从代码数页数/导航/测试数；文档里数字用 token → gate。
- README 5 分钟：prereqs / build / run / one test / one UiSmoke / 常见坑。旧的「33 页」「WorkbenchSmoke」立即改。
- 契约：`CONTRACT.md` 515KB → 分 per-domain + generated table；`documented:false = 0`。
- **Traceability**：feature ledger（D2）+ `evidence` 路径；`DEBT_LEDGER` 每行 `status/owner/evidence`（见 N）。

## M. 安全工程（内部）

- 现状：SR-01/02/04/03/07/08/09/16 已修；**SR-05/06/10/11/13/17/18/19/20/21/22/23/24/25 未逐条关**；SecurityService 的 Allow/Redact/Scan 是 demo；日志脱敏未接；私钥 ACL 部分；无 NuGet 漏洞门。
- 优秀线：每条 SR 只剩 `fixed(evidence)` 或 `accepted(owner,reason,expiry)`——无第三种。
- 关键靶：SR-11 ACL（Windows 密钥 ACL 审计）、SR-10 把 SecurityService 标为 demo 或实现为真控制、SR-13 脱敏进日志、SR-18 锁 fail-closed、SR-23 diff 算法、SR-24 catch 清单。
- 测试：`app/tests/test_windows_security_*.py` + App.Core.Tests 回归；每次修复必须附一个能复現原漏洞的 test。
- 密钥：不引入外部签名证书；内部只做 `key file ACL + 回执公钥信任`。

## N. 风险台账、变更管理、反例红队

- `DEBT_LEDGER` 是 2026-12-21 的全 open 快照 → 必须升级为 `risk.json`（schema）：`id, severity, found_at, commit, status, own, evidence, deadline, accept_reason`。
- 每轮修复：在同一个 PR 改 ledger + test + doc；`run_gates` 检查 `status=fixed ⇒ evidence 文件存在且含 `commit`；`accepted` ⇒ owner+deadline。
- **ADR**：每个架构改变（ServiceGraph 的注入、typed model、取消、数据根）一篇 ADR。
- **变更大小**：一个 PR 一个主题、≤400 行 diff（理想）；跨模块拆分；commit message 说动机/风险/回滚。
- **反例红队**：每个 gate 一个 `broken_example` 测试；每季度把显式违规放进 sandbox 分支确认门变红。

## O. 分阶段路线（0→90 天）与退出标准

### Phase 0（0–3 天）：先把「真假」分开
- 重跑全量 pytest → 拿 86F 清单 → 分桶；修/标 skip。
- 给 `pytest-xdist` 或 group 脚本；目标是「全量 <30min」（先不奢求 10）。
- `GATES.json` head 校验脚本；`doc numbers` 生成；`README` 33→82 立刻修。
- 调 `quality_ratchet`：空 catch 全形式；用 `!` gate；`async void` 语义。

### Phase 1（1–2 周）：质量系统可信
- C# coverage 数 + 阈值；NuGet dependabot/lock/vuln。
- gate 反例自测 3–5 条；GATES head==HEAD 进 CI。
- 进程/取消：加 `ProcessRunner` + `CancellationToken`，修孤儿；删 startup `GetAwaiter().GetResult()`。
- 删 `Thread.Sleep`（CopyAddress 改 async）。

### Phase 2（3–6 周）：架构地基
- typed DTO：`OrderView/…` records & parser；UI 的 JsonObject 归零（分模块）。
- ViewModel 层：先从 Orders/OrderDetail/Workbench 三页做；页面 ≤150 行。
- 拆 `EnsureCore`、`OnAdeApply`、`Display`；名字/命名空间模块化。
- `ServiceGraph` interface + scope + 去 fallback；`Ensure`→`ServiceGuard`。
- i18n 主界面 100% `x:Uid`。

### Phase 3（6–12 周）：优秀线
- 性能 SLO（startup/paging/list/diff）+ CI microbench；`DiffLines` 换算法。
- 逐页行为断言（至少 happy+error per page）与 feature ledger。
- 可观测结构化事件/诊断包；WCAG AA 对照；文档拆分。
- SR 全部 fixed/accepted；DEBT ledger structured；季度反例红队。

### 退出标准（Day 90 可复跑的判据）
- `pytest app/tests` 0F <10min；C# coverage line ≥80% branch ≥70%。
- `async void = 0`、`! = 0`、空 catch = 0、成员块 >100 = 0。
- `GATES.head == HEAD`；doc numbers generator check pass。
- 0 个未 owner 的 SR；所有 fixed 带 test。
- 有 startup / page / list / diff 的 p95。
- i18n 主界面 100%；a11y 自动门绿。
- 逐页行为断言 ≥1/页；feature ledger 可算「done」比例。

## P. 度量面板（每周看一次就够）

| 指标 | v1 值 | 目标 |
|---|---:|---:|
| 全量 pytest 时长 | 3h19m（89% 中断） | <10m |
| F / skip | 86 / 6（未终） | 0 / 可数带 id |
| C# coverage | 无数据 | line 80 / branch 70 |
| 最大成员块 | 165 | ≤60 |
| 成员块 ≥60 | 26 | 0 |
| async void | 44 | 0 |
| ! | 356 | 0 |
| 空 catch | 6 | 0 |
| CancellationToken | 7 | 每个 long op 有 |
| GetAwaiter().GetResult() | 5 | 0 |
| JSON 直用（UI） | 2,305 | 0 |
| x:Uid | 0（pages） | 100% 主界面 |
| GATES.head | 5ab6cba（旧） | == HEAD |
| doc numbers | 错（33→82） | generator |
| NuGet audit | 无 | 0 vuln |
| SR open | 10+ | 0（fixed/accepted） |

## Q. 局限

- 未知：Rust core/Python CLI 的 288k 行内部质量——只做了规模统计，未深挖；需独立审计。
- 未用 Roslyn 做圈复杂度；成员块大小是遮罩 brace 扫描的近似。
- 86F 为 89% 时点计数；最终待重跑。
- 所有日期与数字是 2026-12-22 深夜快照。
