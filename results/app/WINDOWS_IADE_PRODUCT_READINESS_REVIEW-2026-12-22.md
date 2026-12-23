# Windows IADE 产品就绪度深度评审（2026-12-22）— 非 UI/UX 篇

> 继 UI/UX 评审之后的第二轮。范围：产品、分发、可靠性、性能、安全、隐私、质量、支持。方法：对仓库实证 + 「硅谷成熟产品标准」对照。UI/UX 已在 [WINDOWS_IADE_UX_REVIEW-2026-12-22.md](WINDOWS_IADE_UX_REVIEW-2026-12-22.md) 单独记着，本篇不重复。
> 结论一句话：**可以继续用于内部试用/审计演练，不能以「成熟产品」对外上线。** 下面每一格都给了证据和还缺的东西。

## 0. 先回答「现在说可以了？」

不可以。上一轮复跑出来的是**工程门绿**（编译、静态门、core tests、UiSmoke）。那是「没崩、没把代码写坏」的最低线。

从产品就绪度看，当前更像 **preview 阶段的内部工具**：README 自己写着「未签名、未在干净目标机验证，不写成可分发」；安装器签名 `signed: null`；自包含形态启动即崩，只发框架依赖；没有自动更新；没有用户文档/引导；没有遥测来知道用户到底用不用；全量 pytest 跑了 3 小时 19 分还在 89%。这些不是细节，是「能不能交到陌生人手里还不出事」的条件。

## 1. 我用什么标准评

- **SVPG 的 Four Big Risks**（Marty Cagan）：value risk、usability risk、feasibility risk、business viability risk——四个任一不过，产品就失败。 https://www.svpg.com/four-big-risks/
- **Google HEART framework**：Happiness/Engagement/Adoption/Retention/Task success——用在「有没有证据知道用户成功」。 https://research.google/pubs/measuring-the-user-experience-heart-framework/
- **WCAG 2.2 AA**：可访问性不是一句「不声称认证」。 https://www.w3.org/TR/WCAG22/
- **OWASP ASVS / CISA Secure by Design / NIST SSDF**：安全验证、默认安全、出货前有证据。 https://asvs.owasp.org/ · https://www.cisa.gov/securebydesign
- **SRE 的 SLI/SLO/error budget + DORA 的交付指标**：可靠性要可测、发布要可回滚、变更要小而可验证。 https://sre.google/sre-book/table-of-contents/ · https://dora.dev/
- **SemVer / Keep a Changelog**：版本承诺与升级路径。 https://semver.org/
- 以及成熟消费/专业产品的日常标准：**clean-machine install、signed artifact、auto-update、telemetry and crash reporting、user guide, support response, privacy notice 可读、可删除数据、可导出**。

> 评分：0 缺；1 有雏形；2 有工程实践但未成体系；3 有度量与守门；4 可证明地持续改进。

## 2. 成熟度记分卡（非 UI/UX 维度）

| # | 维度 | 分 | 一句判断 | 主要证据 |
|---|---|---:|---|---|
| 1 | 产品叙事/定位 | 1 | 「文档生成工坊」README + Windows IADE 工作台同仓同物，陌生人不知道它是干嘛的 | README 首行；82 页 / 77 导航 |
| 2 | 目标用户 / JTBD | 1 | 默认写给「专家+审计员」；没有初学者的任务路径；Quick 只是少了按钮 | 截图 01/03；UX 评审 |
| 3 | 首次运行 / 激活 | 0 | 没有 Welcome、tour、示例工程；启动直接恢复上次页面（本机落在 Expert 的装配视图） | 截图 01 |
| 4 | 安装 / 分发 | 1 | 未签名、未在干净机验证、无已发布 installer；自包含崩（0xC000027B），仅框架依赖 | `app/windows/README.md` 原文 |
| 5 | 版本 / 更新 | 1 | `0.4.0-preview.2`；grep 未找到 updater；安全补丁要靠用户手动替换 | `app/version.properties`；grep |
| 6 | 可靠性 / 数据完整性 | 2 | atomic write、备份、SafeZip、keys 回归都做了；但单实例锁 fail-open、整体恢复演练未见 | SR-18/20/21；测试记录 |
| 7 | 性能 | 1 | 有 PERF_BUDGET 但 Windows 侧无实测基线；O(nm) DiffLines 未修；全量 pytest 3h19m@89% | SR-23；pytest log |
| 8 | 安全 | 2 | 修了 SR-01/02/04/07/08/09/16/03；SR 剩余 10+ 条；无签名证书；漏洞门禁取决于扫描工具 | findings-security-reliability.md 清单 |
| 9 | 隐私 / 合法 | 1 | 有 PRIVACY/LEGAL/THREAT_MODEL 文档；但用户看不到 Consent/隐私入口；未做法律意见 | docs/APPL*；LEGAL 自述 |
| 10 | QA / 测试 | 2 | 有 20 个静态门、Core.Tests、Smoke、UiSmoke；但全量慢、UiSmoke 依赖桌面且 flaky、无 C# 覆盖率门 | pytest log；UiSmoke 多轮 flaky |
| 11 | 文档 / 支持 | 1 | 139 KB 开发者架构文档；**无用户手册**；README 还写 33 页（实际 82）；SUPPORT 自述单人无 SLA | README；SUPPORT.md |
| 12 | 可观测性 | 1 | 本地 StartupDiag/crash log；grep 无 telemetry/metrics；不知道崩溃率、激活率、留存 | grep；App.xaml.cs |
| 13 | 可访问性 | 1 | 控件 AutomationProperties 多数在；无 WCAG 审计/对照表；页面 x:Uid=0 | 计数 |
| 14 | i18n | 1 | 刚开 .resw 门（2 键）；页面 0 个 x:Uid；英文界面不存在 | 本轮计数 |
| 15 | 架构 / 可维护性 | 2 | ServiceGraph/DI、partial 拆分、质量棘轮；但 WorkbenchPage 1541 行、82 页、多入口 | 本轮改动 |
| 16 | AI 安全 / 可信 | 1 | AI 动作用类型化操作 + confirm；但 prompt 注入、输出评测、成本/隐私控制无证据 | AiActionsService / 未验证 |
| 17 | 商业就绪（定价/SLA/支持） | 0 | 单人维护明确写死；无 SLA、无客服、无商业化材料 | SUPPORT.md / GOVERNANCE.md |

**总评：均值约 1.1 / 4。**「可以内部试用」不等于「可以产品上线」。

## 3. 上线阻断项（除 UI/UX 外，按严重程度）

### P0-A · 「未签名 + 未在干净机验证 + 只有框架依赖」= 分发未成立

这是 README 自己写的（2026-12-13）：**「未签名、未在干净目标机验证，不写成可分发」**；`自包含形态启动即崩（0xC000027B），当前只发框架依赖`；目标机需要 Windows App Runtime 1.7；仓库没有已发布的原生安装包；`RELEASE_ARTIFACTS-2026-12-21.json` 的 `signed` 是 null。
对陌生人：下载→SmartScreen 警告→装 Runtime→可能还少 VC++ 运行库→失败没有反馈。**这一条不解决，上线就只是内部发布。**

### P0-B · 没有自动更新 = 安全补丁无法送达

在 `app/windows/src/**` grep `AutoUpdate|UpdateService|check.*update` 无命中。以现在的安全缺口密度，只靠用户手动换目录不可接受。产品上线要有：签名发布 + 更新签名校验 + 回滚 + 强制安全更新策略。

### P0-C · 安全还有一串未被修完的 S1/S2（我不能说「安全做完了」）

上轮修了 SR-03/07/08/09/16，但至少这些仍开着（出自 findings-security-reliability.md）：
- SR-05 回执验签只认当前本机私钥派生公钥；
- SR-06 service 层写操作有 confirm 写死（页面有勾选，但服务/API 面无统一授权层）；
- SR-10 SecurityService 的 Allow/Redact/Scan 是 demo，不构成控制；
- SR-11 私钥 Windows ACL 只在部分 C# 路径收紧，核心路径没有；
- SR-13 崩溃/错误日志脱敏；SR-17 UI 线程同步重活（只修了两页）；SR-18 单实例锁 fail-open；SR-19 数据根；SR-20 启动超时不取消；SR-21 批处理取消报错；SR-22 非原子覆盖；SR-23 O(nm) LCS；SR-24 裸 catch；SR-25 全量同步。
另外：**Dependabot 列表里没有 nuget 生态**，coverage workflow 里也看不到 C# 覆盖率门。依赖与 coverage 这两块目前是洞。

### P0-D · 全量测试还不是「可信任的绿灯」

- `python -m pytest app/tests -q` 17:44 启动，21:03 仍 89%；当前 89% 已出现 **86 个 F**、6 个 skip，还没到最终清单。
- 这意味着：**没跑完=不知道有多少失败**；3 小时以上的反馈环 = 没人会在提交前跑。需要分片（xdist/分组）和把 slow 测试移出默认 CI。
- 另外发现：17:49 启动的 `python -X utf8 D:\NinFenz\scripts\nf.py combine workbench catalog --root ...\NFStudioData --json` 子进程到 21:03 仍活着（>3h，父进程已不在）。这是异步加载后未取消/杀子进程的孤儿风险，需查证。
- UiSmoke 是真实桌面上跑的：这轮为它补了 SendKeys 容错、ById FindAll fallback、clipboard 环境 SKIP；**它的「绿」依赖不少 luck**。没有一个 headless/模拟环境会让人不敢把它放进 release gate。
- 我们没有 C# coverage；没有 Windows app 的 headless CI 测试；没有 clean-machine E2E。

### P0-E · 没有产品级成功度量，也没有可观测性

没有 telemetry/analytics（grep 无命中）、没有 crash reporting backend、没有激活/任务完成/留存的定义。Google HEART 里的 H/E/A/R/T 目前一个都没有测量。对上线产品：**不知道有没有人成功，等于不知道产品是否活着。** 本地 StartupDiag 只能工程师看。

### P0-F · 用户文档、支持与 onboarding 不存在

- app/docs 有：THREAT_MODEL / QA_PLAN / PERF_BUDGET / ARCHITECTURE 等（工程向）——但只有 `WINDOWS_IADE_ARCHITECTURE.md` 这一份 Windows 架构 139KB；**没有用户怎么用的手册/教程**。
- `app/windows/README.md` 说「33 页」（实际 82）——上线文档自己都对不上。
- SUPPORT.md 明写「离线、单人维护、无 SLA」；没有支持邮箱/SLA/工单系统。
- 没有首次运行向导；上次停在哪页就打开哪页（本机落在 Expert 装配视图）。

### P0-G · 性能没有数据，且有已知大 O 风险

PERF_BUDGET 是「预算+口径」，文档自己说没数据就不写；没有 Windows app 的启动时间、页面打开时间、内存、长列表滚动实测；SR-23 的 DiffLines O(n·m) 在全量文件上在 UI 线程调用仍未修。上线前需要 SLO 与基线。

## 4. 逐项补充（有则夸，缺则点名）

**做得好的（值得保留）**：
- 安全工程意识：SR 审计细到行号；SR-01/02/04 的 keys 回归已经进 App.Core.Tests。
- 默认离线；AI 网络要显式 NetworkEnabled；刚补的 https/loopback 校验（SR-09）。
- 原子写 AtomicFile、剪贴板/zip 有界、DataRootPath 边界，方向是对的。
- CI 有 codeql/sast/scorecard/dependabot/coverage 这些**编排存在**（在仓级）；app-native workflow 会跑 CoreClient tests、App.Core tests、xaml 门、msbuild、unsigned MSIX。
- 文档多：PRIVACY、LEGAL、THREAT_MODEL、QA_PLAN、PERF_BUDGET、I18N、A11Y、DOD、RELEASE_SIGNING 都有。

**还是缺/不够的**：
- 上述文档大多不是 Windows 专属，也没看到它们在 Windows gate 里被执行（QA_PLAN 0 次 Windows 提及）。
- 依赖审计：dependabot 无 nuget；没有 NuGet 漏洞扫描的 workflow 证据。
- 权限/授权：文件系统写盘都逐页手工 confirm；没有角色/权限模型；单用户产品。
- 文档可信度：README 33 页；README 的验证步骤还写 WorkbenchSmoke（旧名）；「平台适配：文件关联/打印」有 README 宣称但打印未实现（README 自己说「打印未实现」）。
- 版本：0.4.0-preview.2 仍是 preview；release artifact signed null；dist 在最近的安全/i18n 改动后未重发（可能已旧）。
- 「Python 3.11 依赖」：只有两处 `PythonExe()` 用 `python`/`NF_PYTHON`；如果目标机没装 Python，ComboWorkbench/DomainPack 直接报错。没有打包/检测/安装引导。
- 无 crash report upload、无 error budget；SRE 的 SLI/SLO 没有。
- 没有用户验收/Usability tests；没有 Beta / dogfood 数据；没有「rollout 1% → 100%」的方案。

## 5. 「可以上线」的退出条件（我建议的）

1. **分发**：有签名的安装包（MSIX 或 MSI），干净 Windows 10/11 上从零安装启动成功，SmartScreen 可过，Windows App Runtime 自带或自动装；一个 uninstaller；`signed` 字段不再是 null。
2. **更新**：签名更新 + 版本回滚；安全更新能送达；有一个「检查更新」的 UI。
3. **质量**：全量 pytest 时间降到 < 30 min（分片/分组）+ 最终 0 失败；C# coverage 有数；Windows CI 不依赖真实桌面；UiSmoke 由 runner 或 mock 驱动。
4. **安全**：SR 剩余 S1/S2 全清或逐条书面接受（risk owner）；NuGet 依赖扫描；签名的私钥保护有官方文档+实测；SecurityService 不再假称控制。
5. **可观测**：崩溃上报 + 最低限度匿名 telemetry + 用户可关闭；3 个 HEART 指标有定义。
6. **用户面**：用户手册 / FAQ / 五分钟 Getting Started；首次启动引导；有 support 通道和 SLA 承诺（哪怕 best effort）。
7. **性能**：启动、首屏、打开 100+ 订单、全量 diff 的实测基线；有 SLO 与回归门。
8. **可访问性/本地化**：WCAG 2.2 AA 的关键检查过；至少 zh-CN + en-US 两个完整语言包。

## 6. 我最先会做的 10 件事（按投入产出）

| 顺序 | 事项 | 为什么 | 类型 |
|---|---|---|---|
| 1 | 修 Quick ModeText 陈旧（三态 loading） + 默认首页 | 用户认为产品坏了 | bug/UX |
| 2 | 签名的安装包 + clean-machine 验证；`signed` 非空 | 上线的物理前提 | release |
| 3 | 全量 pytest 的耗时治理（xdist/分组/剔除 slow）+ 拿清单清 F | 目前没人能等 3 小时 | QA |
| 4 | 关闭 SR 剩余 S1/S2（先 SR-11 ACL/SR-10 SecurityService/SR-23 LCS） | 信任 | security |
| 5 | 自动更新 + 版本检查 | 补丁不能送达=没有修复 | release |
| 6 | 加 crash report/telemetry（可关） + 3 个 HEART 指标 | 不知道有没有人成功 | product |
| 7 | 用户手册 + FAQ + 首次启动 tour + 示例数据 | 现有文档是给开发者的 | docs |
| 8 | 接 NuGet dependabot / C# coverage 门 | 漏洞与盲区 | quality |
| 9 | 性能基线（启动/打开/列表/diff） | 没有就是没预算 | perf |
| 10 | 5 人可用性测试（承接 UX 评审的 P0） | 上文 UX 评审的结果 | UX |

## 7. 局限

- 数字与引用来自 2026-12-22 的仓库状态与本机运行；全量 pytest 尚未结束，失败数不是最终值。
- 未做真实的外部安全渗透测试；未做法律意见。
- 未采访用户/客户；"target user" 是从界面和 README 推的。
- 「是否有竞品/市场」不在此评（未做市场调研）。

