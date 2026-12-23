# Windows IADE · 内部工程全维度卓越蓝图（2026-12-22）

> 前三篇分别：UI/UX、外部产品就绪、内部构建合格线、优秀线差距。这一篇按你的话「把最底层做好、足够干净、没有冗余、划分细致、每一块清晰，以后维护不费力」——覆盖**代码质量 / 架构 / 功能完整度 / 流畅度 / 真实性能 / 数据与状态 / 测试 / 构建 / 可观测 / 文档 / 能力度量**。
> 结论：**底层并不干净。** 不是「有点乱」而是「边界是约定，不是编译器与结构」。
> 基线 HEAD `2fb58146c`。所有数字为本轮实测；没测的就写「无数据」。

## 1. 全图层：谁写了多少、复杂在哪（实测）

| 层 | 文件 | 行数 | 备注 |
|---|---:|---:|---|
| Rust core `app/core/src` | 173 .rs | **123,893** | 真正业务内核心 |
| Python CLI `app/cli/nf_app` | 325 .py | **164,714** | CLI 面 |
| `NFStudio.CoreClient` | 1 .cs | 140 | P/Invoke C ABI |
| `NFStudio.App.Core` | 120 .cs | **11,198** | 服务/纯逻辑 |
| `NFStudio.App`（WinUI壳） | 96 .cs + 82 页 .xaml | **24,636 .cs + 4,563 xaml** | 页面/交互 |
| Windows tests | 8 项目 / 8 .cs | 2,310 | 只有 2,310 行 |
| `app/tests` | 305 文件 | 10.1MB | 8,734 tests（全量 3h19m 89%，86F） |

两个一眼可见的问题：**UI 层 24.6k 行 > App.Core 11.2k 行**（壳比领域服务还重两倍）；**测试 2,310 行 vs 36,190 行 C# 源**（6.4% 行数比，粗代理；无 coverage 数）。
另外 core+CLI 有 ~288k 行——这片「最大的地基」本轮未深挖（应单独审计），本篇只对 Windows C# 面负责。

## 2. 代码质量（逐条可修）

| # | 问题 | 证据 | 严重 |
|---|---|---|---|
| CQ-1 | 巨型成员 | 遮罩 brace 扫描：**165 行** EnsureCore、143 行 OnAdeApply、116 行 FormPreviewPage.Display、88 行 RunAssemble、85 行 BuildAddressStore；**≥100 行 3 块、≥60 行 26 块** / 2,347 成员块 | S1 |
| CQ-2 | async void 44 个 | 已 try/catch 是止血不是设计；不能泄漏异常也不能取消 | S1 |
| CQ-3 | 356 个 !（null-forgiving） | 大多 `_svc.X!`；Nullable 开着但被自己关掉 | S1 |
| CQ-4 | 无取消体系 | `CancellationToken` 仅 7 次；`Task.Run` 9；无 CancellationTokenSource 约定 | S1 |
| CQ-5 | 启动阻塞 & 同步等待 | 5 处 `.GetAwaiter().GetResult()`；App.xaml.cs:114 `RedirectActivationToAsync(...).GetAwaiter().GetResult()` | S1 |
| CQ-6 | UI 线程 sleep | `Thread.Sleep` 2：AppServices.cs:90（slow 模拟）+ OrderDetailPage.xaml.cs:74（本轮 CopyAddress 120×3ms，我加的债） | S2 |
| CQ-7 | 空 catch 守卫不完整 | ratchet 只数无参 `catch {}`（5）；全量含带参/多行为 6 → 1 类漏网；另有 202 个 `catch (Exception)` 需有边界策略 | S1 |
| CQ-8 | Stringly-typed JSON 是主界面语料 | `JsonObject` 2305 次、`JsonNode` 192、`GetValue<` 276、`new CoreError` 97；状态是 `Str(doc["state"])` 字符串 | S0 架构级 |
| CQ-9 | 104 次手写 `_svc.Ensure()` | 同一横切关注被复制 104 处；每个 handler 先自己检查服务 → 遗忘就是空引用 | S1 |
| CQ-10 | 无统一错误模型 | `CoreResponse` 里 `Result?` + `Error?`；catch(Exception) 202；错误没有分类/可恢复性/trace 字段 | S1 |
| CQ-11 | 依赖静态门面残留 | `AppServices` 63 个静态转发仍 public；`ServiceGraph.Current` 静态 fallback（`as ServiceGraph ?? _svc`）；不是可替换的 DI | S1 |
| CQ-12 | 跨文件复制 | 8 行窗口重复块 27 / 18,515 个指纹（约 0.15%，低）；说明前面的 PageUi/CallOp/CoreOps 去重有效，剩余不是大规模复制 | 低（好消息） |
| CQ-13 | 无 TODO/FIXME/HACK | 0——但账本用口头/REMEDIATION | 注意台账别变旧 |

## 3. 架构：边界方向与真正的裂缝

**向对的：** Rust core 是业务真源 → C ABI → CoreClient → App.Core services → ServiceGraph → pages；本轮把 pages 的 AppServices 引用降到 0，ServiceGraph 从转发门面变成真实存储（63 属性）；页面拆了 partial。

**还没对（从优秀线看是硬伤）：**

1. **JsonObject 横穿全部边界**（CQ-8）。所谓 service 层没有类型化 domain model：UI 拿到 `JsonObject` 后自己 `S()/GetValue` 解析。状态机的「状态」是世界字符串；拼错一个字段编译通过。这是「底层干净」的第一大敌。
2. **横切关注没有层**：`_svc.Ensure()` 104 次、`try/catch + ReportUiException` 44 次、`IsEnabled/StatusText` 各页复制；这些应该是一个中间层（decorator / interceptor / view model base），不该每页手写。
3. **业务决策漏进 UI**：143 行 OnAdeApply 同时管路径判定、读文件、diff、历史栈、状态文案；`FormPreviewPage.Display` 116 行要「格式 → 字段 → 文本」。UI 不是表示层。
4. **依赖注入不彻底**：`ServiceGraph.Current` 仍是全局单例 + static fallback + 63 个 nullable 属性（`!` 356 的直接来源）。缺「scope/生命周期」概念；无 interface，无法替身，测试只能真服务。
5. **没有 feature/module 边界**：82 页平铺在 Pages 一个命名空间，所有服务平铺在 App.Core 一个命名空间。模块（Order/Assembly/Delivery/Iade/AI…）没有目录/命名空间/生命周期边界。
6. **没有 ViewModel/状态层**：页 `_...` 字段就是状态，导航即构造、离开即丢；无单一状态根、无可测 reducer；跨页共享靠导航参数与静态。
7. **并发模型缺位**：`lock` 5 次、`Interlocked` 2、`ConcurrentDictionary` 0；没规定哪些在 UI 线程、哪些后台；Task.Run 只有 9 次（这轮加 2 个 async loader）。
8. **功能策略（tier）与 Windows 面脱节**：FeatureGate/FeaturePolicy 是 APP 体系；真实 Windows 页面不看见权限/能力策略该在哪层。（需核对，不做结论）
9. **核心体积**：Rust 123,893 行 / Python 164,714 行，是 C# 的 5 倍。它不是「一块块很清晰」——这轮未深挖，必须独立做 module ownership 审计。

**建议目标架构**：`UI(page) → ViewModel(可测,无 Ui 类型) → UseCase/Domain(typed) → CoreClient(现有 C ABI)`；`ServiceGraph` 由 composition root 提供 interface，scope 与生命周期显式；所有 `Ensure` 移入一个 `ServiceGuard` 装饰器；所有 `JsonObject` 在 CoreClient→Domain 边界一次性映射为 record，UI 不再碰 JSON。

## 4. 功能完整度

- 页面 82 / 主导航 77 / op 431；V6 49 页只有静态契约 + 44 个导航 UIA 打开 smoke + 25 个旧页 smoke；**没有逐页行为断言**。
- `app/docs/APP_FEATURES.md`（生成物）自述 **114 个 feature cell：done 15 / code 92 / author 7 / todo 0**——它自己说只有 15/114 完成（且不是 Windows 专属账本），如果这是「全部功能」的真源，**不完整是文档承认的事实**。
- 无「page ↔ requirement ↔ test ↔ op」的 traceability 表：要证明「功能完整」只能靠读 139KB 的架构文档。
- UI 页面背后该有的状态机（新单→输入→做法→运行→产物→交付）是跨页/多服务拼出来的；没有一份「主路径/异常路径」的清单和对应断言。
- 优势：0 个显式未实现/NotImplemented 标记（grep 未命中），无 TODO；说明「已写的都实现了」；不代表「需求覆盖面已完整」。

优秀线：每个功能有 ID、验收标准、至少一条 happy path + 一条失败 path 自动化断言、可盘点覆盖率；有 feature flag 与「完成」统一判据。

## 5. 用户使用流畅度 & 实际性能

**没有一条 Windows 的实测性能数字**：startup_bench.ps1 存在但没看到结果；PERF_BUDGET 是口径；UiSmoke 只测「打开不崩」。

已知的风险点（静态+实测）：

- **启动**：App.xaml.cs:114 同步 `GetAwaiter().GetResult()` 等 `RedirectActivationToAsync`（首屏之前）。
- **取消**：`LoadCatalogAsync`/`LoadDraftsAsync` 没 token；切页/关窗不取消；曾观察到 `nf.py combine workbench catalog` 子进程 3h+ 孤儿。
- **UI 重活**：SR-17 的同步重活只修了两页；SR-23 `WorkbenchCodeOps.DiffLines` 仍是 O(n·m) 整表 LCS，在 UI 线程对任意大小文件调用。
- **长列表**：Orders 有 105 条时 UIA 慢到需要 FindAll fallback；无分页/虚拟化/搜索索引。
- **睡眠**：`Thread.Sleep` 2 处（含我刚加的 UI 线程重试）；44 async void 无取消。
- **性能预算不存在于门**：无 perf benchmark CI、无 p50/p95、无内存。
- **量**：pytest 0.65 test/s (8,734 个 3h19m 89%)；UiSmoke 一轮 ~15 分钟（本轮实测多次）；开发反馈环极长。

优秀线：定义 SLO（cold start p95 < X ms、切页 < 100ms、1000 条列表 < 200ms、diff 1MB < 500ms）；每个 PR 跑 microbench；回归 10% 阻断；UI 线程不许 >16ms 的同步段（可用工具核查）。

## 6. 数据 / 状态 / 失败语义（底层中的底层）

- 数据是文件；`AtomicFile.WriteAllText` 有（50 处替换）；但**没有 schema 迁移/版本升级路径**的系统方案（数据根内 JSON 的 updater 没见）。版本升了旧数据能读吗？没有测试。
- 失败语义不统一：`CoreResponse.Ok?` + `Error?`；有些段落返回 `Err(...)`，有些直接 `new CoreError`；无「可重试/需人确认/缺输入」结构化类型。
- 无 idempotency/去重规范写进接口（部分确认框只在前端）。
- `!` 356 与 `Ensure` 104 是数据不变量没有 typed proof 的症状。

优秀线：每个持久化对象有 schema version/migration + 读兼容测试 + 坏文件恢复；每个 state 迁移有 invariant；所有外部入口 typed + validated。

## 7. 测试与质量系统（最不「优秀」的一环）

- 8,734 tests → 3h19m 89% → 86 F / 6 skip → 被 PTC 重置终止，无 summary；0.65 test/s。
- 测试代码 2,310 行 vs 36,190 行源；无 C# coverage 数；coverage workflow 不含 dotnet。
- 依赖：Dependabot 无 nuget；无 lockfile 证据；无 SBOM/漏洞跑出 0 的证据。
- 假绿：UiSmoke 条件绿、ratchet 形式化、GATES.json 头 5ab6cba ≠ HEAD、DEBT_LEDGER 全 open、doc numbers 手写（README 33 vs 82）。
- 无 per-page 行为断言；无 performance gate；无 mutation/property test。

## 8. 可观测 / i18n / a11y / 文档（内部仍有债）

- 可观测：StartupDiag 本地 crash 日志（有轮转 20 个）；无结构化 event/时长/结果；没有 correlation id。
- i18n：resw 2 键；页面 x:Uid 0；多数 UI 文案硬编码在 XAML/CS。
- a11y：AutomationProperties 多，但无 WCAG 对照表；无对比度/焦点顺序/zoom 200% 自动检查。
- 文档：139KB WINDOWS_IADE_ARCHITECTURE；README 33→82 错；GATES head 旧；没「5 分钟跑起来」；ADR/README 的验证命令还有旧 WorkbenchSmoke 名。
- 依赖方向文档/架构图：架构文档在，但没人用它当 lint（例如页面不能碰 JsonObject 这条）。

## 9. 「最底层做干净」的 20 步路线（推荐顺序）

1. 拿全 86 F，清零；全量 <10 分钟（分片/剔除 slow）。
2. C# coverage + 阈值（先 60→80）；NuGet Dependabot + lock。
3. 诚实门：所有空 catch 形式、GATES.head==HEAD、doc numbers generator、反例自测。
4. 类型化：CoreClient 边界做 DTO record；删 UI 的 2305 个 JsonObject 直接使用（分阶段）。
5. 加 ViewModel/UseCase 层；页面只绑定；`Ensure` 归入拦截层。
6. 最大块拆分：EnsureCore 165 → ≤60；OnAdeApply 143 → 用例 + 纯函数；Display 116 等。
7. 删 44 async void → Task + exception boundary；全部 long op 加 CancellationToken。
8. 进程管理：登记/取消/关窗 kill；修孤儿；加测试。
9. 消 .GetAwaiter().GetResult()、UI Thread.Sleep；把 CopyAddress 重试改 async。
10. 压 `!` 356 → 0；用 pattern/guard。
11. 状态机 typed enum + invariant tests（order states、form states）。
12. 迁移/版本/坏文件恢复测试。
13. 模块边界 lint：pages 不直接 JsonObject、不直接 static Current。
14. 性能基线 + SLO + CI 回归。
15. 逐页行为断言 + 主路径/失败路径 golden。
16. i18n x:Uid 100%、硬编码文案 lint；a11y 自动检查。
17. 结构化本地事件/复现包。
18. 文档生成数字 + 5min 上手；删旧的 33 页。
19. DEBT_LEDGER 结构化（status/owner/evidence）与审计 status 对齐。
20. 每季度「反例红队」：往每个门里放违规，确认能红。

## 10. 优秀线的一句话

**「底层干净」不是没有 165 行的方法，而是：没有一条可能的坏状态能靠人记来防——类型、边界、取消、测试、度量、生成器彼此扣住。** 现在我们有纪律、有审计、有门，但门有假绿、边界是约定、度量是空白。抬到优秀线，先让「被证明」替代「我认为」。

## 11. 局限

- 本轮没有调用 Roslyn analyzer；成员块是遮罩 brace 扫描（约）；行数比不是 coverage。
- Rust core 与 Python CLI 未做深挖（体量 288k 行，本轮不算）。
- 86F 是 89% 时点计数（最终未知）。
