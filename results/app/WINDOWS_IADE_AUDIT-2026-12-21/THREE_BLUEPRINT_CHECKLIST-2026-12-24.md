# Windows IADE · 三份内部工程蓝图逐项核验（只读审计）

- 日期：2026-12-24（快照窗口 22:57–23:20 +08:00）
- Timeline：tree-9feff3696d8fd064 · tasks=bp-v1-audit,bp-v2-audit,bp-v3-audit
- 审计对象：`results/app/WINDOWS_IADE_INTERNAL_ENGINEERING_BLUEPRINT-2026-12-22.md`（v1）、`...-v2-2026-12-23.md`、`...-v3-2026-12-23.md`；对照 `results/app/WINDOWS_IADE_UX_REVIEW-2026-12-22.md` 与当前 `app/windows/**`、`app/tests/**`、`scripts/**`、`.github/**`、`results/app/**` 状态。
- 方式：只读审计。未改任何代码、baseline、threshold、GATES/SELF_AUDIT、conftest、tests list；未 commit；只新增本文件。
- 并发说明：审计开始时 git HEAD=12aa6ccd4；审计中并行会话提交了 b04728e89（Candidates/ComboWorkbench typed VM），工作区另有约 82 条并行未提交路径（i18n/UX 清理、MainWindow 调整），并新出现 `app/tests/test_windows_ux_terms.py`。下文数字是这一时间窗内的测点；HEAD 已移动，**任何需要按 HEAD 对齐的门（GATES/SELF_AUDIT）不能用更早的绿来代替**。
- 棘轮 baseline 文件 `results/app/WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json` 的 generated_at=2026-12-24T14:45:11Z（22:45 +08）、head=97a52760b；本报告 --check 以该 baseline 为准（只比数字，不比 head）。

## 0. 本次实际复跑的证据（命令与结果）

| # | 命令 | 结果 | 说明 |
|---|---|---|---|
| 1 | `python scripts/windows_internal_quality_ratchet.py --check` | exit 0：WINDOWS QUALITY RATCHET: ok (20 metrics <= baseline) | 快照时 20 项全部 <= baseline；见 §P 表 |
| 2 | `python -X utf8 -m pytest app/tests -k test_windows -q` | **143 passed, 1 failed**（40.91s） | 唯一失败：`test_windows_gates_freshness.py::test_gates_freshness_green_blocking`（GATES/SELF_AUDIT head=b8d1e8e ≠ git HEAD=b04728e；issues 列出 stale GATES.head/ SELF_AUDIT.head）。当时收集 26 个 test_windows 文件 |
| 3 | `MSBuild.exe app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` | **exit 0**，CoreClient→App.Core→App 三个程序集生成，0 error（minimal 无 warning 行） | 快照窗口内；之后并行改动未再次完整构建 |
| 4 | `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release` | exit 0，末行 PASS: … | Program.cs 已接线 ProcessRunnerTests/DiagnosticsTests/OrderDomainTests/OrderViewModelTests/OrderDetailDisplayTests/ObjectModelerDomainTests/DatasetViewTests/DiffViewTests/FormTemplateViewTests/ComboWorkbenchViewTests/CandidatesViewTests |
| 5 | `python scripts/windows_docs_stats.py --check` | exit 0：WINDOWS DOCS STATS: ok；同时给出 1 条 advisory | README 的「Windows 静态门」命令漏列 14 个 test_windows 文件（advisory，不是错数字） |
| 6 | `python -X utf8 -m pytest app/tests/test_windows_ux_terms.py -q` | 5 passed（2.15s） | 这是审计进行中并行会话新增的 UX P0-1 静态门，未进入 #2 的 26 文件运行 |
| 7 | 归档全量日志 `.nf-logs/win-audit-2026-12-21/pytest-final-full4-inproc.log`（21:48） | **49 failed, 8753 passed, 6 skipped, 3 warnings in 1762.35s (0:29:22)** | 本轮未重跑全量；这是当前可得的最近全量真值。失败集中在 e2e 性能预算、生成物一致性、gates freshness 等 |
| 8 | 归档性能子集 `.nf-logs/win-audit-2026-12-21/pytest-perf19-after-inproc.log` | **17 failed, 2 passed in 184.85s** | 含 `test_windows_gates_freshness` 与多项 v6/v7 perf budget |
| 9 | `python -X utf8 scripts/windows_gates_freshness.py --check --json` | ok=false: git_head=b04728e8…，gates_head=self_audit_head=b8d1e8e…；gates_present=QA0..QA8 9 个，open_items=S3,S15,S19 | G-06 验收不通过 |
| 10 | `python -X utf8 scripts/windows_risk_ledger.py --check --json` | ok=true，issues=[]；total 36：fixed 19 / accepted 14 / open 3 | 3 个 open=SR-12、SR-23、SR-25，owner 均为 lead |

状态图例：**implemented** = 验收条件在本次证据下满足；**partial** = 有落地/有下降但验收未达；**missing** = 未做或无证据。文中 `:` 后数字为本次实测/快照；v1 数字来自 v1 文档。

---

## A. v1 蓝图（2026-12-22）逐项

v1 本身没有工单号。它的可核验面 = §1 规模表（7 层）、§2 的 CQ-1..CQ-13（13 条）、§3 的 9 条架构裂缝、§4–§8 章节判断、§9 的 20 步路线、§10–§11。按「13 个 CQ + §3 有结论的 8 条裂缝」计恰好 **21 项**（§3-8 原文明说「需核对，不做结论」，仍在下表列出）。

### A1. §1 全图层（信息性；度量已漂移）

| 层 | v1（2026-12-22） | 本次快照（2026-12-24） | 状态 |
|---|---|---|---|
| Rust core `app/core/src` | 173 .rs / 123,893 行 | 本轮未重测、未深挖（v1 §11 亦声明未深挖） | missing（证据未更新；范围外） |
| Python CLI `app/cli/nf_app` | 325 .py / 164,714 行 | 同上，未深挖 | missing（范围外） |
| `NFStudio.CoreClient` | 1 .cs / 140 行 | **1 .cs / 180 行**（ratchet layers；另 FailureKind/Retryable 已加） | 已重测 |
| `NFStudio.App.Core` | 120 .cs / 11,198 行 | **164 .cs / 18,799 行**（含 7 个 Domain 新目录） | 已重测（变大：typed model/VM） |
| `NFStudio.App`（WinUI） | 96 .cs / 24,636 行 + 82 xaml / 4,563 行 | **99 .cs / 23,856 行**；pages 82、xaml_files 84（docs stats）；XAML 行数未重测 | 已重测（略小） |
| Windows tests | 8 项目 / 8 .cs / 2,310 行 | 8 个项目（docs stats）；tests 目录下 .cs **5,174 行**（含 App.Core.Tests 的多份新测试类与 6 个 smoke；口径不含 bin/obj） | 已重测（2.2×） |
| `app/tests` | 305 文件 / 8,734 tests；全量 3h19m 到 89%（86F/6skip） | **326 个 test 文件**；最近全量收集约 **8,808**（8753+49+6；collect-order 8,809 行含表头）；全量 **29m22s / 49F / 6skip** | 已重测（多了 74 个 test，有改善但仍红） |

判断：规模失衡仍存在（UI 23,856 > Core 18,799，约 1.27×，v1 为 2.2×）；测试/源比从 6.4% 行数比升到约 12%。**partial**。

### A2. §2 代码质量 CQ-1..CQ-13

| 编号 | v1 断言 | 状态 | 当前证据（2026-12-24 快照） |
|---|---|---|---|
| CQ-1 | 巨型成员：165/143/116 行；≥100 3 块、≥60 26 块 | **partial** | ratchet：max **123**（`NFStudio.App/AppServices.cs:138 BuildServiceCatalog`），≥100 **1**，≥60 **21**，成员块 3,800；140→…仍有 88/87/76 行块（top 12 见 baseline）。未到硬线 ≤100（仍 1 块 123 超）、优秀线 ≤60。证据：`results/app/WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json` metrics.members |
| CQ-2 | async void 44 | **partial** | 源码仍有 **43** 个 `async void`，全部是 WinUI `On*(object, *EventArgs)` 事件签名；ratchet 的 `async_void`（非事件口径）**0**；`test_windows_quality_ratchet.py::test_async_void_handlers_are_guarded` 通过（ReportUiException 出现 47 次 ≥ 43 handlers）。无 AsyncCommand/SafeAsync（grep SafeAsync=0） |
| CQ-3 | `!` null-forgiving 356 | **partial** | 棘轮 `null_forgiving`（只数 `!.`）**0**；`NullGuardExtensions.Require<T>()` + Nullable enable + TreatWarningsAsErrors 编译 0 warning。**但另有 36 处 `)!`/`]!` 形式的 null-forgiving 未被口径统计**（如 `ProductionOrderService.cs` 5、`PortableService.cs` 4、`WorkbenchPage.xaml.cs` 3：`Path.GetDirectoryName(path)!`）；所以「全量 null-forgiving = 0」不成立 |
| CQ-4 | 无取消体系：CancellationToken 7、Task.Run 9、无 CTS 约定 | **partial** | CancellationToken **10**、Task.Run **8**；`AppServices.EnsureAsync(ct)`（commit 398133d84）与 `ProcessRunner.RunAsync(ct,timeout)`；但 `Pages/*.cs` 里 `CancellationTokenSource` **0**、`OnNavigatedFrom` 仅 2 处 → 无页面级取消惯例 |
| CQ-5 | 5 处 `.GetAwaiter().GetResult()`；App.xaml.cs:114 启动阻塞 | **partial** | 仍 **2** 处：`NFStudio.App/App.xaml.cs:133`（`RedirectActivationToAsync(...).GetAwaiter().GetResult()`，启动/双实例重定向路径）与 `NFStudio.App.Core/ProcessRunner.cs:66`（同步桥 `Run`）。v1 的 5 处已减 3 |
| CQ-6 | UI 线程 `Thread.Sleep` 2 处（AppServices slow 模拟、OrderDetail CopyAddress） | **partial** | 仍 **1** 处：`NFStudio.App/Pages/OrderDetailPage.Panels.cs:114 Thread.Sleep(120)`（剪贴板重试在 UI 线程）。AppServices slow 模拟改成 `token.WaitHandle.WaitOne(slowMs)`（可被取消等待） |
| CQ-7 | 空 catch：无参 `catch {}` 5，全形式 6；另 202 个 `catch (Exception)` 需边界策略 | **partial** | 空 catch（含带参空块）棘轮 **0**（`test_empty_catch_ratchet` 旧门 ≤5，新棘轮 0 更严）；`catch (Exception…)` 仍 **226** 处未系统化边界。 |
| CQ-8 | JsonObject 横穿边界：JsonObject 2305 / JsonNode 192 / GetValue< 276 / new CoreError 97 | **partial** | 全网 **JsonObject 1,860**（UI `NFStudio.App` **1,017**、App.Core 837、CoreClient 6）、JsonNode **176**、GetValue< **252**、new CoreError **93**。新增 7 个 typed Domain 目录（Orders/Candidates/ComboWorkbench/Dataset/Diff/FormTemplates/ObjectModeler），但 50 个 Pages/*.cs 仍 `using System.Text.Json` |
| CQ-9 | 104 次手写 `_svc.Ensure()` | **partial** | ratchet `ensure_calls`（`_svc.Ensure()`）**102**。无 ServiceGuard/decorator；页面仍在各 handler 里自取 `_svc.X`（`Require()` 抛错或判空） |
| CQ-10 | 无统一错误模型：`CoreResponse` Result?+Error?；错误无分类/可恢复性/trace | **partial** | `NFStudio.CoreClient/CoreClient.cs:9-46` 新增 `FailureKind {…}` 与 `Retryable`（Kind 由 code/exit 推断）；CoreResponse 仍是 `(bool Ok, int Exit, JsonNode? Result, CoreError? Error)`；无 trace/correlation；页面 29 行引用 Kind |
| CQ-11 | 静态门面：AppServices 63 静态转发；ServiceGraph.Current fallback；不是可替换 DI | **partial** | AppServices 静态属性已是只读转发（`ServiceCatalog`/`Volatile`，ADR-0001）；`ServiceGraph.Current` 仍存在于 src（匹配行：MainWindow 78、AppServices 65、其余页面少量，合计约 234 行匹配）；82 个页面 `e.Parameter as ServiceGraph ?? _svc` fallback 仍在；接口只有 `IOrdersService`、`IAiProvider` |
| CQ-12 | 跨文件复制低（8 行块 27/18,515 指纹 ≈0.15%） | **missing（无新度量）** | 本轮没有重新计算指纹；v1 原判为低优先利好消息，无新证据 |
| CQ-13 | 无 TODO/FIXME/HACK | **implemented** | ratchet `todo_markers` **0** |

### A3. §3 架构：九条裂缝

| # | 裂缝 | 状态 | 证据 |
|---|---|---|---|
| §3-1 | JsonObject 横穿全部边界，无 typed domain model | **partial** | 见 CQ-8：7 个 Domain 包（含 parser/record/VM）已落地；UI 侧 JsonObject 1,017、GetValue< 199 仍存，50 个页面仍 STJ |
| §3-2 | 横切关注没有层（Ensure 104、ReportUiException、IsEnabled/StatusText 复制） | **partial** | Ensure 102；ReportUiException 47 处；未见 `ServiceGuard`/VM base 统一层 |
| §3-3 | 业务决策漏进 UI（OnAdeApply 143 行、Display 116 行） | **partial** | `WorkbenchPage.Ade.cs:79 OnAdeApply` 已 17 行但只是转调 `ApplyAdeSelectedNode()`（:146，**91 行**，仍在 UI partial）；`FormPreviewPage.xaml.cs:148 Display` 10 行但 `RenderItems`（:184）**71 行**；grep 无 `AdePathPolicy`/`AdeArtifactApplier`/`AdeApplyCoordinator`/`FormPreviewRenderer`/`PreviewViewModel`，无对应 ≥4 单测 |
| §3-4 | DI 不彻底：Current 单例 + static fallback + 63 nullable + 无 interface/scope | **partial** | 见 CQ-11；接口 2 个；82 页用导航参数注入但带 fallback；无 PageScope 类型 |
| §3-5 | 无 feature/module 边界：82 页平铺，服务平铺 | **partial** | `NFStudio.App.Core/Domain/` 7 个目录；其余 164 个 Core .cs 仍平铺；未见每模块 public sealed 接口边界（*Module record 2 处，非统一边界） |
| §3-6 | 无 ViewModel/状态层 | **partial** | 10 个 *ViewModel*.cs（Orders、Candidates、ComboWorkbench、Dataset、Diff、FormTemplates、ObjectModeler、OrdersGoal、OrderDetailPanels）；82 页中多数仍直接 code-behind；Order VM 有 4 态测试 |
| §3-7 | 并发模型缺位：lock 5、Interlocked 2、ConcurrentDictionary 0、Task.Run 9 | **partial** | Task.Run 8、CancellationToken 10；ProcessRunner/Registry 提供进程并发约束；无页面级 CTS；未重数 lock/ConcurrentDictionary |
| §3-8 | 功能策略（tier）与 Windows 面脱节（需核对，不做结论） | **missing（未核对）** | 本轮未发现 FeatureGate/FeaturePolicy 接到 Windows 页面的证据；v1 自述不做结论 |
| §3-9 | 核心体积 288k 行未深挖，需独立 module ownership 审计 | **missing（范围外）** | 本轮未做；v1 §11 同 |

### A4. §4–§8 章节判断

| 章节 | 判断 | 状态 | 证据 |
|---|---|---|---|
| §4 功能完整度 | 82 页/77 导航/431 op；V6 49 页只有静态契约+UIA 打开 smoke；无逐页行为断言；APP_FEATURES 114 格 done 15/code 92/author 7 | **partial** | docs stats pages=82、main_window_buttons=77、nav_targets=76；CoreOps.g.cs **431** 常量；`app/docs/APP_FEATURES.md` 仍「done 15 / code 92 / bounded 0 / author 7 / todo 0」；新增 `test_windows_v6_page_behaviors.py`（静态锚点，非 UIA/行为）；feature ledger 82 行全 partial、done 0。本轮未重跑 UiSmoke |
| §4 无 traceability / 状态机 / 未实现标记 | 无 page↔requirement↔test↔op 表；无主/异常路径清单；0 NotImplemented | **partial** | `WINDOWS_IADE_FEATURE_LEDGER-2026-12-24.json` 8 列 82 行（id/title/requirement/status/owner/evidence/test/notes），requirement 文案是每页通用的「页面应有可复跑行为锚点」，非需求级；状态机只有 Orders typed `OrderTransitions`；NotImplementedException=0 |
| §5 流畅度/性能 | 无 Windows 实测；startup 阻塞；取消缺；O(n·m) LCS；105 条列表无分页；Thread.Sleep；perf 不进 CI | **partial** | 只有 `WINDOWS_IADE_PERF_SLO-2026-12-24.json` 的 core 启动 ABI：p50 10.4ms/p95 11.6ms（budget 200ms），实测于 12-23；`windows_startup_bench.py --check` 进 app-native CI；`WorkbenchCodeOps.DiffLines` 只剥公共前后缀后仍 LCS DP；`OrdersPage.xaml` 的 OrderList 改 `<ListView Grid.Row=1>` 虚拟化（静态门）；无冷启动/切页/1000 行/diff 1MB 的 UI p95，无 perf.json；App.xaml GetAwaiter 与 OrderDetail Thread.Sleep 仍在；全量 pytest 29m22s（v1 3h19m 89%） |
| §6 数据/状态/失败语义 | 无 schema 迁移/版本路径；失败语义不统一；无幂等规范；! 356 与 Ensure 104 | **partial** | C# App.Core 未找到 `DataMigrator`/schema 版本迁移（只有业务层 `MigrationService` 走 core recipe-migration-* op，不是数据根 schema）；`FailureKind/Retryable` 已加；`AtomicFile` 仍用；idempotency 无新证据 |
| §7 测试与质量系统 | 8,734 tests/3h19m 89%/86F；C# 无 coverage；依赖无 nuget Dependabot；假绿；无 per-page 行为断言/性能门/mutation | **partial** | 全量最近 **49F/8753P/6S/1762s**；C# coverage **line 23.52%（16/68）、branch 30.76%（16/52）**，范围仅 `NFStudio.CoreClient`（coverage project 只链接 CoreResponseTests，2 tests；App.Core/App 是 console exe 未测），floor=23.52%，coverage.yml 有 `windows-dotnet-coverage` job；Dependabot 加 nuget、SBOM/audit 快照（4 工程，0 vuln）、lock 仅 1 个 csproj；GATES 仍 stale；per-page 行为测试仍只是静态锚点；无 mutation/property |
| §8 可观测/i18n/a11y/文档 | StartupDiag 本地 crash+轮转 20；无结构化 event/duration/correlation；resw 2 键/x:Uid 0；无 WCAG 对照；139KB 架构文档；README 33→82；GATES head 旧；文档验证命令旧名 | **partial** | I-01 见 v3；i18n：page x:Uid **1,893**、xaml_untagged **0**、resw zh/en 各 **1,986** data 键、i18n_resources 测试通过；代码内 CJK 字面量 **2,926**（lint 只做棘轮）；a11y 只新增 Workbench 调色板对比度测试（`test_windows_i18n_lint.py::test_workbench_theme_palette_meets_wcag_aa_contrast`）；README 已 82 页/无 WorkbenchSmoke、有构建-运行-测试命令；`docs/windows_docs_stats.py --check` ok（1 advisory）；架构文档 `app/docs/WINDOWS_IADE_ARCHITECTURE.md` 仍 **139,216 字节**未拆；无 dependency-direction lint |

### A5. §9 的 20 步路线（逐步骤当前态）

| 步 | v1 路线 | 状态 | 证据（简） |
|---|---|---|---|
| 1 | 拿全 86F 清零；全量 <10 分钟 | partial | 49F/29m22s；见 G-01/G-03 |
| 2 | C# coverage + 阈值；NuGet Dependabot + lock | partial | G-04/G-05：23.52% 单模块；lock 1 个 csproj |
| 3 | 诚实门：空 catch 全形式、GATES.head==HEAD、doc numbers、反例自测 | partial | 空 catch 0 ✅、doc numbers ✅、ratchet --self-test ✅；GATES head ❌；--write 无 --force |
| 4 | typed：CoreClient 边界 DTO，删 UI JsonObject | partial | A-02：7 Domain；UI JsonObject 1017 |
| 5 | ViewModel/UseCase 层；Ensure 归拦截层 | partial | A-03：10 VM；Ensure 102 |
| 6 | 拆最大块：EnsureCore/OnAdeApply/Display | partial | A-04：OnAdeApply 17 行、Display 10 行；EnsureCore 56、ApplyAdeSelectedNode 91、RenderItems 71 |
| 7 | 删 async void → Task + 取消边界；long op 加 token | partial | async 事件 43 个（棘轮口径 0）；token 10；页面 CTS 0 |
| 8 | 进程管理：登记/取消/关窗 kill；修孤儿；加测试 | **implemented** | A-06：ProcessRunner/Registry、KillAll、ProcessRunnerTests |
| 9 | 消 GetAwaiter、UI Thread.Sleep；CopyAddress 改 async | partial | 2 个 GetAwaiter、1 个 Thread.Sleep |
| 10 | `!` 356 → 0；pattern/guard | partial | `!.` 0；其它 `)!` 36 处 |
| 11 | typed enum + invariant tests（订单/表单状态） | partial | `OrderState`/`OrderTransitions` + OrderDomainTests；表单未做 |
| 12 | 迁移/版本/坏文件恢复测试 | missing | 无 DataMigrator/迁移 fixture 证据 |
| 13 | 模块边界 lint（pages 不碰 JsonObject/static Current） | missing | 见 C2 规则 1/4/5：仍违反 |
| 14 | 性能基线 + SLO + CI 回归 | partial | 只有 core-startup-abi 一项 + CI bench；无 DiffLines/列表/切页 |
| 15 | 逐页行为断言 + 主/失败 golden | partial | 静态行为锚点覆盖 82 页；ledger done=0；无 golden |
| 16 | i18n x:Uid 100%、硬编码 lint；a11y 自动检查 | partial | XAML x:Uid 1,893 / untagged 0；CJK 代码 2,926；仅 Workbench 调色板对比度 |
| 17 | 结构化本地事件/复现包 | partial | StartupDiag NDJSON + ExportBundle；无 per-op duration/ok/errorCode |
| 18 | 文档生成数字 + 5min 上手；删旧的 33 页 | partial | docs stats oK；README 修正；架构文档 139KB 未拆 |
| 19 | DEBT_LEDGER 结构化（status/owner/evidence） | **implemented** | risk.json 36 条、schema 字段齐全、--check ok；见 G-08 |
| 20 | 每季度反例红队 | partial | REDTEAM-2026-12-24.md 清单 8 条 + 复跑入口；未做注入式实际复测 |

§10「优秀线」一句话（无坏状态靠人记）——本次仍未达到：GATES 仍 stale、full pytest 仍红、UI 仍有 1017 个 JsonObject、36 个未计入的 null-forgiving。§11 局限仍成立：未用 Roslyn 算圈复杂度；成员块是遮罩 brace 近似；Rust/Python 未深挖；86F 是历史时点值（现在是 49F 的另一时点，且来自更早 HEAD 的归档日志）。

---

## B. v2 蓝图（2026-12-23）A–Q 逐章

v2 目录 A–Q 是 17 个字母章节（加前言共 18 节）。以下每章给出判断与证据；与 v1/v3 同源处只给结论 + 关键证据。

### A. 十条底层设计公理

| 公理 | 状态 | 当前证据 |
|---|---|---|
| A1 一个模块一个责任、接口窄于实现 | **partial** | 7 个 Domain 包（parser/VM/record）已成型；但 `BuildServiceCatalog` 仍 123 行、`WorkbenchPage.xaml.cs` 1,545 行、Core 164 个 .cs 大多平铺 |
| A2 显式依赖、composition root | **partial** | 82 页 `e.Parameter as ServiceGraph ?? _svc`；ServiceGraph.Current 仍在 src（MainWindow 78 行、AppServices 65 行匹配）；接口仅 `IOrdersService`、`IAiProvider` |
| A3 typed boundary（CoreClient 外无 raw JsonObject） | **partial** | 7 个 typed Domain；UI 侧 JsonObject 1,017、GetValue< 199；CoreResponse 仍是 `JsonNode? Result` |
| A4 失败是类型、空 catch 禁词 | **partial** | `FailureKind`+`Retryable`（CoreClient.cs:9-46）、empty catch 0；`catch (Exception…)` 226 处、`new CoreError` 93 |
| A5 timeout/cancel 是参数；UI 线程 <16ms | **partial** | ProcessRunner 有 ct+timeout；CancellationToken 10；页面 CTS 0；`Thread.Sleep(120)` 1 处在 UI 线程（OrderDetailPage.Panels.cs:114） |
| A6 一份真源（生成物手改 = lint 红） | **partial** | `CoreOps.g.cs` 431 常量生成的；docs stats/baseline/feature ledger 是机器产物；README 静态门列表 advisory 漏 14 个 test；架构文档 139KB 仍手写 |
| A7 没有可复跑判据的完成不算完成；gate 需反例自测 | **partial** | ratchet --self-test、risk ledger self-test、coverage/nuget/docs self-test 存在；T-01 done=0，GATES stale，多个 gate 只有静态文本匹配 |
| A8 棘轮单向 | **partial** | --check 严格（涨即红），pytest 也跑 --check/--self-test；但 --write 没有 --force 确认（见 G-02） |
| A9 数据不变量有测试 | **partial** | OrderDomainTests/OrderViewModelTests（状态迁移正反例、parser path 断言）等；无 migration/property 测试；coverage 仅 CoreClient 23.52% |
| A10 文档/注释与代码同 PR；数字由生成器写 | **partial** | ADR-0001..0003 已补；docs stats 可检；architecture doc 仍 139KB 未拆；ADR 只覆盖 3 个架构点（typed model/取消没有 ADR） |

### B. 代码质量

**B1 现状快照**（全部来自 `windows_internal_quality_ratchet.py`）：成员块 3,800，max 123，≥60 21，≥100 1；async_void（非事件）0（原始 `async void` 43，全为事件签名）；null_forgiving(`!.`) 0（另有 `)!`/`]!` 36 处未计）；CancellationToken 10；Task.Run 8；lock 未重数；GetAwaiter 2；Thread.Sleep 1；empty_catch 0；JsonObject 1,860（UI 1,017）；JsonNode 176；GetValue< 252；new CoreError 93；ensure 102；TODO 0。

**B2 质量硬门对照**

| 量 | 硬门 | 当前 | 判定 |
|---|---:|---:|---|
| 成员块（遮罩扫描） | ≤100（优秀 ≤60） | max **123**；≥60 21，≥100 1 | ✗ 硬门也未过 |
| 圈复杂度 | ≤20（优 ≤10） | **无数据**：csproj 未见 NetAnalyzers/AnalysisMode/CA1502；未调用 Roslyn | missing |
| 文件 | ≤1000（优秀 ≤800） | `WorkbenchPage.xaml.cs` **1,545**（另有 774/753/599/578…） | ✗ |
| async void | 0 | 原始 43（全 WinUI 事件签名）；棘轮非事件口径 0 | △（白名单口径达成） |
| null-forgiving | 0 | 棘轮 `!.` 0；另有 36 处 `)!`/`]!` | ✗ 真值非 0 |
| 空 catch（所有形式） | 0 | **0** | ✓ |
| GetAwaiter().GetResult() | 0（app 也 0） | **2**（App.xaml.cs:133、ProcessRunner.cs:66） | ✗ |
| UI 线程 Thread.Sleep | 0 | **1**（OrderDetailPage.Panels.cs:114） | ✗ |

**B3 三个巨型块**

| 块 | 目标拆法/验收 | 状态 | 证据 |
|---|---|---|---|
| ① `AppServices.EnsureCore` | CoreBootstrapper.TryLoad / ServiceCatalog.Build / Registry.Publish（Volatile）；EnsureCore <30 行；缩进统一；并发测试 | **partial** | `ServiceGraph.cs:12-17,79` Volatile.Write/Read + `ServiceCatalog.cs` + `ServiceCatalog.Publish(next)` ≥4 处（test_servicegraph_atomic_catalog_publish 通过）；但 `EnsureCore`=262–317 **56 行**（>30）；`BuildServiceCatalog`=138–260 **123 行**且缩进 4/8/12 混用（AppServices.cs:139-260）；无 CoreBootstrapper/CoreLoadResult 类型；tests 只有静态断言，**无并发读者测试** |
| ② `WorkbenchPage.Ade.OnAdeApply` | AdePathPolicy / AdeArtifactApplier / AdeApplyCoordinator.TryApply→Outcome；<25 行；≥4 单测 | **partial** | `OnAdeApply`（WorkbenchPage.Ade.cs:79-95）**17 行**✓；但只是转调 `ApplyAdeSelectedNode`（:146-237，**91 行**）或 `ApplyAdeTaskSteps`（:97-144）——策略仍在 UI；grep 无那 4 个类型；C# 测试无其 ≥4 单测 |
| ③ `FormPreviewPage.Display` | FormPreviewRenderer.Render→PreviewViewModel；显示 ≤20 行；golden | **partial** | `Display`（FormPreviewPage.xaml.cs:148-157）**10 行**✓；`RenderItems`（:184-255）**71 行**仍 UI；grep 无 FormPreviewRenderer/PreviewViewModel；无 golden |

**B4 语言级卫生规则**：`_svc.*!` → `NullGuardExtensions.Require<T>()`（App.Core）：`!.` 0 ✅（但 36 处 `)!`/`]!` 未清 ✗）；`CoreError` 加 Kind/Retryable ✅；`catch(Exception)` 226 仍多、页面边界未统一为 `UiOperationException` ✗；`async void` 只留 WinUI 事件但**无 SafeAsync/AsyncCommand 统一 helper**（grep SafeAsync=0）、43 处靠 ReportUiException 47 处兜底 △；UI 线程 Sleep 1 处未改 ✗；ConfigureAwait 约定未系统检查。

### C. 架构（分层与边界）

**C1 v1 列出的现状**：JsonObject 横切（A-02 partial）、Ensure 102、UI 承载业务（A-04 partial）、DI 不彻底（2 个接口）、模块边界（7 域）、无 ViewModel（10 个 VM 文件）、无并发模型、发布不原子（**已改**：ADR-0001/ServiceCatalog/Volatile）；大文件 `WorkbenchPage.xaml.cs` 1,545、`ProductionOrderService.cs` 886、`ObjectModelerPage.xaml.cs` 774（比 1019/924/881 有降但未到 ≤800 优秀线）。

**C2 六条边界规则的机器可检状态**

| # | 规则 | 状态 | 证据 |
|---|---|---|---|
| 1 | Pages 不得 `using System.Text.Json`/JsonObject | **missing**（仍违反） | 50 个 Pages/*.cs 仍含 System.Text.Json；Pages 里 JsonObject 1,017（含 partial Workbench）；仅 Orders/OrderDetail 等已迁出的页面干净 |
| 2 | App.Core 不引用 Microsoft.UI.Xaml | **implemented** | grep XAML/Visibility 于 App.Core（含 Domain）0 命中 |
| 3 | CoreClient 只 CoreClient + envelope record | **partial** | 公开类型 4 个：`FailureKind`、`CoreError`、`CoreResponse`、`CoreClient`；后三个是 envelope，但 `FailureKind` 是新增枚举；`Result` 是 `JsonNode?` 仍是未类型化 |
| 4 | 任何页面直接 `_svc.Ensure()` = 0 | **missing** | 102 处仍在（ratchet ensure_calls） |
| 5 | `ServiceGraph.Current` 只允许 CompositionRoot/tests | **missing** | src 中仍用：MainWindow 78 行、AppServices 65 行、RecipePage 3、CommandPalettePage 3 等；无 InternalsVisibleTo/analyzer 隔离 |
| 6 | 模块间只经 `public sealed record XxxModule` 公开 API | **missing** | 未见统一 `*Module` 边界（仅 2 个匹配，非每模块） |

**C3 DI 三步**：① 接口化 **partial**（只有 `IOrdersService`、`IAiProvider`；另有 `FakeOrdersService` 测试替身替 Orders）；② scope 注入 **partial**（82 页经 `Navigate(..., ServiceGraph)` 取 `_svc`，但全部带 `as ServiceGraph ?? _svc` fallback；无 `PageScope` 类型；未抛 InvalidOperationException）；③ 测试替身 **partial**（只有 FakeOrdersService + Order VM 测试）。C4 ViewModel 规范：10 个 VM 文件；Orders 4 态 + Fake 有测试；`OrdersPage.xaml.cs` **150 行**；`OrderDetailPage.xaml.cs` 75 行但 `.Panels.cs` 325 行、`.Params.cs` 69 行仍是 UI code-behind（合计 469）；其余页面大多 >150（Workbench 1545、ObjectModeler 774、Dataset 753、Iade 599、Number 578）。整体 **partial**。

### D. 功能完整度

- **D1 现状**：82 页 / main window 77 buttons / nav_targets 76 / CoreOps 431 常量；`test_windows_v6_page_behaviors.py` 覆盖 82 页静态锚点（`_svc.` 存在、Click handler 非空壳、状态反馈字符串）；**不是逐页 happy+error 行为断言**，未重跑 UiSmoke。**partial**。
- **D2 Feature Ledger v2（8 列）**：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/WINDOWS_IADE_FEATURE_LEDGER-2026-12-24.json`（schema nf-windows-feature-ledger/1）列 = id,title,requirement,status,owner,evidence,test,notes；**82 行、id 唯一、全部 status=partial、done=0**；`test` 都指向同一 test_windows_v6_page_behaviors.py，`requirement` 是通用句「页面应有可复跑行为锚点/可见反馈锚点」——不是每功能验收。`test_windows_feature_ledger.py` 断言 done==0（自认未达）。三条 journey：T-02 有 3 条 e2e 测试（见 v3 T-02）。**partial**。
- **D3 覆盖分母硬门**：页 82 ✅、x:Uid（pages）1,893 / untagged 0 ✅、无缺失 handler（xaml_wellformed / v6_pages）✅、AutomationProperties 存在（i18n_resources/v6_pages）✅；**每页 ≥1 行为测试 ✗**；**431 op documented:false=0 无证据** ✗。**partial**。

### E. 状态/数据/失败语义

- E1：状态仍从 `JsonObject["state"]` 字符串取（UI 仍 1,017 JsonObject）；`CoreResponse` 仍是 `Result?`+`Error?`（`CoreResponse(bool Ok, int Exit, JsonNode? Result, CoreError? Error)`）；`new CoreError` 93；AtomicFile 仍在用。**partial**。
- E2：typed model **仅 7 个 Domain**；Orders 已有 `OrderId/OrderState/OrderView/OrderParser/OrderTransitions/OrderDetailView`（`app/windows/src/NFStudio.App.Core/Domain/Orders/`）；`FailureKind/Retryable` 已加；`Result<T>`/`Failure` record 未引入；**DataMigrator/schema 版本迁移/旧数据 fixture 未见（missing）**；transition 正反例测试在 `OrderDomainTests.cs`；无属性测试。**partial**。

### F. 并发、取消、进程生命周期

| 目标 | 状态 | 证据 |
|---|---|---|
| F1 ProcessRunner.RunAsync(ct,timeout)+ProcessRegistry+关窗 Kill 树 | **implemented** | `NFStudio.App.Core/ProcessRunner.cs`；`MainWindow.xaml.cs:47` Closed → `ProcessRegistry.KillAll()`；超时/取消/正常退出测试 `ProcessRunnerTests.cs`（App.Core.Tests 通过）；ComboWorkbenchService.cs:83、DomainPackWizardService.cs:79 用 ProcessRunner.Run(180s) |
| F2 每页 LoadAsync(ct) + OnNavigatedFrom Cancel + stale 回调 return | **missing** | Pages 中 CancellationTokenSource 0；OnNavigatedFrom 仅 2 页；无 NavigateCancellation 测试 |
| F3 async void 归零（事件 → AsyncCommand/SafeAsync，异常边界一个） | **partial** | 43 个 async void 全是事件签名，棘轮口径 0；全部有 ReportUiException 兜底（47 处）；但无 SafeAsync/AsyncCommand 抽取 |
| F4 Task.Run 只用于 CPU/blocking；默认 await；无 Thread.Sleep | **partial** | Task.Run 8；Thread.Sleep 1（OrderDetailPage.Panels.cs:114） |
| F5 不跨线程写 WinUI 控件（dispatcher/VM） | **missing（未验证）** | 无静态/自动化证据；本轮未做线程审计 |
| F6 测试：ProcessRunnerTests、NavigationCancellationTests | **partial** | ProcessRunnerTests 有且通过；NavigationCancellationTests 未找到 |
| F7 孤儿回归例（EnsureProgress.CatalogAsync 离开页面后进程结束） | **partial** | 进程层超时/取消杀树已测；无页面导航取消回归；未观察真实孤儿 |

### G. 流畅度与性能

| v2 SLO | 当前实测/证据 | 状态 |
|---|---|---|
| 冷启动到可交互 p95 ≤1.5s | 无数据（只有 core ABI 启动 p50 10.4/p95 11.6ms，12-23 实测） | missing |
| 切页 ≤100ms | 无数据 | missing |
| 列表 1,000 条 ≥55fps、初始 ≤300ms | 无数据；只有 OrdersPage ListView 虚拟化静态门 | missing |
| diff 1MB ≤500ms 或后台 | 无数据；`WorkbenchCodeOps.DiffLines` 只剥公共前后缀（注释 P-01），非 Myers，未后台 | partial |
| 任一 UI 同步段 <16ms（无 Thread.Sleep） | 1 处 Thread.Sleep(120) 仍在；无量化 | missing |
| 子进程默认 timeout+cancel | ProcessRunner 默认 180s + ct，超时杀树 | implemented（进程层） |

必须做项：Perf framework/`perf.json` **missing**（未找到 perf.json）；startup_bench 已进 CI（`windows_startup_bench.py --check --runs 10`，app-native.yml:59）✅；每 PR >10% 红 **missing**；DiffLines 改算法 **partial**（前后缀裁剪）；Orders 虚拟化 ✅（`test_orders_list_is_virtualized_listview_not_scrollviewer_stack`）；搜索 debounce/缓存未见。`WINDOWS_IADE_PERF_SLO-2026-12-24.json` 仅 1 条 core-startup-abi（budget 200ms），并列 4 个 known_flaky（v6_24/v6_23/v7_07/v7_08 perf）。**整体 partial**。

### H. 测试与质量系统

- 金字塔：T0/T1/T3 已扩（App.Core.Tests console 项目 5,174 行：OrderDomain/OrderViewModel/OrderDetailDisplay/ObjectModelerDomain/DatasetView/DiffView/FormTemplateView/ComboWorkbenchView/CandidatesView/ProcessRunner/Diagnostics/SecurityRegressions）；T2 e2e 3 条（真 core+CLI）；T4 UiSmoke 本轮未重跑。**partial**。
- 全量 <10 分钟：**未达**，最近 29m22s（1762.35s）；已有 xdist/in-process 改造 commit（9dbc0c111，68m→29m22）；collect 数 8,808 ≥ v1 8,734（没有删测试换绿）。**partial**。
- 覆盖率：line 23.52%（16/68）/branch 30.76%（16/52），仅 `NFStudio.CoreClient`，2 个测试；coverage project + `scripts/windows_csharp_coverage.py` + coverage.yml `windows-dotnet-coverage` job + artifact 已接；**目标 ≥80 line/≥70 branch、新改代码 ≥90 未达；App.Core/App 无 coverage 数**。**partial**。
- 反例门：ratchet --self-test 覆盖 async_void/null_forgiving 增加与 cancellation_token 减少；risk ledger self-test；docs stats/nuget/coverage self-test；并非每个 gate 都有注入违规的反例（GATES freshness 无）。**partial**。
- 不静默跳过：全量 6 skipped；未见 tracking id 核对；known_flaky 4 项显式列出；flaky 重试策略未核。**partial**。
- Mutation/property：未找到（missing）。
- 当前失败处理：86F→49F 有分桶修复（全量归档），但**未归档 `pytest-full.log` 到 results、未 0F**。**partial**。

### I. 可观测性与诊断（内部）

`StartupDiag.Mark(stage, extra)` 写内存 + `logs/startup-<date>.ndjson`（字段 at/boot/run/stage + 任意 extra，可带 ms），5MB 轮转成 `.1`（不是 50×10MB）；`WriteCrash` 用 `SecurityService.RedactText` 且保留 20 个 crash；`ExportBundle(zipPath)` 产出 `manifest.json`（schema nf-diagnostics-bundle/1、boot/run/at/files）+ logs/crashes/state 内容并 RedactText；`DiagnosticsTests`（App.Core.Tests 已跑）验证 manifest/logs/crashes、run、ms:12、secret 被脱敏为 [redacted]。**缺**：每个 op 的 op id/duration/ok/errorCode 系统化、perf.json 同源；`StartupDiag.Mark` 只在启动/核心流程少量调用（未做 Span 全链）。**partial**。

### J. i18n / a11y

- i18n：page XAML x:Uid **1,893**，`scripts/windows_i18n_lint.py --check` 报 xaml_untagged **0**、cjk_code_literals **2,926**（baseline 同值，仅棘轮）；`Strings/zh-CN/Resources.resw` 与 `en-US/Resources.resw` 各 **1,986** 个 data 键；`test_windows_i18n_resources.py` 通过（双语 key 对齐、每 x:Uid 有资源、MainWindow 中文导航 x:Uid、PRI 生成）。**代码内硬编码 CJK 2,926 仍大**、动态文案未统一 `Localization.Get`、日期/数字 CultureInfo 未核。**partial**。
- a11y：AutomationProperties 覆盖由既有测试保证；新增 `test_workbench_theme_palette_meets_wcag_aa_contrast`（Workbench 的 Light/Dark 六对前景/背景 ≥4.5:1）；**无**全局对比度/200% zoom/焦点顺序/读屏标题层级/键盘-only 的自动检查或 WCAG 2.2 AA 对照表。**partial**。

### K. 依赖、构建、CI 与发布内部一致性

- 依赖：`.github/dependabot.yml` 已加 nuget（逐 csproj 目录）；`packages.lock.json` **只存在** `app/windows/src/NFStudio.CoreClient/packages.lock.json`（4 个 Direct 包 + 传递均带 contentHash），覆盖测试 csproj 启用了 RestorePackagesWithLockFile；`WINDOWS_IADE_NUGET_AUDIT-2026-12-23.json` 4 个工程 0 vuln；`WINDOWS_IADE_NUGET_SBOM-2026-12-23.cdx.json`（CycloneDX，purl）；`.github/workflows/windows-nuget-governance.yml`（push/PR/schedule/dispatch、audit/sbom/--locked-mode、40 位 SHA pin）；coverage.yml 用 RestoreLockedMode。**partial**：锁文件只 1 个工程，audit 快照非本轮重跑，SBOM 只是快照。
- 构建：三项目 `Nullable=enable` + `TreatWarningsAsErrors=true`（App/App.Core/CoreClient）；MSBuild Release x64 exit 0。**无** `global.json`（SDK 未钉）；csproj 未见 NetAnalyzers/AnalysisMode/EnforceCodeStyleInBuild（圈复杂度/格式门无）；`dotnet format --verify` 未见。**partial**。
- CI：app-native.yml pytest 步骤列了 26 个 test_windows 文件（审计中新增的 test_windows_ux_terms.py 未列入当时 yml，但 docs stats advisory 把它计入）；加 `windows_startup_bench.py --check --runs 10`；coverage.yml 有 `windows-dotnet-coverage`；coverage job artifact 上传。缺 perf microbench job、UI smoke nightly 证据（未核）。**partial**。
- 发布内部一致性：本轮未核 staging→check xbf→replace、RELEASE-ARTIFACTS sha 与 HEAD、ArtifactsManifest（**missing（未验证）**）；v1 当时称已有 staging→check→replace 为「好」。

### L. 文档、契约、traceability

- `app/docs/WINDOWS_IADE_ARCHITECTURE.md` **139,216 字节**仍在、未拆 `docs/win/architecture.md` + ADR 短篇；`app/docs/CONTRACT.md` **515,577 字节**未拆。**missing/partial**。
- `scripts/windows_docs_stats.py --check` → ok（stats：pages 82、xaml_files 84、nav_targets 76、main_window_buttons 77、page_buttons 685、page_x_uid 1893、test_projects 8、smoke 6、executable 7、app_test_files 326、windows_static_test_files 26）；`README` 已修正 82 页、去除 WorkbenchSmoke、有构建/运行/测试命令；**1 条 advisory**：README 的静态门命令漏列 14 个 test_windows 文件。**implemented（含 advisory）**。
- Traceability：feature ledger 82 行 8 列（要求/证据/测试）已落地；**requirement 是通用句、test 列全指静态门、无 op↔页↔需求矩阵**；`documented:false=0` 无证据。**partial**。

### M. 安全工程（内部）

`results/app/WINDOWS_IADE_AUDIT-2026-12-21/risk.json`（36 条）：**fixed 19 / accepted 14 / open 3**；3 open = **SR-12**（PackInstaller verify→copy TOCTOU，S3）、**SR-23**（WorkbenchCodeOps.DiffLines 整表 LCS O(n*m)，S2）、**SR-25**（Dataset/ObjectModeler/OrderDetail 性能核查，S3）。SR-05/07/08/09/11/13/16/18/19/21/22 等 fixed；SR-06/10/17/20/24 等 accepted（partial）。SecurityService Allow/Redact/Scan 的 demo 状态按 SR-10 **accepted**（未实现为真控制）；日志脱敏 SR-13 fixed（`SecurityService.RedactText` 进 StartupDiag / DiagnosticsTests）；密钥 ACL SR-11 fixed（`IadeSigningService.HardenKeyDirectory` 在 Core 构造前调用）；NuGet 漏洞门有快照+workflow。安全回归测试 `app/windows/tests/NFStudio.App.Core.Tests/SecurityRegressions.cs` 已接线并通过。**partial**：3 open（SR-23 直接对应 P-01 DiffLines、SR-25 性能）、多个 accepted。

### N. 风险台账、变更管理、反例红队

- `risk.json`（schema：id/severity/title/found_at/commit/status/owner/evidence/deadline/accept_reason/fix_note）由 `scripts/windows_risk_ledger.py --check` 验证 ok、self-test 通过、pytest `test_windows_risk_ledger.py` 通过；open 全部有 owner（lead）。**implemented**。
- ADR：`ADR-0001-ServiceGraph-atomic.md`、`ADR-0002-CoreOps-contract-view.md`、`ADR-0003-ProcessRunner-lifecycle.md`（3 篇）；**只有 3 篇**，typed model/取消/数据根没有 ADR。**partial**。
- 变更大小（≤400 行 diff 理想）：未度量（**missing**）。
- 反例红队：`REDTEAM-2026-12-24.md` 有 8 条反例 + 复跑入口；本轮是静态/测试面复核，**未执行注入式季度红队**。**partial**。

### O. 分阶段路线与退出标准

| 退出标准（Day 90） | 当前 | 判定 |
|---|---|---|
| pytest app/tests 0F <10min | 49F / 29m22s（归档 21:48 全量） | ✗ |
| C# coverage line ≥80 / branch ≥70 | 23.52% / 30.76%，仅 CoreClient | ✗ |
| async void = 0 | 棘轮非事件 0；原始 43 事件签名 | △ |
| `!` = 0 | `!.` 0；`!` 其他形式 36 | △ |
| 空 catch = 0 | 0 | ✓ |
| 成员块 >100 = 0 | 1 块（123） | ✗ |
| GATES.head == HEAD | b8d1e8e ≠ b04728e | ✗ |
| doc numbers generator check pass | ok（1 advisory） | ✓ |
| 0 个未 owner 的 SR；fixed 带 test | 3 open 都 owner=lead；fixed 19 的 evidence 未逐条重验 | partial |
| startup/page/list/diff 的 p95 | 只有 core-startup-abi | ✗ |
| i18n 主界面 100% | XAML x:Uid 1,893/untagged 0；code-behind CJK 2,926 | partial |
| a11y 自动门绿 | 只有 Workbench 调色板对比度 | partial |
| 逐页行为断言 ≥1/页 | 82 页静态锚点；行为/失败路径 0 | ✗ |
| feature ledger 可算 done 比例 | 82 行全 partial → done 0% | ✗ |

Phase 0（0–3d 真假分开）：**partial** — 全量重跑已有归档（49F 待修）、GATES 新鲜度脚本+阻断测试已建但仍 stale、doc numbers 修了。
Phase 1（1–2 周）：**partial** — coverage 只有 CoreClient、NuGet 治理部分、ProcessRunner 完成、ratchet 反例自测已建；GetAwaiter/Thread.Sleep 未净、GATES 未 fresh。
Phase 2（3–6 周）：**partial** — typed 7 个 Domain、VM 7 域、三块拆分部分、ServiceGraph 原子发布完成、i18n XAML 100%；typed 未覆盖全部 UI（JsonObject UI 1017）、GetAwaiter/Ensure 未消。
Phase 3（6–12 周）：**partial** — SLO 仅 core、per-page 只是静态锚点、诊断结构化部分、WCAG 只 1 项、SR 3 open + 14 accepted、risk ledger/ADR 3 篇/红队清单有。

### P. 度量面板（v1 值 → 本次快照 → 目标）

| 指标 | v1（12-22） | 本次（12-24 快照） | 目标 | 判定 |
|---|---:|---:|---:|---|
| 全量 pytest 时长 | 3h19m（89% 中断） | **29m22s**（49F/6skip） | <10m | ✗ |
| F / skip | 86 / 6（未终） | **49 / 6** | 0 / 可数带 id | ✗ |
| C# coverage | 无数据 | line **23.52%** / branch **30.76%**（仅 CoreClient） | line 80 / branch 70 | ✗ |
| 最大成员块 | 165 | **123** | ≤60 | ✗ |
| 成员块 ≥60 | 26 | **21** | 0 | ✗ |
| async void | 44 | 原始 43（事件签名），棘轮 **0** | 0 | △ |
| `!` null-forgiving | 356 | 棘轮 `!.` **0**；另 36 处 `)!`/`]!` | 0 | △ |
| 空 catch | 6 | **0** | 0 | ✓ |
| CancellationToken | 7 | **10** | 每个 long op 有 | ✗ |
| GetAwaiter().GetResult() | 5 | **2** | 0 | ✗ |
| JSON 直用（UI） | 2,305 总 | 总 **1,860**；UI 1,017 | 0（UI 层） | ✗ |
| x:Uid（pages） | 0 | **1,893**（xaml_untagged 0） | 100% 主界面 | ✓（XAML）；code CJK 2926 |
| GATES.head | 5ab6cba 旧 | b8d1e8e vs HEAD b04728e | == HEAD | ✗ |
| doc numbers | 错（33→82） | docs stats ok（1 advisory） | generator | ✓（advisory 待修） |
| NuGet audit | 无 | 快照 0 vuln / 4 工程；dependabot nuget / SBOM / workflow | 0 vuln | partial |
| SR open | 10+ | 3 open + 14 accepted | 0（fixed/accepted） | partial |

### Q. 局限

v2 自己列出的局限仍成立且是本次检查的边界：Rust core/Python CLI 288k 行未深挖；圈复杂度未用 Roslyn（本轮确认 csproj 也无 NetAnalyzers）；成员块是遮罩 brace 扫描的近似；86F 是 89% 时点值（本轮以归档 21:48 的 49F 为最新全量，但那不是当前 HEAD 的重新全量）；所有日期/数字是快照。

---

## C. v3 蓝图（2026-12-23）工单逐张 + 验收

v3 正文有 22 个带编号工单：G-01..G-08（8）、A-01..A-08（8）、T-01/T-02（2）、P-01（1）、I-01/I-02（2）、R-01（1）= 22。加上 v3 §2「DoD 统一模板」与 §3「度量定义」两个流程验收单元 = **24 个可验收单元**（lead 所说 24 的完整覆盖）。

### C1. 工单状态表

| 工单 | 状态 | 验收对照（未过项） | 证据 |
|---|---|---|---|
| **G-01** 拿全 86F 清单并清零 | **partial** | 未过：exit 0、0 failure、pytest-full.log 归档；只完成分桶+部分修复 | 最新全量归档 `.nf-logs/win-audit-2026-12-21/pytest-final-full4-inproc.log`：**49 failed / 8753 passed / 6 skipped / 1762.35s**；`pytest-perf19-after-inproc.log`：17 failed/2 passed；未在 results 找到 pytest-full.log；86F→49F、11→1 等 triage 有记录但未为 0 |
| **G-02** ratchet 不能调松 + 反例自测 | **partial** | 未过：`--write` 无 `--force` 保护；self-test 是纯函数断言，非向真实扫描注入违规后必须红的端到端反例 | `windows_internal_quality_ratchet.py:288-298 self_test()` 覆盖 async_void/null_forgiving 增、cancellation_token 减；main 仅 --write/--check/--self-test（无 force）；`test_windows_internal_quality_ratchet.py` 运行 --check 与 --self-test 并断言 self-test ok；`--check` 本轮 ok |
| **G-03** pytest 时间 <10min | **partial** | 未过：<600s；已从 3h19m（89% 中断）到 29m22s | 1762.35s；collect 约 **8,808** 个 test（8753+49+6；collect-order.txt 8,809 行含表头）≥ v1 8,734，没有删测试；提交 9dbc0c111（mass in-process）、a81ec1a98（v6_23/v7_07/v7_08 in-process）；xdist/in-process 有 |
| **G-04** C# coverage 数 + 阈值 | **partial** | 未过：line ≥60（目标 80）/branch ≥70；仅量了 CoreClient 68 行 | `results/app/WINDOWS_IADE_CSHARP_COVERAGE_MEASURED-2026-12-23/README.md`：line **23.52%（16/68）**、branch **30.76%（16/52）**、2 tests；baseline `WINDOWS_IADE_CSHARP_COVERAGE_BASELINE-2026-12-23.json` min_line_rate_percent 20 / measured 23.52（有效 floor=23.52）；`scripts/windows_csharp_coverage.py`；coverage.yml `windows-dotnet-coverage` job + artifact；App.Core/App 是 console exe 无 coverage；本地 dotnet test 受 testhost Win32 error 5 阻断（报告记录了 testhost.dll IL patch 工作区手段，未入库） |
| **G-05** NuGet 依赖治理 | **partial** | 未过：锁文件只 1 个 csproj（CoreClient），其余工程未 RestorePackagesWithLockFile；本轮未重跑 live vuln 扫描 | `.github/dependabot.yml` 有 nuget；`.github/workflows/windows-nuget-governance.yml`（audit+sbom+--locked-mode，SAC pin）；`WINDOWS_IADE_NUGET_AUDIT-2026-12-23.json` 4 工程 ok/0 vuln；`WINDOWS_IADE_NUGET_SBOM-2026-12-23.cdx.json` CycloneDX+purl；`test_windows_nuget_governance.py` 8 个测试通过（含 self-test）；`app/windows/src/NFStudio.CoreClient/packages.lock.json` 存在；`app/tests/windows_csharp_coverage/...csproj` 启用 RestorePackagesWithLockFile |
| **G-06** gate 证据对齐 HEAD | **partial（当前红灯）** | 未过：GATES.head == HEAD、SELF_AUDIT 同源、freshness 阻断测试绿 | `scripts/windows_gates_freshness.py --check --json` ok=false：git_head **b04728e89** vs gates_head=self_audit_head **b8d1e8eab**；gates_present QA0..QA8 共 9、无缺失；open_items [S3,S15,S19]；`test_windows_gates_freshness.py::test_gates_freshness_green_blocking` **FAILED**（本次 143 passed/1 failed）。脚本+self-test+只读报告测试通过；缺的是刷新与 CI 阻断 |
| **G-07** 文档数字生成器 + README 修正 | **implemented** | 过：docs stats ok、README 82/无 WorkbenchSmoke/test_windows_internal_quality_ratchet 在列；advisory：README 静态门命令漏 14 个 test_windows 文件 | `scripts/windows_docs_stats.py --check` ok（stats 见 v2 L）；`test_windows_docs_stats.py`、`test_windows_doc_numbers.py` 通过；`app/windows/README.md` 已 82 页、`NFStudio.UiSmoke` 命令、无旧 `WorkbenchSmoke` |
| **G-08** DEBT_LEDGER→结构化 risk.json | **implemented** | 过：--check ok、self-test、open 全部有 owner、fixed 有 evidence 字段 | `scripts/windows_risk_ledger.py --check --json`：ok true, issues [], total **36**, by_status fixed **19**/accepted **14**/open **3**；items 键齐全（id/severity/title/found_at/commit/status/owner/evidence/deadline/accept_reason/fix_note）；3 open owner=lead；`test_windows_risk_ledger.py` 通过（断言 total 36、有 fixed/open、self-test） |
| **A-01** ServiceGraph 原子发布 | **partial** | 未过：EnsureCore <30 行（**56**）、缩进统一（BuildServiceCatalog 4/8/12 混用）、并发测试（只有静态文本断言）；BuildServiceCatalog 仍 123 行 | `NFStudio.App/ServiceCatalog.cs`、`ServiceGraph.cs:12-17,79`（Volatile.Read/Write）、`AppServices.cs` 262-317 与 138-260；`test_windows_quality_ratchet.py::test_servicegraph_atomic_catalog_publish`（检查 Volatile/ServiceCatalog/Publish(next)≥4，非并发）；ADR-0001 |
| **A-02** JsonObject 退场（Orders 先行→按模块） | **partial** | 未过：UI 层 JsonObject 0（现 **1,017**）、App 不 using System.Text.Json（**50 个页面仍用**）、GetValue< 在 UI 0（现 **199**）；仅完成 7 个 Domain | 新增 `NFStudio.App.Core/Domain/{Orders,Candidates,ComboWorkbench,Dataset,Diff,FormTemplates,ObjectModeler}/`；对应测试 `OrderDomainTests.cs`、`CandidatesViewTests.cs`、`ComboWorkbenchViewTests.cs`、`DatasetViewTests.cs`、`DiffViewTests.cs`、`FormTemplateViewTests.cs`、`ObjectModelerDomainTests.cs`；`test_windows_{orders,order_detail,candidates,combo_workbench,dataset,diff,formtemplate,object_modeler}_typed_view.py`；ratchet：JsonObject **1,860**（App 1,017 / Core 837 / Client 6）、JsonNode 176、GetValue< 252；8 个 typed 静态门在 pytest 中通过 |
| **A-03** ViewModel（Orders 先行） | **partial** | 未过（严格口径）：OrderDetail 主 .xaml.cs 75 行但另有 .Panels.cs **325**、.Params.cs **69** → 合计 469 行 UI code-behind；只有 Orders 域有 VM/接口/Fake；Detail VM 的 Confirm 只用于「确认重新载入」非写迁移 | `Domain/Orders/OrderServiceContracts.cs`（`IOrdersService`、OrderList/Detail/Confirm 等）、`OrderListViewModel.cs`、`OrderDetailViewModel.cs`、`FakeOrdersService.cs`、`OrdersGoalViewModel.cs`、`OrderDetailPanelsViewModel.cs`；`OrderViewModelTests.cs`（4 态 Loading/Loaded/Error/Confirm、未确认不写、Fake 调用计数）；`OrdersPage.xaml.cs` **150 行**、`OrderDetailPage.xaml.cs` **75 行**；测试 `test_windows_orders_typed_view.py`/`test_windows_order_detail_typed_view.py` 通过 |
| **A-04** 拆 EnsureCore / OnAdeApply / Display 三块 | **partial** | 未过：EnsureCore >30（56）；三块各自 <30/<25/≤20 只达成 OnAdeApply 17、Display 10；各 ≥4 单测无（那 4 个类型不存在）；max block 165→**123** 未到下一档目标/≤60 | OnAdeApply `WorkbenchPage.Ade.cs:79-95` 17 行（仅转调）；Display `FormPreviewPage.xaml.cs:148-157` 10 行（内部 RenderItems 71 行）；EnsureCore `AppServices.cs:262-317` 56；grep AdePathPolicy / AdeArtifactApplier / AdeApplyCoordinator / AdeApplyOutcome / FormPreviewRenderer / PreviewViewModel 在 src/tests 无命中；C# tests 无 Ade/FormPreview 专属单测 |
| **A-05** async void 归零 + 每个 long op 有 CancellationToken | **partial** | 未过：async void 归零按「白名单仅 WinUI 事件签名」口径达 0（原始仍 43 个事件 async void）；CancellationToken **10**（未覆盖 long op）；页面 CTS **0**、OnNavigatedFrom 仅 2；离开页面后取消/stale 无测试 | 棘轮 `async_void`=0（`_ASYNC_EVENT_RE` 白名单）；原始 `grep async void`=43；`ReportUiException` 47；`AppServices.EnsureAsync(CancellationToken)`（commit 398133d84）与 `ProcessRunner.RunAsync(ct)`；`CancellationToken` 10；Pages CTS 0 |
| **A-06** 进程生命周期 | **implemented** | 过：ProcessRunner.RunAsync+Registry+关窗 KillAll；超时/取消/退出清理测试；4 个服务 GetAwaiter 换掉（5→2） | `NFStudio.App.Core/ProcessRunner.cs`（RunAsync/Registry/KillAll）；`MainWindow.xaml.cs:47 Closed → ProcessRegistry.KillAll()`；`ProcessRunnerTests.cs`（normal/timeout/cancel、Registry.Count==0，App.Core.Tests exit 0）；`ComboWorkbenchService.cs:83`、`DomainPackWizardService.cs:79` 用 ProcessRunner.Run(180s)；ADR-0003；剩余 2 个 GetAwaiter 是 App.xaml.cs:133 与 ProcessRunner.cs:66（同步桥） |
| **A-07** 消 `!` 356 | **partial** | 未过（真实语义）：棘轮 `null_forgiving`（`!.`）**0**，nullable 警告 0（TreatWarningsAsErrors，MSBuild exit 0）；但 **36 处 `)!`/`]!` 形式 null-forgiving 未被实测口径计入**（ProductionOrderService 5、PortableService 4、WorkbenchPage.xaml.cs 3、DeliveryService 2、CcosPage 2、AtomicFile 2…例 `Path.GetDirectoryName(path)!`） | `NullGuardExtensions.cs`（Require<T>，页面 `_svc.X.Require()` 使用）；棘轮只数 `!.`；本轮 grep `[\)\]]!(?=[;\)\],\.])`=36（Python 同） |
| **A-08** 空 catch 清到 0 + 失败分类 | **implemented** | 过（验收两项）：empty_catch **0**；FailureKind 有 enum 单测。备注：`catch (Exception…)` 仍 226 处，未系统化为「页面边界只 catch UiOperationException / 返回 Result」 | ratchet `empty_catch`=0；`NFStudio.CoreClient/CoreClient.cs:9-46` `FailureKind { Validation, Usage, PermissionDenied, DependencyMissing, Transient, Conflict, Cancelled, Internal, Unknown }` + `Retryable`；`NFStudio.App.Core.Tests/Program.cs:276-284` FailureKind 各分支+Retryable 单测（App.Core.Tests PASS）；页面 Kind 使用 29 行 |
| **T-01** 每页行为断言 + feature ledger 8 列 | **partial** | 未过：每页 ≥1 happy + ≥1 error 行为/失败路径（现只有静态锚点）；ledger 82 行 8 列但 **全部 partial、done=0**、requirement 通用句 | `results/app/WINDOWS_IADE_AUDIT-2026-12-21/WINDOWS_IADE_FEATURE_LEDGER-2026-12-24.json`（8 列、82 行、unique id、status all partial）；`test_windows_feature_ledger.py` 通过（断言 done==0）；`test_windows_v6_page_behaviors.py` 通过（82 页有 `_svc.`、至少一个 Click handler 调服务、非空壳、有反馈锚点）；`test_windows_v6_pages.py` 通过；无行为断面/golden |
| **T-02** 3 条 E2E journey | **implemented** | 过：3 条真 core+CLI E2E 测试存在并通过；注意是 CLI/core 级，不是 WinUI 点击链路 | `app/tests/test_windows_e2e_journeys.py`：test_journey1_new_order_to_delivery_receipt（187）、test_journey2_goal_candidates_block_fix_recheck（326）、test_journey3_legacy_iade_import_signed_receipt_mismatch_rollback（445）；已在 app-native.yml pytest 列表；本轮 143 passed 中包含这 3 条；commit b8d1e8eab |
| **P-01** Perf harness + SLO | **partial** | 未过：perf.json 未生；仅 core-startup-abi 1 条 SLO；无 UI startup/page/list/diff p95；无 >10% 回归门；DiffLines 仅公共前后缀裁剪（仍是 LCS DP，SR-23 open） | `results/app/WINDOWS_IADE_PERF_SLO-2026-12-24.json`（schema nf-windows-perf-slo/1；entries 仅 core-startup-abi，budget_p95_ms 200，runs 20；p50 10.4/p95 11.6ms；known_flaky 4）；`scripts/windows_startup_bench.py`；`test_windows_perf_slo.py`（5 项：schema、core bench --check --runs 5 绿、CI 接线、Orders ListView 虚拟化）；app-native.yml:59 `windows_startup_bench.py --check --runs 10`；`WorkbenchCodeOps.cs:9-13` 注释 P-01；`OrdersPage.xaml:73 OrderList <ListView Grid.Row=1 IsItemClickEnabled>` 无 ScrollViewer 包裹 |
| **I-01** Diagnostics 结构化 | **partial** | 过：JSONL at/boot/run/stage+extra(ms)、诊断包 manifest+logs/crashes/state、脱敏、DiagnosticsTests；未过：每 op 的 op id/duration/ok/errorCode、runId 跨一次操作、perf.json 同源、50×10MB 轮转 | `NFStudio.App.Core/StartupDiag.cs`：Mark(:25) 字段 at/boot/run/stage；WriteCrash(:49) RedactText + 20 个轮转；ExportBundle(:69) schema nf-diagnostics-bundle/1/manifest；`DiagnosticsTests.cs`（App.Core.Tests 通过：RunId==BootId、ms:12、secret redacted [redacted]）；`SecurityService.RedactText`；轮转仅 5MB→`.1` |
| **I-02** i18n/a11y 门 | **partial** | 过：page XAML x:Uid 100%（untagged 0）、resw 双语 1,986 键、硬编码 CJK lint（棘轮 2,926）；未过：代码内 CJK 未清、无全局 WCAG AA 对照/200% zoom/焦点/读屏/键盘-only | `scripts/windows_i18n_lint.py --check`：ok, xaml_untagged 0, cjk_code_literals **2,926**；`WINDOWS_IADE_I18N_LINT_BASELINE-2026-12-24.json`；`Strings/{zh-CN,en-US}/Resources.resw` 各 1,986 data 键；`test_windows_i18n_resources.py` 9 个测试通过（双语、every x:Uid、MainWindow nav、PRI）；`test_windows_i18n_lint.py` 2 个测试通过（WCAG 只测 Workbench 调色板 6 对 ≥4.5:1）；ratchet page_x_uid 1,893；commit f21492217 |
| **R-01** 风险台账、ADR、季度反例红队 | **partial** | 过：risk.json（G-08）验证通过、ADR-0001..0003、REDTEAM 清单 8 条；未过：只有 3 篇 ADR（typed model/取消/数据根没有）；未实际做季度注入复测；变更大小未度量 | `results/.../risk.json`；`ADR-0001-ServiceGraph-atomic.md`、`ADR-0002-CoreOps-contract-view.md`、`ADR-0003-ProcessRunner-lifecycle.md`；`REDTEAM-2026-12-24.md`（8 条反例 + 复跑入口 +「下一季度按表选 2 条实际攻击复测」）；`windows_risk_ledger.py`；无 400 行变更度量 |

### C2. 两个流程验收单元（把 24 补全）

| 单元 | 状态 | 证据 |
|---|---|---|
| **v3 §2 DoD 统一模板（6 条）** | **partial** | ① 先红后绿测试/反例 gate：ratchet --self-test、risk ledger/docs/coverage/nuget self-test 存在，但不是每个改动都有先红证据（A-02 typed 测试是新增正向）。② 最小实现+XML doc：新 Domain/ProcessRunner 有 XML 注释，未逐 API 核。③ 数字下降 + --write 更新 + 审 diff：baseline generated 22:45、--check ok；但 --write 无防呆。④ DEBT/risk 行 + REMEDIATION 记录（含 commit）：risk.json 有条目；不是每张 ticket 都追加。⑤ 没有新增禁词/空 catch/JsonObject 跨层：棘轮绿，但 JsonObject 仍 1,860。⑥ MSBuild 0 warning + pytest 静态门 + 必要 smoke：MSBuild exit 0、test_windows 143P/1F、smoke 未重跑 |
| **v3 §3 度量定义（防漂移）** | **partial** | member block（遮罩 brace）已实现于 ratchet；smell 正则已写；但 **async_void 定义被改为白名单事件签名**（原始 43 个 async void 不计，v3 的 44→0 是定义变化，不是删完）；**null_forgiving 只数 `!.`，实际另有 36 处 `)!`/`]!`**（见 A-07）；pytest 时间从日志 1762.35s；coverage 仅 CoreClient；performance 仅 core ABI；self-test 有（ratchet/risk/docs/nuget/coverage）但不全。结论：度量可复跑，但口径需要显式披露/收紧 |

### C3. 汇总

- **implemented（5 张）**：G-07、G-08、A-06、A-08、T-02。
- **partial（17 张）**：G-01..G-06（6）、A-01..A-05（5）、A-07、T-01、P-01、I-01、I-02、R-01。其中 G-06 当前是红灯（freshness 阻断测试失败）。
- **missing（工单级）**：无完全未动工单；但 A-05 的页面取消、A-02 的 UI 归零等子验收为 missing。
- 2 个流程单元（DoD 模板、度量定义）均 partial，**未计入 22 张工单**。

---

## D. Easy 修正建议（只读审计记录，未改代码）

1. **G-06（红灯，最高优先）**：并行提交落定后重跑 `python app/gates/run_gates.py` 刷新 `app/results/GATES.json`/`SELF_AUDIT.json` 的 head，或在正确时机由 CI 唯一刷新；当前 `test_windows_gates_freshness.py::test_gates_freshness_green_blocking` 是 1 failed。
2. **G-02**：`scripts/windows_internal_quality_ratchet.py --write` 在任一 metric 高于旧 baseline 时要求 `--force`（并加 self-test 分支：写更高值必须被拒）。当前 --write 可静默写高。
3. **A-07 口径 bug**：把 `null_forgiving` 从只数 `!.` 扩到 `)!`/`]!`/`!;` 等（含 36 处，top：ProductionOrderService 5、PortableService 4、WorkbenchPage.xaml.cs 3）；逐处改 `NullGuard.Require()` 或 `?? throw`。`App.xaml.cs:426` 等也含。
4. **CQ-6 / CQ-5**：`OrderDetailPage.Panels.cs:114 Thread.Sleep(120)` → `await Task.Delay(120, token)`（复制地址改 async 重试 + 局部 token）；`App.xaml.cs:133` 启动重定向 GetAwaiter 可在 UI 线程启动前改 async；保留 `ProcessRunner.Run` 作为唯一批准同步桥。
5. **A-01**：`BuildServiceCatalog` 123 行 + 混用缩进（AppServices.cs:137-260）先清零（按 Domain 分组拆子构建函数），`EnsureCore` 56 行抽出 `TryLoadCore(path, token) -> CoreLoadResult` → <30；再补真实并发读取测试（读线程只能见全 null 或完整 catalog）。
6. **A-04**：把 `ApplyAdeSelectedNode` 91 行与 `RenderItems` 71 行拆成纯函数（建议按 v2 B3 命名 `AdePathPolicy.IsWritableRef`/`AdeArtifactApplier.Apply`/`AdeApplyCoordinator.TryApply`、`FormPreviewRenderer.Render`），各补 ≥4 条 App.Core.Tests，否则验收表过不了。
7. **A-02 继续按模块迁**：UI 仍有 1,017 JsonObject / 199 GetValue< / 50 个页面 STJ。热点：IadePage（42 GetValue，599 行）、NumberPage（46 JsonObject）、RecipePage（39）、AiActionsPage（38）、RecordingPage（37）、PackageSourcePage（37）、PointPage（34）、ReflowPage（34）。先挑独立只读页，不做大爆炸。
8. **T-01**：feature ledger 的 `requirement` 82 行是同一句通用文案、`test` 都指同一静态文件——应写入每页真实 requirement（happy/error）并指向真实行为测试；现状 done=0 是诚实的，但 ledger 还不能当验收分母。`test_windows_v6_page_behaviors.py` 顶部已自认「不是 UIA 实跑」。
9. **I-02 / docs stats advisory**：`app/windows/README.md:44` 的静态门命令列少了 14 个 test_windows 文件（docs stats advisory 明列），且 `app-native.yml` pytest 列表需补新出现的 `test_windows_ux_terms.py`；`cjk_code_literals` 2,926 只是棘轮预算，不是已迁。
10. **G-04 / G-05**：C# coverage 只有 CoreClient 68 行被量（App.Core 是 console exe）；把 App.Core.Tests/Smoke 装进 xunit/coverlet 项目，或显式声明只以 CoreClient 做起点并写清差距。NuGet `packages.lock.json` 只见 CoreClient（coverage csproj 启用了 lock 设置）；其余 csproj 补 `RestorePackagesWithLockFile` + 锁文件。
11. **G-01**：修 perf 预算/生成物一致性失败后重跑全量并把 `pytest-full.log` 归档进 results（当前只在 .nf-logs）；`known_flaky` 4 项（v6_24/v6_23/v7_07/v7_08）要 owner/tracking id，不能只列在 SLO JSON。
12. **P-01 / SR-23**：`perf.json` 未生、SLO 只 1 条 core ABI；至少给 UI cold-start/page/list/diff 各 1 条 p50/p95 实测；`DiffLines` 只有前后缀裁剪（仍 LCS DP，SR-23 open）。
13. **A-03**：`OrderDetailPage` 三文件合计 469 行 code-behind 仍 >150；`OrderDetailViewModel` 的 Confirm 只重载不写迁移，写路径仍在 panels/page。
14. **R-01**：补 typed model/取消/数据根 ADR；当前只有 3 篇。红队只有清单与复跑入口，没有实际「注入违规 → gate 红」的记录。
15. **小口径修正**：`test_windows_quality_ratchet.py::test_empty_catch_ratchet` 仍允许 bad <=5（旧门），内部棘轮已是 0——可让旧门指向 0，避免两门口径打架。

---

## E. 局限与未验证

- 未重跑全量 `pytest app/tests`（时间成本 29m+），全量 49F 来自 21:48 归档（当时 HEAD 早于当前）；`test_windows` 143 passed/1 failed 是本轮实际跑的。`UiSmoke`/`App.Core.Smoke`/`CoreClientSmoke`/IadeSmoke 本轮未跑（App.Core.Tests、MSBuild 跑了）。
- 行数/成员块/嗅探数是 `windows_internal_quality_ratchet.py` 的启发式（字符串/注释遮罩 + 正则）；不是 Roslyn；圈复杂度无数据。
- `!` 其它形式的 36 处是正则近似（`[)\]]!` 后跟分隔符），已抽样确认是 null-forgiving；未排除所有可能的非 null-forgiving 语义。
- 并发工作区：审计期间 HEAD 从 12aa6ccd → b04728e89，约 82 条未提交路径在动（i18n/UX 清理、MainWindow），`test_windows_ux_terms.py` 在审计中出现并 5 passed；本报告的状态可能在几分钟后漂移。
- 未做：发布内部一致性（RELEASE-ARTIFACTS sha / staging xbf / ArtifactsManifest）、Rust/Python 深挖、tier 对照、跨线程写控件、Rust 警告清扫确认。
- 「本轮未重测」= missing（无新证据），不等于已修或已坏。

## F. 结论速览

- v1：13 个 CQ 里只有 CQ-13（TODO=0）可判 implemented，其余 12 个 partial/missing；§3 九条裂缝无一条完全关闭；§4–§8 均 partial。真正「清零」的只有 TODO、empty catch（口径）、async void（白名单口径）。
- v2：A–Q 无一章整体 implemented；最接近的是 F 的 ProcessRunner（=A-06）与 N 的 risk ledger 台账部分。v2 退出标准的所有硬数字均未达（pytest 0F<10m、coverage 80/70、max block≤60、GATES fresh、per-page 行为）。
- v3：22 张编号工单 = **implemented 5**（G-07、G-08、A-06、A-08、T-02）+ **partial 17**；再加 2 个流程验收单元（DoD 模板、度量定义）均 partial = 共 24 项覆盖，无工单级 missing。
- 最低成本、能立刻让门变真的 4 件事：刷新 GATES/SELF_AUDIT（G-06）；给 ratchet --write 加 --force（G-02）；修 null_forgiving 口径与 36 处（A-07）；修 README 静态门清单/CI 列表（docs stats advisory）。
