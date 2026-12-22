# Windows IADE 审计 · 挂账清单（2026-12-21）

> 本件是 `WINDOWS_IADE_AUDIT-2026-12-21.md` 的挂账台账：全部状态 **open**，本轮未动任何源码。
> 优先级：**本轮只挂账；后续以代码质量为优先——要「更准确、更优雅」的高质量，不是「能用就行」。**
> 严重度沿用主报告：S0 阻断/安全失守；S1 主链失效或台账失真；S2 体验/可维护性代价；S3 建议。

## 0. 质量准绳（本台账判「值不值得修」的尺）

| 尺 | 含义 | 本次审计给出的反例 |
|---|---|---|
| 准确 | 语义贴着契约：类型正确、边界明确、失败显式；不靠字符串/约定猜 | `S(bool) == "True"`；request 字段漂移；`--confirm` 写死；只读 op 被 C# 写文件；ProtectionLock digest 与 core 契约相反 |
| 优雅 | 一个概念一个实现：重复清零、抽象薄而清晰、方法只做一件事 | `S()` 54 份、`Err()` 47 份（漂成 11 种）、`OnBack` 48 份、`Call(op)` 包装 40 份；WorkbenchPage 2,764 行 / 138 方法 |
| 一致 | 命名、错误文案、async、写盘（tmp+move）、确认闸、路径守卫全仓一套 | 同一错误 3 种格式；5 处写入用 `File.WriteAllText`，另一处却用 tmp+move；模式表只裁 22/76 个按钮 |
| 可验证 | 质量规则有机检：构建、analyzer、单测、UIA、阈值只降不升 | HEAD 不能构建；无 Analyzer；V6 49 页零测试；CI 4/8 + 假绿 |
| 可演进 | 依赖显式、死代码清零、改一处不用改 47 个文件 | 62 个服务静态 locator / 1,182 处引用；AssemblyViewPage 整页不可达；3+5 个 handler 无入口 |

结论：**「能构建/能点开」只是入场券**。即使四波编译阻断全修完，上表的重复、晦涩、不一致仍要单独作为质量债还。

## 1. 代码质量主轨（Q 系列，优先）

| ID | 对应审计 finding | 质量债 | 为什么不是「能用就行」 | 验收（做完怎么算） |
|---|---|---|---|---|
| Q-01 | CQ-04 | 页面模板复制：`S()` 54 份（3 种体）、`Err()` 47 份（11 种已漂移）、`OnBack` 48 份相同、`Call(op)` 包装 40 份、`OnPageKeyDown` 26 份 | 改一条错误文案要改 47 个文件；同一 core 错误在 3 页显示 3 种格式——准确性已经在漏 | 抽 `PageUi`/`CoreText` 一个实现；全仓定义计数 54→1、47→1；grep 阈值化；单测覆盖错误格式 |
| Q-02 | CQ-05 | WorkbenchPage God class：2,764 行 / 138 方法 / 49 字段 / 97 处 AppServices；`OnAdeApply` 143 行、`RunAssemble` 100 行（粗估 61）、`OnAgentPlan` 96 行嵌套 6 层；全仓 ≥60 行 24 个、≥100 行 4 个 | IADE 主工作台的装配/证据/ADE/Agent 全混在一个 UI 类，逻辑无法单测、改动无法回归 | 把纯逻辑拆成可单测对象（装配、ADE apply/rollback、Agent plan）；WorkbenchPage 只剩编排；方法 ≤60 行、复杂度阈值只降；拆分前后 smoke 断言一致 |
| Q-03 | CQ-06 | 错误处理：catch 289 个 / 空体 75；`async void` 43 个 / 33 个无 try；provenance 写盘失败仍追加「provenance …」成功；15s 超时后迟到失败永远不显示 | 这种失败是「静默的错」，比崩溃更糟；用户看到成功但状态文件不存在 | 统一 Result/错误出口，禁空 catch；`async void` 只留事件入口且有中央异常兜底；写失败不得产生成功文案；每条有测试 |
| Q-04 | CQ-03 | `AppServices` 62 个服务对象的静态 locator：65 个静态属性 / 1,182 处引用 / 75 个页直接摸；205 处 `!`、237 处 `is null`；`Environment` 属性已经遮蔽 `System.Environment` 造成 5 条编译错误 | 依赖不可见不可测，页面与全局状态硬耦合；命名遮盖 BCL 已产错 | 先给每窗一个显式会话/服务桶并收窄静态面（可渐进），新代码零 `AppServices.` 直取；消除命名冲突；为服务层建单测入口 |
| Q-05 | V6-03 + F-ARCH-02 + CQ-11 | 字符串契约：`S(bool) == "True"`（4 页多处判定反转）；471 个 `Call("op")` 字面量 / 431 op；request_fields 2 处漂移；84/431 documented:false | 类型系统能抓住的错让它溜到运行时；契约漂移只能靠记性 | 布尔用 bool；op 常量表/生成枚举；请求字段按 nf-tools schema 校验（测试或运行期）；`== "True"` 清零 |
| Q-06 | A-13 + A-15 | 写盘不统一：Induction/Recording/Reflow/SetParams/RecipeCard/MappingPage/OnAdeApply 用裸 `File.WriteAllText`（崩溃可截断）；别处又用 tmp+move；`recording-replay` 只读 op 被 C# 改写成写；orderId 可 `..` 穿越 | 「有时原子、有时不」比全不原子更难查；只读声明与实现相反是契约错误 | 一个 `AtomicFile.Write` + 一个 `PathGuard`，共享状态写只走它；写操作带 confirm/reason；返回类型表达「写没写」 |
| Q-07 | CQ-02 | 死代码/未接线：`AssemblyViewPage` 全仓零引用；`SlotTasksPage` OnList/OnVerify/OnChain 3 个 handler 无按钮；Editor 5 个块插入 handler；`AppServices.Iade`、`ErrorStage`、AiRouter、BatchService、FeatureRegistry 等零参考；16 个私有方法无引用 | 有代码 = 已实现的幻觉；安全/写路径审查被死代码污染 | 要么接入入口要么删；用 analyzer/引用扫描做零引用门禁；`AssemblyView` 补入口并加 smoke |
| Q-08 | CQ-01/CQ-07/CQ-08/CQ-10 | 可用性/可访问性：76 按钮无 ScrollViewer（默认窗只能看前十到二十个）；ApplyMode 只裁 22/76（OrdersNav 漏注册）；AccessKey 4 组冲突 10 个按钮；151 处 `Foreground="Gray"` 写死、无 ThemeResource；x:Uid/.resw 全 0 | V6 的主入口多数点不到；Quick 模式名存实亡；高对比度/主题坏 | 侧栏可滚动 + 模式表数据化全量覆盖；AccessKey 唯一性检查；主题资源化；i18n 基础件；用 UIA 跑 82 页 |
| Q-09 | CQ-09/CQ-12 | 无 Analyzer / TreatWarningsAsErrors；CS0108×3（Tag 隐藏 FrameworkElement.Tag）、CS0649、CS0219、CS8602×11；XAML 单行最长 929 字符、118 行 >300 | 没有闸的代码质量只能靠自觉；巨型单行属性已直接把 XAML 搞到不合法 | 开 nullable + analyzer 基线；warnings as errors；长行与 XAML 格式化门禁（ratchet） |
| Q-10 | TRD-08/09 + 全篇 | 没有质量闸：HEAD 编译不过；CI 只跑 4/8 工程；App.Core.Smoke 在 CI 不设 `NF_CORE_DLL` 却打印 ok（假绿）；UiSmoke 27 个旧 nav；`verify.sh` 0 处 app/windows | 「质量」如果没有可运行的证伪手段，就只剩口头承诺 | 构建 + XAML 合法性成为 CI 硬门；8 工程全跑，跳过时不得打印 ok；V6 49 页最小 UIA；`verify.sh` 纳入 Windows 子集 |
| Q-11 | CQ-13 + TRD-16 | 量数与文档：91→431、35,118→34,920、172→173、WorkbenchPage 2,211→2,764、UiSmoke 52→83、§9.2/§16 12-13 基线残留；已修的 P1 仍挂旧账 | 数字没有真源就是装饰；读者会被误导做错判断 | 指标由脚本生成才算数；文档只引用生成物；改代码同步改锚点 |

## 2. 硬缺陷挂账（质量修完后按序清；不在本轮动）

- **构建阻断（S0，A-01）**：4 XAML WMC9997 → 16 → 1 → 106 条编译诊断（四波）。任何质量工作之前先让 HEAD 可构建。
- **安全 S0（A-02）**：Portable Export/Backup 把 `iade/keys/ed25519-private.pk8` 与整份数据根进 zip，并留父目录明文 temp。
- **安全 S1**：Portable Merge 无备份换私钥（A-03）；`IadeSigningService.Ensure` 静默重生成覆盖钥匙（A-03）；Studio FFI 无 capability/consent 闸、confirm 写死（A-04）；ADE `StartsWith(root)` 无边界（A-05）。
- **V6 逻辑 S1**：ProtectionLock digest 必失败（A-11 / V6-02）；4 页 `S(bool) == "True"` 判定反转（A-11 / V6-03）；Combo/DomainPack 同步 Python CLI 180s + 发布形不可用（A-10）。
- **功能/数据 S2**：其余见主报告 §5 索引的 SR/V6/F-ARCH/TRD 条目（89 条全在册）。

## 3. 建议实施波次（等指令再开工）

| 波 | 内容 | 出口判据 |
|---|---|---|
| W0 | 恢复构建 + 把构建/XAML 合法性作为硬门（Q-10 前置） | 真源 MSBuild 0 error；App.Core 0 warning；CI 必跑 |
| W1 | Q-01 去重复模板 + Q-05 类型化契约（bool、op 常量、request 校验） | 重复计数降到 1；`== "True"` 清零；新增 helper 有测试 |
| W2 | Q-03/Q-06 错误与写盘统一（Result、空 catch、原子写、confirm） | 空 catch 为 0；共享状态写全走 AtomicFile；每条有测试 |
| W3 | Q-02 WorkbenchPage 拆分（纯逻辑出 UI） | WorkbenchPage 方法≤60 行 / 逻辑可单测；原 smoke 断言仍过 |
| W4 | Q-04 依赖显式化（AppServices 收窄） | 新代码零 `AppServices.` 直取；可单测窗口会话 |
| W5 | Q-07/Q-08/Q-09 死代码、可用性、a11y、analyzer | 零引用清零；ScrollViewer/模式表/A11y 通过 UIA；warnings as errors |
| W6 | Q-10/Q-11 质量闸与文档数字生成化 | CI 全绿；指标有脚本真源 |

> 挂账不含遗忘：以上 ID 与主报告 §5 的 89 条索引互相对得上；任何一条宣称「已修」必须带复跑输出。
