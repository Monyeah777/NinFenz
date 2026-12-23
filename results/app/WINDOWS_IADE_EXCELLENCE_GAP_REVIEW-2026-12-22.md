# Windows IADE 卓越工程质量差距深挖（2026-12-22）

> 前篇「内部构建质量」是**合格线**（能不能算成熟工程）。这篇抬到**优秀线**：不留自证式绿、不靠人记、每项有度量阈值和自动守卫。
> 不是再把 UI/UX 讲一遍，也不谈外部条件（证书、SLA、市场）。只谈仓内、可做、必须做得更狠的工程。
> 基线：HEAD `2fb58146c`。

## 0. 结论：按优秀线，当前是「不合格」，不是「差一点合格」

- 8,734 个 pytest 测试，跑了 3h19m 到 89% 就被 PTC 环境重置杀掉——未见最终 summary；**已见 86 F / 6 skip**。约 **0.65 test/s**。
- 最大成员块 **165 行**（`AppServices.EnsureCore`），143 行 `OnAdeApply`，116 行 `FormPreviewPage.Display`；≥100 行 3 块、≥60 行 26 块。
- `async void` **44**、`CancellationToken` 全文仅 7 次、`.GetAwaiter().GetResult()` 5 处（含启动路径 `RedirectActivationToAsync(...).GetAwaiter().GetResult()`）、`!` 356 处。
- 没有 C# 覆盖率数字；没有性能实测；GATES.json 的 head 还是 12-06 的 5ab6cba（HEAD 是 2fb5814）；README 仍写「33 页」（实际 82）。
- 上一轮修复仍在；但**质量系统的可信度**低于你做的事本身。优秀的标准是：任何人任何时候 clone，都能靠自动门复现「它真的没问题」。

## 1. 深挖出的新事实（这轮扫描/统计得出）

| 项目 | 数字 | 说明 |
|---|---:|---|
| C# 源 | 217 文件 / **36,190 行** | app/windows/src，不含 bin/obj |
| 测试代码 | 8 项目 / 2,310 行 | test/src 行数比 ≈ **6.4%**（粗代理，不是覆盖率） |
| pytest 收集 | **8,734** 个测试 | `--collect-only -q` 5.18s |
| 全量 pytest（实测） | 3h19m → 89%，86F / 6skip，被重置终止 | 不算「跑完」；无最终失败清单 |
| 最大成员块（字符串/注释遮罩后的 brace 扫描） | 165 / 143 / 116 行；≥100 行 3；≥60 行 26 | 全量 2,347 个成员块 |
| `async void` | 44 | 虽已 try/catch，但仍是 fire-and-forget |
| `CancellationToken` | 7 次 | 无取消体系；`Task.Run` 仅 9 |
| `.GetAwaiter().GetResult()` | 5 | 含 App.xaml.cs:114 的 `RedirectActivationToAsync(...).GetAwaiter().GetResult()`（启动线程阻塞） |
| `Thread.Sleep` | 2（源） | AppServices.cs:90；OrderDetailPage.xaml.cs:74（本轮加的剪贴板重试） |
| `!` null-forgiving | 356 | 大多数 `_svc.X!`；Nullable 开着的意义被削弱 |
| 空 catch（含带参数/多行空体） | 6 处；ratchet 的无参正则只数到 5 | AtomicFile、StartupDiag；有 1 个带参数空体漏过守卫 → **不完整守卫** |
| TODO/FIXME/HACK | 0 | 这点好（但可能只是没人写，不代表没有欠账） |
| 未完成债务 | DEBT_LEDGER 目前仍是全 open 的旧账 | 已修不体现 → 反证台账没在维护 |

### 1.1 深挖发现的「假绿/自证」清单（最要命）

1. **全量测试不是绿的**：86 F 在 89% 前就出现；从未看到 summary。CI 会有 app-ci.yml 的全量 pytest，但这么久，PR 反馈不可用。
2. **UiSmoke 的绿是条件绿**：本轮为了让它过，补了 SendKeys 容错、ById FindAll fallback、clipboard 环境 SKIP；`ui-smoke: ok` 不代表这些能力真的验过。
3. **quality_ratchet 只查形式不查语义**：例如「async void ≤ ReportUiException 调用数」不等于每个 handler 的 try/catch 包住；空 catch 只认无参 `catch {}`。
4. **GATES.json 不是 HEAD 的**：head=5ab6cba（12-06）；gates 只有 QA8；self_audit 15/18。拿它当「门」的结论是历史快照，不是现状。
5. **DEBT_LEDGER 全 open**：审计后已修了一堆（SR-01/02/04/07/08/09/16/03、Q-01~Q-11…）却没更新状态 → 台账不能作为风险决策依据。
6. **文档数字手写**：README「33 页」实际 82；「33 页」不是孤例说明：数字没有 generator gate。
7. **「i18n 真资源化」名不副实**：resw 2 个键、页面 x:Uid 0；ModeBox 1 个 x:Uid。门也只是断言这份极小词典。
8. **「ServiceGraph 注入」仍带 fallback**：每页 `_svc = ServiceGraph.Current`，导航参数 `as ServiceGraph ?? _svc` 可空回退；它不是可替换的 DI，只是一个集中 locator 的礼貌写法。
9. **依赖审计/coverage 盲区**：Dependabot 没有 nuget；coverage workflow 里没有 C#；`app-native` 只跑 4 个静态 pytest 文件。
10. **没有 perf/coverage 数的「零」**：没有数就不能说「没问题」；SRE 的话是不测=不知道。

### 1.2 深挖新发现的「运行时资源债」

- **孤儿进程**：本轮在本机看到一个 `nf.py combine workbench catalog --root ...NFStudioData --json` 进程从 17:49 活到 21:03（>3h），父进程已不在。异步 Task.Run 后若页面离开/进程退出，没人取消没人杀。
- **取消缺席**：`CancellationToken` 全文 7 次；`LoadCatalogAsync` / `LoadDraftsAsync` 都没 token；切页/关窗不取消，可能 back 回调再写已卸载的 UI。
- **启动阻塞**：App.xaml.cs:114 用 `.GetAwaiter().GetResult()` 等 `RedirectActivationToAsync`；这就是 UI 线程同步等异步，启动路径不该有。
- **Thread.Sleep(120)×3 在 CopyAddress 的 UI handler 里**（本轮加的），属于以睡眠换重试——在 UI 线程上是明确技术债（应 async 延迟 + cancellation）。
- **44 个 async void** 全包 try/catch 是止血，优秀线是 0 个 async void（`Task` + async event handler 的有限例外需注释登记）。
- **356 个 `!`**：`_svc.Orders!` 这种模式在 `Ensure` 成功后才成立，但编译器检查被 `!` 绕过；一旦顺序变，就是 NRE。

### 1.3 深挖新发现的「结构债」

- Biggest 成员：`AppServices.EnsureCore` 165 行、`WorkbenchPage.OnAdeApply` 143、`FormPreviewPage.Display` 116、`RunAssemble` 88、`ProductionOrderService.BuildAddressStore` 85 …；太多流程仍在一个方法里串着 UI 与业务。
- 前端 page 代码里仍是 JSON 操作：`doc["state"]`、`S(doc["..."])`；状态机与不变量散落；无 typed model。
- `CoreClient` 之后、UI 之前缺「领域服务层」的强类型边界；App.Core 主要是薄包装 + 字符串拼 op；类型化契约只做了一小块。
- App.Core 的大部分 service 方法返回 CoreResponse + JSON；每页再 `S(node["field"])` 解析 → 错误只能在运行时才发现。

## 2. 优秀线标准（把门槛抬起来，不只是合格）

| 维度 | 合格线（上一版） | 优秀线（从今天起应如此验收） |
|---|---|---|
| 全量测试 | 0F | **< 10 分钟**、0F、0 flaky、可并行；失败重跑自动归类 |
| 覆盖率 | 有测试 | C# line ≥ 80% / branch ≥ 70%；**新代码 ≥ 90%**；coverage 进 CI 不得下降 |
| 复杂度 | 能读 | 方法 ≤ 60 行（**硬门 100**）、圈复杂度 ≤ 10；文件 ≤ 800 行（生成代码豁免）；≥60 行已有 26 块 → 0 |
| 空 catch | ≤5 | **0**；不可恢复的必须在受控边界 + 记录 |
| async / 取消 | 全 try 包裹 | **0 个 async void**；凡 >50ms 异步都要 CancellationToken；无 `.GetAwaiter().GetResult()`（UI/启动路径强制 0）；`Thread.Sleep` UI 0 |
| null | 0 warning | 0 nullable warning；`!` 逐条登记/压到 <10，不允许 `_svc.X!` 模式 |
| 数据/契约 | 有契约 | 状态机有 typed model + 属性测试/不变式测试；迁移有版本升级测试；schema 100% documented (0 `documented:false`) |
| 安全 | SR 清主要 | 每条 finding 状态化：fixed(测)/accepted(owner)；SR 未关=0；每 PR 安全回归 |
| 依赖 | Dependabot | NuGet dependabot + lock file + `dotnet list package --vulnerable` 0 + SBOM |
| 文档 | 写对数字 | 从生成器出：`--check` gate，文档数 == 代码数；GATES head == HEAD |
| 性能 | 有预算 | 每个关键路径有 p50/p95（启动/首屏/列表100条/diff1MB）；回归超 10% CI 红 |
| i18n | 有资源 | 页面 x:Uid 覆盖 100% 主界面；zh/en 全；无硬编码 UI 字符串（lint） |
| a11y | AutomationProperties | WCAG 2.2 AA 对照表 + 自动检查（对比度/焦点顺序/键盘可达/zoom） |
| 可观测 | 本地 crash | 结构化事件（event id/时长/结果）本地可导出；复现包一键生成 |
| 文档体验 | 有架构文档 | 5 分钟跑起来 + 常见坑 + ADR；README 的每条命令真实可执行 |
| 风险台账 | 有 ledger | 每行 status/owner/evidence；关闭必须连测试；CI 查「evidence 存在」 |

> 这里定的数字是「优秀」不是「合规」；可以按人力分期，但不能降回「有测试就算」。

## 3. 「更狠」的优先顺序：先让质量系统本身可信，再修代码

| 序 | 关键动作 | 为什么最优先 | 完成判据 |
|---|---|---|---|
| 1 | 从被杀掉的 89% 重跑并**拿全失败清单**；先修 86 F 再谈其他 | 现在的绿色是假象 | `pytest app/tests -q` exit 0 且 <10min |
| 2 | 上 `pytest-xdist`/分组/剔除 slow；把快测分出来 | 8,734 个测试 0.65 test/s 是组织级瓶颈 | 默认门 <10min；slow 单独 nightly |
| 3 | C# coverage + ratchet；先从测数定阈值 | 没数=没质量。行数比 6.4% 只是代理 | coverage report 入 CI，阈值守卫 |
| 4 | 加**诚实守卫**：空 catch 所有形式；async void 语义校验；GATES.head==HEAD；doc numbers generator | 现有棘轮只测形式，给假安全感 | 每条 gate 有反例测试（故意违规要红） |
| 5 | 取消/进程生命周期 | 孤儿进程是实测到的；30k 行里 CancellationToken 7 次 | 进程表/取消 token/关窗清理测试 |
| 6 | 拆 165/143/116 行成员块 → 各自 ≤60；抽纯函数 + 单测 | 结构性复杂度是 bug 母体 | 超 100 行成员块 = 0（除生成） |
| 7 | 压 `!` 356 → 0；删 `GetAwaiter().GetResult()` 特别是启动 | 编译器本来能帮你 | 门禁 |
| 8 | 清 SR 未关（SR-05/06/10/11/13/17-25）并结构化台账 | 这条已讲，但必须用 owners 锁住 | 0 条无 owner/无状态 |
| 9 | NuGet dependabot/lock/漏洞扫描；补 C# coverage workflow | 依赖与覆盖率两个盲区 | CI 有对应 job，0 vuln |
| 10 | 性能/可观测/a11y/i18n 度量 | 好产品的应有之物 | 有数有阈值有 gate |

## 4. 我建议的「优秀」自动门（可写进 quality_ratchet 的下一版）

1. `pytest app/tests -q` < 600s，0F（现在 3h19m 到 89%，86F）。
2. 收集数 ≥ 8,734 且 `--collect-only` 无错（防删测试换绿）。
3. C# line coverage ≥80%，branch ≥70%，PR 只增不降。
4. `grep -R "async void" app/windows/src` == 0（或 <5 且每处有 `// async-void-approved: reason`）。
5. 成员块（遮罩后）>100 行 ==0；>60 行 ≤3 且逐条登记。
6. `catch\s*(\([^)]*\))?\s*\{\s*\}` ==0；`.GetAwaiter().GetResult()` ==0（app 代码）。
7. `GATES.json.head == git rev-parse HEAD`；`DEBT_LEDGER` 无 status=open 且 issue 无 owner。
8. `python scripts/doc_numbers.py --check` ==0（页数/导航/测试数全自动）。
9. dependabot nuget 存在；`dotnet list package --vulnerable` 0。
10. x:Uid 覆盖：页面主界面所有静态文字都有 resw；缺=0。
11. 性能基准存在且未回退 >10%。
12. 一条反例自测：故意往每个 gate 注入违规，必须变红（防「永远绿」的假证明）。

## 5. 反例：我最想先删掉的四句「自我安慰」

- ❌「全量测试以前通过了」→ ✅ 现在 86 F，全量没跑完。
- ❌「UiSmoke ok」→ ✅ 它靠真实桌面 + fallback + SKIP；不是可复现的真实域验证。
- ❌「质量棘轮 15 断言全绿」→ ✅ 只测形式；检查一下空 catch 正则就知道。
- ❌「i18n 做了」→ ✅ 2 个键、页面 x:Uid=0。

## 6. 局限

- 这是代码/仓库层深挖，没有新做用户研究。
- 成员块大小是字符串/注释遮罩后的 brace 扫描；比行号正则可靠，但仍不是 Roslyn 语义 CI（优秀线应上 Roslyn analyzer）。
- 86F 是 89% 时的计数，最终数未知（重跑才知）。
