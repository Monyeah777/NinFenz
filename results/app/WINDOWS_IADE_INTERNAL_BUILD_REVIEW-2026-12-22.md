# Windows IADE 内部构建质量深度评审（2026-12-22）

> 前两篇：UI/UX（记着）与「产品就绪度」有大量**外部条件**（签名证书、干净机、遥测后台、SLA、法律意见、市场）。本篇按你的要求**只评仓库内部可建、可控、可复跑的部分**；外部条件不算分、不列成 blocker。UI/UX 单独记着，本篇不重复。
> 基线 HEAD `2fb58146c`（含 Windows 整改 + 后续安全/i18n 修复）。评分 0–4：0 缺，1 雏形，2 有实践未成体系，3 有度量/守门，4 可证明地持续改进。

## 0. 结论

**内部构建仍没过「成熟工程」线。** 均分约 **1.6/4**。强的部分是安全审计的深度、core/contract 的纪律、刚建立的质量棘轮；弱的部分集中在「**可证明性**」：没有覆盖率数、没有性能数、gate evidence 是旧的、全量测试 3h19m 仍在 89% 且有 86 个 F、文档数字靠手改、子进程可孤儿、并发/取消/锁仍无系统性保证。

不是没有做事——是做完的事**没有以可复跑证据的形式闭环**。下一阶段应该把每一项变成「自动、快、与 HEAD 一致」的内部构建。

## 1. 用的内部工程标准（可查）

- **Google Engineering Practices**：小 CL、必须 code review、测试与提交同体、设计文档/清晰注释。https://google.github.io/eng-practices/
- **OWASP ASVS / CISA Secure by Design / NIST SSDF**：安全要有验证清单与证据、默认安全。https://asvs.owasp.org/ · https://www.cisa.gov/securebydesign
- **WCAG 2.2 AA**（内部可做的可访问性判据）。 https://www.w3.org/TR/WCAG22/
- **SRE：SLI/SLO/error budget**；**DORA**：变更前置时间、部署频率、失败率、恢复时间。https://sre.google/sre-book/table-of-contents/ · https://dora.dev/
- **Google HEART**：成功要可量化。https://research.google/pubs/measuring-the-user-experience-heart-framework/
- **测试金字塔 / shift-left**：小而立得快的 unit 多，E2E 少而稳。
- **单一真源 + 生成化**：数字/契约/文档不靠记性。
- **SemVer / Keep a Changelog**。 https://semver.org/

## 2. 内部构建记分卡（20 维）

| # | 内部维度 | 分 | 判断（证据） |
|---|---|---:|---|
| 1 | 领域正确性 / 不变式 | 2 | core 有契约与 golden；页面仍靠 JSON 字符串字段判断（`Str(doc["state"])` 之类）；没有状态机不变式的统一模型 |
| 2 | 契约 / schema | 2 | 有 CONTRACT 515KB、schema 目录、request_fields 漂移已修；但 84/431 op documented:false 仍在账上（未复核是否变化） |
| 3 | 架构边界 | 2 | ServiceGraph/DI 刚立起；WorkbenchPage 主文件 1541 行、217 个 .cs / 35,974 行；页面层仍含大量业务决策片段 |
| 4 | 错误处理 | 2 | 空 catch 62→5、43 个 async void 有 try/catch + ReportUiException；但 catch 后大多无结构化错误对象/无恢复动作 |
| 5 | 并发 / 进程生命周期 | 1 | 两页加载改 async；复测到一个 17:49 起的 `nf.py combine workbench catalog` 子进程到 21:03 仍活着（父进程已不在）→ 孤儿；无统一 cancellation、无 job 句柄登记；SR-18/20 仍开 |
| 6 | 数据完整性 | 2 | AtomicFile、backup、SafeZip、DataRootPath、order id 校验已补；迁移/版本升级路径仍未见系统方案 |
| 7 | 安全（内部可修） | 2 | SR-01/02/04/03/07/08/09/16 已修并回归；SR-05/06/10/11/13/17-25 仍有 10+ 条；SecurityService 还是 demo |
| 8 | 性能 / 资源 | 1 | PERF_BUDGET 只有口径无 Windows 实测；SR-23 O(n·m) LCS；无 pagination/虚拟化；无内存基线 |
| 9 | 测试系统（速度/稳定/覆盖） | 1 | 全量 pytest 3h19m 仍 89%，**已见 86 F / 6 skip**；UiSmoke 依赖真实桌面且需 fallback/SKIP；C# 无 coverage 门 |
| 10 | 可测试性设计 | 2 | 有纯函数抽取（AgentPlanFactory/WorkbenchPlanText/AdeGraphView）与 App.Core.Tests；8 个测试工程共 2,310 行 test / 35,974 行 src ≈ 6.4% 行数比（粗代理） |
| 11 | 可观测性（内部诊断） | 1 | StartupDiag 写本地 crash；没有结构化事件/SLI；排查靠重放 |
| 12 | i18n 基建 | 1 | 刚开 `x:Uid` + resw 门（2 键）；页面 x:Uid=0；多数文案硬编码 |
| 13 | a11y 内部 | 1 | AutomationProperties.Name 普遍在、Tab 有考虑；无 WCAG 对应表/对比度/焦点顺序测试 |
| 14 | 文档 / 契约漂移 | 1 | `app/windows/README.md` 还写「33 页」（实际 82）；大量数字靠手改；**GATES.json 的 head=5ab6cba（12-06）≠ HEAD 2fb5814**、结果只有 QA8、open_items 3 条；证据不在 HEAD 上 |
| 15 | 构建 / 发布内部一致性 | 2 | MSBuild 0 error；publish staging + xbf 校验；但工具链绑特定 VS MSBuild（README 自述 dotnet build 缺 Appx/PRI 目标）；最近的安全/i18n 改动后未重新走 dist |
| 16 | CI 门完整性 | 2 | app-native 有 build+CoreClient/App.Core tests+4 个 pytest 门；**但 C# coverage 不在 coverage.yml、Dependabot 没有 nuget 生态、UiSmoke 不在 CI、8 个测试工程只进了部分** |
| 17 | 依赖治理 | 2 | 有 dependabot（pip/npm/cargo/docker/actions）、CodeQL/SARIF、scorecard；没有 NuGet；无依赖锁/可复现还原证据（未见 packages.lock.json） |
| 18 | 代码卫生 | 2 | TreatWarningsAsErrors、质量棘轮 15 断言、PageUi/CallOp/CoreOps 去重；仍有超大文件/长方法（未再量化） |
| 19 | 开发者文档 | 1 | ADR/架构文档齐全但巨大（WINDOWS_IADE_ARCHITECTURE 139KB），缺「5 分钟在本机跑起来 + 常见坑」；README 验证命令还写旧 WorkbenchSmoke |
| 20 | 风险台账可追溯 | 1 | DEBT_LEDGER 全部 status=open 的旧快照，未见「已修/接受/owner/deadline」的更新；审计到整改的闭环靠 append 的日志不是结构化状态 |

**均分 ≈ 1.6 / 4。** 3 分以上只有强项指标；阻塞项不在分数而在语义：**「完成的定义」还只是"门没红"**。

## 3. 五个根因（内部可治）

**根因 A · 完成定义过浅**：把「编译过 + 静态门过 + UiSmoke 过」当 done；没有「全量测试 0F、coverage 有阈值、性能有数、gate 与 HEAD 一致」。

**根因 B · 测试太慢、太重 E2E**：全量 pytest 3h+（86F 未清）；UiSmoke 需真实桌面、靠 SendKeys/fallback/SKIP；unit 比例低（8 个测试工程 2,310 行 / 35,974 行 src）。**慢 = 没人跑 = 发现错误越来越晚**。

**根因 C · 数字与证据不随代码生成**：文档的 33 页（实际 82）、GATES.json 的旧 head、DEBT_LEDGER 全 open——都是手工维护失效的例子。没有 generator gate 的 docs 等于装饰。

**根因 D · 缺少系统性的资源与并发契约**：异步化之后没有取消/进程追踪（孤儿 python 3h+）；没有 timeout 的级联语义；单实例锁 fail-open；SR-20 超时不取消。UI 线程上重活的清单是逐项补，不是统一规则。

**根因 E · 风险接受不显式**：SR 剩余 10+ 项、文档说「未验证/边界」的内容散落在 audit 笔记；没有一个 owner/deadline/accept 表来保证上线前已决策。

## 4. 内部优先序（我建议的 Top 15，全部仓内可做）

| 序 | 事项 | 完成判据（可复跑） |
|---|---|---|
| 1 | **清 86 个 F**：等全量结束拿清单；逐条修或标注 skip+理由 | pytest 全量 exit 0、0 unexpected failure |
| 2 | **全量测试 < 30 分钟**：装 xdist 或按测试组拆分，slow 移出默认门 | `time python -m pytest app/tests -q` < 1800s |
| 3 | **C# coverage 进 CI**：dotnet coverage + 最低阈值（先量后定） | coverage.yml 有 dotnet、阈值守卫 |
| 4 | **NuGet Dependabot + 审计**：dependabot 加 nuget、dotnet list package --vulnerable | 自动 PR；CI 报 0 |
| 5 | **gate 证据 freshness**：GATES.json 的 head 必须 == HEAD；run_gates 在 CI 自动跑 | 不匹配即红 |
| 6 | **文档数字自动生成**：页数/导航/测试数从脚本重新生成并 gate（README 33→82 这种错不再有） | generator --check 进静态门 |
| 7 | **清 SR 剩余 S1/S2**：先 SR-11 ACL、SR-10 SecurityService、SR-23 LCS、SR-18 单实例锁 | 每条要么有修复+测试，要么有 owner/接受记录 |
| 8 | **子进程生命周期**：统一进程登记/取消/关窗清理；修 3h 孤儿 | 测试：页面切走/退出后子进程消失 |
| 9 | **UI 线程重活统一规则**：所有同步 CLI/IO/重计算走 Task.Run + 取消 token + busy 态 | 用 grep 门禁，不允许页面直接 sync 调用 |
| 10 | **性能基线**：startup/首屏/100+订单/大文件 diff 的秒数入档、设预算 | PERF_BUDGET 有 measured 数据 |
| 11 | **纯逻辑继续抽**：Workbench 的 RunAssemble/OnAdeApply 等（此前只抽了 3 个） | App.Core.Tests 增加，覆盖率上升 |
| 12 | **逐页功能断言**：49 页静态契约之外，补关键页行为 | 每页至少 1 条行为测试；UiSmoke 非唯一证据 |
| 13 | **i18n 全页面资源化**：x:Uid 从 0→主界面全量、lint 禁硬编码 | gate：页面 x:Uid 缺失数==0 |
| 14 | **DEBT_LEDGER 结构化状态**：每条 finding 有 status/owner/evidence；已修的打勾 | open 列表与 audit 一致 |
| 15 | **重新发 dist/RELEASE_ARTIFACTS**：最近修复后重跑 publish 并校验 | sha256 与 xbf 计数匹配当前构建 |

## 5. 内部「做完了」的定义（Definition of Internal Ready）

1. MSBuild Release x64：0 error / 0 warning。
2. `python -m pytest app/tests -q`：**全量** exit 0、0F，**< 30 min**。
3. C# coverage 有数 + 阈值；核心里有 SLO 的主要操作有性能基线。
4. 每条 SR/DEBT：fixed（带测试）或 accepted（有 owner/理由）——无灰色。
5. `GATES.json.head == git HEAD`，doc numbers 由脚本生成且 gate 绿。
6. 页面里没有 sync CLI 直调；退出后无孤儿进程；错误均有用户可读说明（内部层）。
7. `x:Uid` 主界面全量、有 i18n gate；a11y 有 WCAG 对照检查。
8. 逐页 UIA 打开 smoke（44 页）+ 关键页行为断言跑通。

## 6. 哪些已经做得可以（保留，不要重造）

- 安全审计的深度（findings-security-reliability 逐条给行号/复现）是本仓最强资产。
- core contract/golden 测试体系；`CoreOps.g.cs` 431 个常量；`request_fields` 已同步。
- 刚立的质量闸：quality_ratchet（空 catch / async void / AtomicFile / AppServices 引用 / Call 包装 / ServiceGraph 注入）、xaml wellformed、v6 页、i18n 门（24 passed）。
- `TreatWarningsAsErrors`、page 拆分（WorkbenchPage 4 partial）、ServiceGraph 从静态 locator 变真实存储、82 页导航参数注入。
- 本地诊断 StartupDiag 至少把错误落到本地文件；Audit 与 REMEDIATION 记录非常详尽。

## 7. 局限

- 本篇是仓库 + 本机实证，没做外部用户测试/外部渗透；那些按你的要求不计。
- 部分计数是 2026-12-22 当晚的快照（pytest 尚在跑，86 F 不是最终）。
- 行数比 ≠ 覆盖率；coverage 还没有数——正是问题 #3。

