# Windows IADE 全量审计（2026-12-21）

> 范围：`app/windows/**`（WinUI 3 壳 82 页 + NFStudio.App.Core 111 个 .cs + NFStudio.CoreClient）及它经 `nf_app_core_call` 使用的 `app/core` 契约面。入口文档 `app/docs/WINDOWS_IADE_ARCHITECTURE.md`（1189 行，2026-12-21 重核版，工作区未提交 +113/−19）。
> 取证时刻：2026-12-21，HEAD `557e92f08`。本轮**只读审计**：未改 `app/` 或任何受版本控制文件（`git status --short -- app/windows` 为空）；构建阻断只在 `.nf-logs/win-audit-2026-12-21/` 的 scratch 副本上逐层验证（4 处 XAML 转义 + 3 处 C# 修复），不碰真源。
> 证据等级：**A 实测** = 本轮命令 + 输出；**B 静态** = 源码/契约阅读；**C 未验证** = 只有代码，未跑成。
> 细分报告：本目录 `WINDOWS_IADE_AUDIT-2026-12-21/` 下 5 份 findings（89 条：S0 2 / S1 16 / S2 50 / S3 21，跨报告重复未合并）+ 构建日志。

## 0. 一页结论

**当前 HEAD 的 Windows 壳不能构建，V6 的 49 个新页面从未编译通过、从未被自动化测试覆盖，现存发布物停留在 12-14 的 33 页快照。** 本轮把「静态规模很大」与「可交付现状」分开：源码确实有 82 页、199 个 .cs、431 个被调用的核心 op，但其中一批页面调用了 CoreClient 不存在的 API。

十条最重结论（详证见 §3 与附录）：

1. **[S0] 构建阻断**：MSBuild Release x64 直接在 4 个 XAML 上报 WMC9997（属性值里裸 `<`）；在 scratch 只转义这 4 处后，再依次暴露 16 条 C# 诊断、1 条缺 using、106 条 API/明确赋值错误（合计 123 条 C# 诊断），涉及 `CoreResponse.StructuredContent`（50 处）、`CoreError.Path`（48 处）、`AppServices.Environment` 遮蔽 `System.Environment`（5 处）等（A-01）。
2. **[S0] Portable Export 把 Ed25519 私钥打进 zip**：只跳过 `backups/`，整份数据根（含 `iade/keys/ed25519-private.pk8`）进可分享 zip，并在数据根父目录留下永不清理的明文临时副本（A-02 / SR-01）。
3. **[S1] 同上一条的利用链**：Portable Merge 对 base 里没有记录的本地文件无备份覆盖；`IadeSigningService.Ensure` 在公钥缺失或钥匙损坏时静默重生成并覆盖私钥（旧回执立即验签失败）；Studio 的 FFI 直调没有 capability grant / consent 层，多个 service 把 `confirm` 写死 true（A-03/A-04）。
4. **[S1] 主窗口 76 个导航按钮塞在无 ScrollViewer 的 180px StackPanel**：默认窗口最高 800 DIP，按钮总高估算 2,432–3,032 DIP，绝大多数 V6 页面在默认窗口下点不到（CQ-01）。另有 `AssemblyViewPage` 全仓零引用、`SlotTasksPage` 的 3 个已实现 handler 无按钮、Editor 的 5 个块插入 handler 无按钮（CQ-02 / TRD-14）。
5. **[S1] 测试与门禁不覆盖 V6**：51 个 V6 service 只有 2 个被测试按名引用，49 个 V6 页按类名 0 引用；UiSmoke 的 nav 断言仍是 27 个旧名；CI 只跑 8 个工程里的 4 个，`App.Core.Smoke` 在 CI 不设 `NF_CORE_DLL` 却仍打印 `studio-core-smoke: ok`（假绿）；`verify.sh` 0 处 `app/windows`（TRD-08/09/13）。
6. **[S1] 发布物过期 + gate 红**：`dist/win-x64` 82 文件 / 80,892,311 bytes、Pages xbf 33/82、最新文件 12-14（V6 首提交 12-15）；`dist/RELEASE-ARTIFACTS-win-x64.json` 还是 12-12 的 size，照文档 §14.2 跑 `release_gate --allow-unsigned` → ok:false / hashes_ok:false / exit 1；`publish.ps1:50` 在编译前先 `Remove-Item` 目标目录（TRD-03/04/05）。
7. **[S1] 文档的「重算」数有错**：C# 唯一调用 op 写 91，实测 **431**（471 个调用点 / 57 文件）；C# 行写 35,118，实际 **34,920**；Rust .rs 写 172，实测 **173**；WorkbenchPage 写 2,211 行，实测 2,764。错误根因分别是只统计 `\.Call("`（91 个）和把 199 个文件尾空串算成行（+198）（A-09 / F-ARCH-02 / TRD-16）。
8. **[S1] V6 两处门/锁判定错**：ProtectionLockPage 的「digest 留空由核心复算」与 core 契约矛盾（core 要求 64 hex，空值 NF-PL-004；页面无算 digest 入口）→ 创建保护锁必失败；`Consistency/Rebuild/WorkspaceBundle/Regression` 用 `S(bool) == "True"` 比较 JSON 布尔（实际为小写 `true`）→ 通过被显示为未通过（A-11 / V6-02/03）。
9. **[S1] ComboWorkbench / DomainPackWizard 两个 V6 服务绕开核心 ABI**：`Process.Start("python")` 调仓库 `scripts/nf.py`，在 `OnNavigatedTo`/按钮 handler 里同步 `WaitForExit(180000)`（可冻 UI 180 秒）；发布包不带 Python/脚本 → 离开仓库 checkout 后两页 NF-E-005；多处 `--confirm` 写死且页面无确认框（A-10 / SR-15 / F-ARCH-05/06）。
10. **[S2] 结构性债**：`Ensure` 发布段里还在 new 两个服务、异常不回滚已发布静态属性；`AppServices` 是 62 个服务对象的全局 service locator（1,182 处引用）；WorkbenchPage 2,764 行 / 138 个方法；`S()` 54 份、`Err()` 47 份（已漂成 11 种）；`catch` 289 个中空体 75；43 个 `async void` 中 33 个整段无 try。

**正面确认**（避免只列坏消息）：App.Core 单独 `dotnet build` 通过（0 warning / 0 error）；431 个被调 op 全部在 `nf-tools.json` 登记，无动态拼接绕过；`HomePaths` 已是唯一数据根（无硬编码 USERPROFILE），ABI 已校验；84 个 XAML 的事件 handler 引用全部能解析；1,634 处 `AutomationProperties.Name`、230 处 `LiveSetting`；无 TODO/FIXME、无 NotImplementedException；API Key 只在内存不落盘；Python 子进程用 `ArgumentList`（无参数注入）。

---

## 1. 审计体系：6 层 26 项（先立专业层面，再给判定）

判定：**红** = 已证实阻断/高危；**黄** = 部分成立、有缺口；**灰** = 本轮无法验证；**绿** = 通过。

| 层 | 项 | 检查的问题 | 本轮判定 |
|---|---|---|---|
| **L1 需求与能力** | 1.1 能力覆盖 | STRATEGY §〇 的 IADE 定位（IDE+ADE 统一工作台）↔ 实际实现；V6 六组能力是真落地还是只有页面 | 红：V6 49 页只有静态代码；构建阻断；保护锁/一致性判定两处逻辑断路 |
| | 1.2 可达性 | 每页/命令是否有真实的从主窗口到它的用户路径（不只是 Navigate(typeof) 存在） | 红：76 按钮无滚动 (CQ-01)；AssemblyViewPage 无引用；SlotTasks 3 个 handler 无按钮；Editor 5 个 |
| | 1.3 端到端闭环 | 导入→块/标注/claim→装配→门→交付→回库，几段真连 | 灰：HEAD 不能构建，无法实跑；12-13 基线有实测，V6 后没有 |
| | 1.4 台账真实性 | FeatureRegistry（目标）/ PLATFORM_MATRIX（现状上界）/ APP_FEATURES（格子声明）三口径 | 黄：三口径问题仍在；§0/§18 新重算数多处错（91/35118/172） |
| **L2 架构与契约** | 2.1 分层依赖 | App → App.Core → CoreClient → nf_app_core 方向；绕开核心语义通道的例外 | 黄：方向正确；2 个 V6 服务走 Python CLI 绕开 ABI；FFI 直调无 capability 闸 |
| | 2.2 核心契约 | op 名/登记表/request 字段/schema/exit code/C ABI 与 C# 调用面一致 | 黄：431 op 全部登记、0 未登记；2 处 request_fields 漂移；84/431 被调 op documented:false；只读 op 被 C# 写文件 |
| | 2.3 状态与数据所有权 | HomePaths 唯一根、静态单例、session 持久化、跨页/跨窗状态 | 黄：单根与 ABI 已修；62 个服务的静态 service locator；Ensure 非原子；跨窗共享草稿 |
| | 2.4 重复实现与熵 | 同一语义多套实现与漂移风险 | 红：两套回执（核心在用/C# 未用）；S() 54 份、Err() 47 份漂成 11 种；OnBack 48 份；Call 包装 40 份 |
| **L3 正确性与数据完整性** | 3.1 业务逻辑正确性 | 状态写回目标、字段拼装、参数顺序、边界条件 | 红：ProtectionLock digest、S(bool) 比较、HumanConfirm ai_origin、FindRecipeDoc 版本、MyActions 写路径等 |
| | 3.2 写路径原子性/幂等 | tmp+rename、事务、失败闭合、部分成功 | 红：多处裸 File.WriteAllText 非原子（Induction/Recording/Reflow/SetParams/RecipeCard/MappingPage/OnAdeApply）；Portable 合并无备份覆盖 |
| | 3.3 输入边界与错误传播 | 空/超长/非法路径/缺失文件/编码；错误码映射与可见性 | 黄：坏 JSON 会抛到全局 UnhandledException；CS0165×2/CS0136×1；空 catch 75/289；async void 33 无 try；15s 超时后的失败永不显示 |
| | 3.4 跨入口一致性 | Workbench / Iade / V6 新页同一动作是否同一结论 | 灰：V6 页零 UIA；文档记录的 Workbench↔Iade 能力不对称仍在 |
| **L4 安全、隐私与信任** | 4.1 路径与文件系统 | 包含性判据、zip slip、符号链接/重解析点、任意读写 | 红：ADE `StartsWith(root)` 无目录边界（同前缀兄弟目录）；订单 id `..` 穿越；zip 无 zipsec（无大小/压缩比上限） |
| | 4.2 密钥/签名/授权闸 | Ed25519 私钥 ACL、receipt 只读、consent/confirm/reason、grant 边界 | 红：Portable 导出带私钥；Merge 覆盖私钥；Ensure 静默重生成；FFI 无 capability；confirm 硬编码 true |
| | 4.3 注入面 | Process.Start 参数、HTTP endpoint、命令拼接、AI 输出落盘 | 黄：`ArgumentList` 正确无注入；AiProvider BaseUrl 可为 http 明文发 Bearer；SecurityService 未接执行面 |
| | 4.4 隐私 | API Key 是否落盘/进日志、环境采集脱敏、崩溃日志 | 黄：API Key 只在内存（好）；Portable/Backup/日志未脱敏；zip 带走整份数据根 |
| **L5 可靠性与性能** | 5.1 并发与线程 | async void 无兜底、阻塞 UI、锁与共享静态状态、跨线程调度 | 红：43 async void 中 33 无 try；Combo/DomainPack 同步 180s；TaskCenter 同步；DiffLines O(n·m) 在 UI 线程 |
| | 5.2 崩溃恢复与持久化 | 崩溃日志、单实例锁、启动恢复、临时目录、大对象生命周期 | 黄：有崩溃日志/启动恢复/会话；单实例锁 fail-open 且非原子；临时目录不清理；session 固定 .tmp 名 |
| | 5.3 外部依赖与超时 | core 加载 15s 超时/重试、HTTP 超时、子进程取消 | 黄：15s+重试+Recovery 在；超时后迟到失败不显示、超时后同步 Ensure 可冻 UI；WaitForExit 前已起 ReadToEndAsync（无管道死锁） |
| | 5.4 性能与资源 | 启动 SLO、大文件、N+1 读盘、内存峰值 | 黄：12-14 SLO 不覆盖 V6（62 个服务）；V6 后无实测；ProductionOrderService 全扫 orders 每单一次 order-check |
| **L6 工程保障** | 6.1 测试有效性 | 单测/集成/UIA 的断言强度、覆盖、可复跑、假绿 | 红：V6 零覆盖；UiSmoke 27 nav；WorkbenchSmoke p2 接受“重建 0” PASS；App.Core.Tests 48 checks 是旧面 |
| | 6.2 CI 与门禁 | workflow 覆盖面、verify.sh 是否含 Windows、批准链/新鲜度 | 红：CI 4/8 工程；App.Core.Smoke 无 NF_CORE_DLL 假绿；verify.sh 0 处 app/windows；op 测试阈值仅 >=50 |
| | 6.3 构建/发布/供应链 | 可复现、warnings、发布目录新鲜度、签名、版本一致、MSIX | 红：HEAD 不能构建；dist 33/82 xbf；dist manifest 过期 gate 红；publish.ps1 先删后建；unsigned；版本手工副本 3 处 |
| | 6.4 可维护性/代码质量 | 文件/方法体量、复杂度、重复、死代码、命名、magic number | 红：WorkbenchPage 2,764 行；≥60 行方法 24 个、≥100 4 个；重复 helper 40–54 份；死代码多处 |
| | 6.5 可用性/可访问性/本地化 | 侧栏滚动、AccessKey、AutomationProperties、i18n、错误 UX、确认框 | 黄：AccessKey 冲突 4 组 10 个按钮；151 处 Foreground=Gray 写死；x:Uid/.resw 全 0；AutomationProperties.Name 1,634 处算正面 |
| | 6.6 文档真实性与可追溯性 | 数字/锚点/结论与代码一致；未实测声明清楚；过期清单 | 黄：91/35118/172 等错；§2/§4.1/§9.2/§16 是 12-13 基线残留；已修的 P1 仍挂旧账；§18.5 有“未逐段重写”声明 |

**标准映射**：L1 = ISO/IEC 25010 Functional suitability；L2 = Maintainability/Compatibility（CISQ Maintainability）；L3 = Functional correctness/Reliability；L4 = Security（CISQ Security）；L5 = Reliability/Performance efficiency（CISQ Reliability/Performance）；L6 = Maintainability/Usability 与验证/供应链保障。NF 五维对应：静态可核验 = L6.1–6.3，动态可执行 = L1/L3，架构纯度 = L2/L6.4，资产密度 = 未单列（本轮只审代码面，不审内容资产），文档可执行性 = L6.6。

**严重度**：S0 数据损坏/安全失守/必然失败；S1 主链失效或证据/台账失真；S2 明显体验或可维护性代价；S3 建议项。

---

## 2. 方法与证据链

**对象盘点（复算过）**：`app/windows/src` 199 个 .cs（34,920 行，排除 bin/obj）；84 个 XAML = 82 个 Page + App + MainWindow；NFStudio.App.Core 111 个 .cs（60→111，V6 加 51）；`app/core/src` 173 个 .rs（含 src/bin/nf-app-core.rs；文档写 172）；`app/nf-tools.json` 855 op（documented 486）；8 个 Windows 测试工程；仓库 V6 窗口 `af341b914..e8472a6ea` = 43 commits / 162 files / +28,793 / −9（一致）。

**本轮实际执行的取证**：
- 源码计数/正则/可达性/契约扫描（Python，脚本在 `.nf-logs/win-audit-2026-12-21/`）：82 页、76 Button、75 Navigate 目标、431 op、服务数、catch/async void 计数、accesskey 重复等。
- XML 解析 84 个 XAML（ElementTree）→ 4 个 not well-formed。
- 真源 MSBuild Release x64 → 4 条 WMC9997，日志 `logs/msbuild-release.log`。
- 在 scratch 副本（`.nf-logs/win-audit-2026-12-21/buildtest/`，未改真源）按波次转义/修补后重跑 MSBuild → 16 / 1 / 106 条诊断，日志 `logs/msbuild-scratch{,2,3}.log`。
- `dotnet build app/windows/src/NFStudio.App.Core/NFStudio.App.Core.csproj -c Debug --nologo -v:minimal` → 成功，0 warning / 0 error（10.32s）。
- `python -m pytest app/tests/test_windows_ops_registered.py -q` → 1 passed。
- 5 个并行子审计（arch-contract / code-quality / security-reliability / v6-surface / test-release-docs），全部只读；原样报告在附录。security 子审计还编译了仓库原文的 `PortableService.cs` / `BackupService.cs` / `IadeSigningService.cs` 做 harness 实测。

**未做（盲区，详见 §6）**：未跑 UIA（UiSmoke / WorkbenchSmoke / IadeSmoke）——HEAD 构建不出来，跑不了；未跑完整 `verify.sh` 与全量 pytest；`app/core` 只做契约面阅读，未逐条审 173 个 .rs、未跑 `cargo test`；未做真实利用/压测（zip bomb、TOCTOU、大数据 DiffLines 均据静态）。

---

## 3. 关键发现（跨报告归并）

### A-01 [S0] HEAD 构建阻断：4 条 WMC9997 + 123 条 C# 诊断

**实测**。真源直接 `MSBuild app/windows/src/NFStudio.App/NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal` → 4 条 `Xaml Xml Parsing Error error WMC9997`，全是属性值里的裸 `<`：`Pages/DeliveryFormPage.xaml:10`（`<root>`）、`Pages/DomainPackWizardPage.xaml:19`（`<类别>:M`）、`Pages/ReferenceImpactPage.xaml:70`（`ref_<16hex>`）、`Pages/WorkspaceBundlePage.xaml:52`（`<order>` 等）。ElementTree 独立复核：84 个 XAML 中正好这 4 个 not well-formed。

在 scratch 副本里只转义这 4 处后，MSBuild 又依次暴露：
- 第 2 波 **16 条**：`Pages/OrderDetailPage.xaml.cs:761` 把保留字 `lock` 当参数名（`FillLockPackages(JsonObject? lock)`，12 条 CS1001/CS1003/CS1525…）；`Pages/SlotTasksPage.xaml.cs:309-310` 字符串字面量里是真实换行（4 条 CS1010/CS1002）。
- 第 3 波 **1 条**：`Pages/RecipePage.xaml.cs:137` 用了 `CoreResponse` 但文件缺 `using NFStudio.CoreClient;`（CS0246）。
- 第 4 波 **106 条 / 26 个文件**：CS1061×103 + CS0165×2 + CS0136×1。其中 `CoreResponse.StructuredContent` 不存在 50 处（7 页）、`CoreError.Path` 不存在 48 处（24 页）、`AppServices.Environment` 属性（`AppServices.cs:49`）遮蔽 `System.Environment` 致 5 条 CS1061、`CandidatesPage.xaml.cs:176` 与 `PackageSourcePage.xaml.cs:235` CS0165、`MappingPage.xaml.cs:382` CS0136。

**接口根因**：`NFStudio.CoreClient/CoreClient.cs:10` 的 `CoreResponse` 只有 `(Ok, Exit, Result, Error)`，`:8` 的 `CoreError` 只有 `(Code, Message, Fix, Exit)`；全 src 无 `StructuredContent` 定义。git 历史里 `StructuredContent` 只出现在 V6 新增页面，CoreClient 最后一次改动在 V6 之前的 `af341b914`。**即 V6 页面是按一份不存在的 CoreClient API 写的，或从未编译过**。

**佐证**：`bin/x64/Release/.../Pages` 只有 36 个 xbf（12-16），`bin/x64/Debug` 38 个，源 82 页；`dist` 33 个。当前源码没有被整体成功编译过。

**复跑**：文档同款 MSBuild 命令（见 §8）；日志 `logs/msbuild-release.log`、`logs/msbuild-scratch.log`、`-scratch2.log`、`-scratch3.log`。

### A-02 [S0] Portable Export 把 Ed25519 私钥与整份数据根打进 zip（SR-01，实测 harness）

`PortableService.Export`（`PortableService.cs:15-33`）遍历 `root` 下全部文件、仅跳过 `backups/`（`:23`）——其中包含 `iade/keys/ed25519-private.pk8`；`TempDir` 把整个复制品建在数据根**父目录**（`:91-97`），永不清理（`RunMaintenance` 清不到）。`BackupService.Create`（`BackupService.cs:25-38`）同理只跳过 `backups/`。子审计把仓库原文编成 harness 实测：`EXPORT_TEMP_HAS_PRIVATE_KEY=True`、`BACKUP_CONTAINS_KEY=True`。影响：任何把「导出便携包/备份 zip」分享出去的路径都在泄漏本机签名私钥与整份 state/logs。

### A-03 [S1] 私钥可被覆盖/静默重生成：Portable Merge 与 IadeSigningService

- `PortableService.cs:72-79`：`baseHash.Length == 0` 的分支直接 `Copy` 覆盖本地文件，不备份、不计冲突；`Import(overwrite:true)` 同。harness：只含 `iade/keys/ed25519-private.pk8` 的 manifest zip → 报告 `Ok=true conflicts=0`、私钥被换、`backups/` 未创建（SR-02 [S1]）。
- `IadeSigningService.cs:66-92`：只要私钥或公钥**任一文件缺失/损坏**，就走 `GenerateKeyPair` 并 `File.WriteAllBytes` 覆盖两个钥匙文件（注释还写“坏钥匙不静默覆盖”）。harness：删公钥 → 公钥/私钥都变、旧回执 `RECEIPT_VERIFY_AFTER_REGEN=False`（SR-04 [S1]）。
- 回执验签只认「当前本机私钥派生公钥」（无 key id / 无内嵌公钥）：换钥或换机后旧回执全废（SR-05 [S2]）。

### A-04 [S1] Studio 的 FFI 直调没有 capability/consent 层，confirm 多处写死 true

`app/core/src/ffi.rs:39-54` 的 `nf_app_core_call` 只取 `op`/`in` 就 `ops::dispatch(op, params)`，capability 检查只有显式调用才生效；MCP 的 consent 只在 Python ingress（`scripts/nf.py:2263-2292`）。Studio 走 FFI，实际闸门只剩各 op 自己的 `confirm` 布尔；而 `ComboWorkbenchService.cs:131,136,174,176` 与 `DomainPackWizardService.cs:166` 把 `--confirm` 写死，页面 `OnNew`/`OnSave`/`OnCompatSave` 无任何确认控件；`IadeWorkspaceService.Restore` 等也硬编码 `confirm=true`。service 注释里「capability edit + consent 由核心校验」对 Studio 路径不成立（SR-06 [S1]）。

### A-05 [S1] Workbench ADE 直写：路径边界用 `StartsWith(root)`（无分隔符）且非原子

`WorkbenchPage.xaml.cs:2278`、`:2323` 用 `path.StartsWith(root, OrdinalIgnoreCase)` 做包含性判断，没有尾分隔符 → `C:\...\NFStudio-xxx` 这类同前缀兄弟目录可过；随后 `File.WriteAllText` 直接覆盖 artifact/code/dataset，无确认、无原子写；回滚栈只内存，`OnAdeRollback` 先 Pop 再写（写失败丢条目）（SR-07 [S1]）。

### A-06 [S1] 可达性：76 按钮无滚动 + 整页/多个 handler 无入口

- `MainWindow.xaml:21-106` 的导航容器是普通 `StackPanel`（无 `ScrollViewer`，全文件 0 命中）。`StartupActivation.cs:12,18` 默认窗口高 ≤800 DIP，76 个按钮×32 + Spacing 8×75 ≈ 3,032 DIP。默认窗口下只能露出前十几到二十个；V6 的 49 页主入口多数不可见（CQ-01）。
- `AssemblyViewPage`（页 171 行 + xaml 86 行 + service 48 行）全仓无 `Navigate(typeof(...))`、无 XAML 引用（TRD-14 / CQ-02）。其余 81 页至少有 Navigate(typeof)。
- `SlotTasksPage.xaml.cs:242 OnList` / `:314 OnVerify` / `:329 OnChain` 三个已实现 handler 在 XAML 与全 .cs 里零引用；`EditorPage.xaml.cs:46-55` 的 5 个块插入 handler 无按钮；死代码还有 AppServices.Iade (IadeReceiptService)、ErrorStage（只写不读）等（CQ-02）。

### A-07 [S1] 测试与 CI 不覆盖 V6，且有假绿

- 51 个 V6 service 只有 `CapabilityCatalog`（App.Core.Tests）与 `ProductionOrderService`（App.Core.Smoke 的 `NF_CORE_DLL` 块内，CI 永不进）被测试按名引用；49 个 V6 页只有 Orders/OrderDetail 被 UiSmoke 流程触及；UiSmoke 的 nav 列表 = 27 个旧名（原 26 + Orders）；WorkbenchSmoke 未动、code 模式只 Sleep 2500 + 进程存活、p2 接受“重建 0” PASS（TRD-08 / TRD-12）。
- CI `.github/workflows/app-native.yml` 只跑 4/8 工程（CoreClient.Tests、CoreClientSmoke、AiSmoke、App.Core.Smoke）；App.Core.Smoke 在 CI 不设 `NF_CORE_DLL` → 57 个核心集成 return 门控全跳，末尾仍打印 `studio-core-smoke: ok`（假绿）；UiSmoke / WorkbenchSmoke / IadeSmoke / App.Core.Tests 完全不进 CI；`verify.sh` 0 处 `app/windows`（TRD-09/13）。
- `test_windows_ops_registered.py:33` 只断言 `len(calls)>=50` 与名字在 nf-tools；不校验 request 字段，不覆盖 Python 桥。实跑 1 passed（431 op 全登记，0 未登记）。

### A-08 [S1] 发布物过期、gate 红、publish 脚本先删后建

- `app/windows/dist/win-x64`：82 文件 / 80,892,311 bytes，`Pages/*.xbf` 33/82（全是旧 33 页），最新文件 12-14 14:39:39（V6 首提交 12-15 13:25）；`bin/x64/Release` 36/82 是 V6 中段。
- `dist/RELEASE-ARTIFACTS-win-x64.json` 还是 12-12 的 size（54,962,963）；照文档 §14.2 跑 `python app/scripts/release_gate.py --manifest app/windows/dist/RELEASE-ARTIFACTS-win-x64.json --allow-unsigned` → `ok:false / hashes_ok:false / exit 1`。换 `results/app/RELEASE_ARTIFACTS-2026-12-14.json` 才 ok:true —— 两份 manifest 并存，一份过期。
- `publish.ps1:50` 在 MSBuild 之前 `Remove-Item $OutDir -Recurse -Force`；当前 HEAD 上执行会先删掉现有 dist 再失败；`:71-77` 无条件拷贝 bin 剩余 xbf，不校验 xbf 覆盖页面数；release_artifacts/gate 只哈希不判页覆盖（TRD-04）。

### A-09 [S1] 文档「重算」数错与过期面

详见 §4 核验表。最重的：**91 → 431**（`\.Call("` 窄口径只数了直接 `_client.Call`；本类 `Call("op", req)` 包装器 340 个没算）；**35,118 → 34,920**（`split("\n")` 把 199 个文件尾空串算成行，差 198）；**172 → 173**（漏 `app/core/src/bin/nf-app-core.rs`）；WorkbenchPage 2,211 → 2,764、XAML 436 → 462；UiSmoke 52 项 → 83 个 Check 位点；§3.1 “12 个服务” → 62 个服务对象；§4.1 “28 个导航” → 76 个 Button；§9.2 “164/167 op / digest 4a77…” → 855 / digest bb41883597dc…。

### A-10 [S1] ComboWorkbench / DomainPackWizard 同步跑 Python CLI，发布形态不可用

`ComboWorkbenchService.cs:60-116` 与 `DomainPackWizardService.cs:55-112`：`Process.Start(python)` → 仓库 `scripts/nf.py`，`WaitForExit(180000)`；页面 `OnNavigatedTo`→`LoadCatalog`/`LoadDrafts` 与按钮 handler 全是同步 void（`ComboWorkbenchPage.xaml.cs:55-79`、`DomainPackWizardPage.xaml.cs:43-66`）→ UI 线程最长冻 180 秒。发布目录没有 Python/scripts（dist 只带 App 文件 + ocr）→ 离开仓库 checkout 即 `NF-E-005`。`FindRepoRoot` 从 BaseDirectory/CurrentDirectory 向上找 `scripts/nf.py`。`ArgumentList` 用法正确（无注入），`ReadToEndAsync` 先起读（无管道死锁）——这两点是正面的。

### A-11 [S1] 两处 V6 门/锁判定必错：ProtectionLock digest 与 S(bool) 比较

- `ProtectionLockPage.xaml:27,38` 写「digest 可留空由核心复算」；`ProtectionLockPage.xaml.cs:156-168` 原样传 `DigestBox.Text`，服务 `ProtectionLockService.cs:57` 空则不发 `digest`；core `app/core/src/protection_lock.rs:607-610` 要求 64 位小写 hex，空值直接 `NF-PL-004`。`ProtectionLockService.Digest`（`:39`）无页面引用 → 页面主写操作必失败（V6-02）。
- `ConsistencyPage.xaml.cs:233`、`RebuildPage.xaml.cs:249`、`WorkspaceBundlePage.xaml.cs:127,186`、`RegressionPage.xaml.cs:319` 用 `S(bool) == "True"`；`System.Text.Json.Nodes` 的 `bool.ToJsonString()` 是**小写 `true`** → 真正的通过报告显示“未通过/报告被改/不完整/永久 stale”（V6-03）。

### A-12 [S2] Ensure 不是原子事务；AppServices 是 62 个服务的静态 locator

`AppServices.cs:200-244` 已把 Production/Workbench 等几十个静态属性发布，`:245` 还在 `new AssemblyViewService(client, home)`、`:246 new HumanConfirmationService(...)`；`:258-265` 的 catch 只 `client.Dispose()`，不复位已发布属性。异常后 `Ensure()` 的快速路径 `if (Workbench is not null) return true;`（`:82`）——重试会误报成功，留下半套服务 + 已释放 client（F-ARCH-03）。服务计 62 个对象（63 个构造表达式，`DeliveryService(new ProductionService(client))` 多建一个），全 AppServices 65 个静态属性（+AiConfig/Error/ErrorStage）；`AppServices.*` 在 76 个文件 1,182 处引用，205 处 `!`、237 处 `is null`；`Environment` 属性遮蔽 System.Environment 已是 5 条编译错误（CQ-03 / A-01）。

### A-13 [S2] 写路径与错误处理：非原子覆盖、只读 op 被写、静默吞错

- 裸 `File.WriteAllText` 共享状态：`InductionService.cs:54-55`、`RecordingService.cs:42-43`、`ReflowService.cs:58-59`、`ProductionOrderService.cs:577`、`RecipeCardService.cs:148`、`MappingPage.xaml.cs:353-354`（直接覆写 `<home>/orders/<id>.json`，非 canonical、无 expected_revision、orderId 可 `..` 穿越）；对照 `ProductionOrderService.cs:154-157` 自己用了 tmp+move。
- `RecordingService.cs:147-158` 在只读 `recording-replay`（nf-tools `side_effect=none`）之后覆写 `recordings/<id>.json`，无 confirm/reason（F-ARCH-09）。
- catch 289 个中空体 75（`WorkbenchPage.xaml.cs:2536-2542` provenance 写盘失败后仍追加「provenance …」成功文案）；`async void` 43 个中 33 个整段无 try；`MainWindow.xaml.cs:93-105` 的 15s 超时 `ContinueWith` 只处理成功，真正的迟到失败永不显示；超时后点重试会与迟到成功重复 `ready/CompleteBoot` 记账（F-ARCH-11；SR-14/20/24）。
- 单实例/根锁 fail-open 且非原子（`App.xaml.cs:129-133`、`HomePaths.cs:113-143`）；Batch 取消 break 后无 result → job 显示 done；`JobStore.List` catch→空表 → 下次 Upsert 覆盖历史（SR-18/21）。

### A-14 [S2] 其他 V6 正确性缺口（节选）

- `HumanConfirmPage.SingleSubject` 只发 `{kind,id,digest}`，无 `ai_origin`/`path` 入口 → 非 AI 的免确认分支 UI 不可达；`OnGateApply` 的 `by` 硬编码 studio（V6-04）。
- `TaskCenterPage.OnRun` 同步阻塞 UI，core pacing 每步最多睡 60s → 「取消立即生效」在 Studio 不可用；`RenderTask` 只在 logs.Count>0 时清空日志列表 → 切到无日志任务残留旧日志（V6-05/07）。
- `AiActionsService.ParseJson` / `CandidatesService.ParseJson` 无 try，坏 JSON 冒到全局 UnhandledException 弹窗（V6-06）；`ProductionOrderService.FindRecipeDoc` 按 id 取目录序第一份，忽略 order.recipe.version/digest（V6-09）；`MyActions` 写步骤要进程 env `NF_CAPABILITY_GRANT`（Windows 源码 0 命中）→ 正常启动下写步骤不可用（V6-11）；保护锁 core guard 只有 6 个调用点，order-edit/reflow-apply/induction-apply/task-center-run 不检查（V6-08）；`WorkspaceBundlePage`/`RebuildPage` 的 bool 比较见 A-11。
- `ComboWorkbenchService.cs:96-97` 见 schema 就 `Ok=true exit=0`（不看 `proc.ExitCode`，DomainPack 看）；`AssemblyViewPage.xaml.cs:109` 丢弃 Actions 返回值（V6-16）。

### A-15 [S2] 其他安全缺口（节选）

- 订单 id 未校验即拼路径（`ProductionOrderService.SetParams:540/577`、`MappingPage.ReadOrder/OnArchive:331/354`）可 `..` 穿越读写 .json（SR-08）。
- `AiProvider` BaseUrl 只判非空，允许 `http://` 明文发送 Bearer API Key；错误回显响应体 240 字（SR-09）。
- `SecurityService.Allow/Redact/Scan` 只被 SecurityPage 演示按钮调用，未接执行面；Redact 漏 JSON 引号 key/Bearer/sk-/password（SR-10）。
- C# Portable/Backup 绕过核心 zipsec：`ZipFile.ExtractToDirectory` 无 entry/大小/压缩比上限，先全量解到父目录 temp；恢复目录名可预测、半解压不回滚（SR-03）。
- 崩溃/错误日志无脱敏无轮转；Ed25519 私钥在 Windows 只有继承 ACL（SR-11/13）；`PackInstaller` verify→copy 有 TOCTOU（但 pack id schema 不允许穿越）（SR-12）。

### A-16 [S2] 代码质量与可用性（节选）

- WorkbenchPage 2,764 行 / 138 个方法 / 49 个字段；全仓 ≥60 行方法 24 个、≥100 行 4 个；粗估复杂度最高 `AiLedgerPage.OnTrace` 64、`RunAssemble` 61、`OnAgentPlan` 96 行嵌套 6 层（CQ-05）。
- 复制粘贴模板：`S(JsonNode?)` 54 份（3 种体）、`Err(CoreResponse)` 47 份（11 种体）、`OnBack` 48 份相同、`Call(op)` 包装 40 份（CQ-04）。
- ApplyMode 只裁 10+11+1=22 个按钮 → 54/76 从不参与模式裁剪；`OrdersNav` 漏注册；46 个 x:Name 无 code-behind 引用（CQ-07）。
- MainWindow 25 个 AccessKey 只有 19 个不同值（V×3、Q×3、I×2、K×2）；151 处 `Foreground="Gray"` 写死颜色、无 ThemeResource；x:Uid=0 / .resw=0 / ResourceLoader=0（CQ-08/10）；33/76 按钮无显式 AutomationProperties.Name（有 Content 可派生）；全 XAML 1,634 个 Name 是正面。
- 无 Analyzer / TreatWarningsAsErrors；scratch 构建已暴露 CS0108×3（Tag 隐藏 FrameworkElement.Tag）、CS0649×1、CS0219×1、CS8602×11（CQ-09）。

### A-17 [S2] 文档过期面（除数字外）

§2 的「33 个 Page」、§3.1「12 个服务」、§4.1「28 个导航 Button」/`MainWindow.xaml:10-52`、§9.2「164 名 op」「Windows 实际调用的 51 个」「167 op / digest 4a77…」、§16.1「其余 31 页」「28 个导航」「12 个服务」「164 名」、§13「UiSmoke 52 项」、§3.2「双数据根」/§15 P1-2「两套数据根」与 P1-4「ABI 只展示不校验」、§9.3「PDF/打印/OCR 未实现」、§9.4「pickle 分叉已修 仍写」、§14.3 同节 74 文件/52.4MB 对 82/77.1MB 并存、§13.4「workflow_policy 22 issue / verification_report 11-15」。§18.5 有「未逐段重写」声明，但正文按目录阅读仍会被误导。

---

## 4. 文档断言核验（对 12-21 重核版 §0 / §18.1 / 相关段落）

| 文档断言 | 复算结果 | 判定 |
|---|---|---|
| 82 个页面 | `Pages/*.xaml` = 82；`x:Class` = 82 | ✓ |
| 76 个导航按钮 / 75 个 Navigate 目标 | `<Button>` = 76（其中 1 个是 New Window）、Click = 76；`ContentFrame.Navigate(typeof(...))` 77 次、去重 75 | ✓（75 导航 + 1 New Window） |
| 199 个 .cs | 199（排除 bin/obj） | ✓ |
| 35,118 行 | **34,920**（splitlines）；35,118 = 34,919 个换行 + 199 个文件尾空串 | ✗ |
| App.Core 顶层 .cs 111 | 111 | ✓ |
| C# 唯一调用 op 91 | **431** unique / 471 个调用点 / 57 文件；91 = 只匹配 `\.Call("` 的窄口径（120 次） | ✗ |
| nf-tools count 855 | 855；documented 486 | ✓ |
| Rust .rs 172 | **173**（含 `app/core/src/bin/nf-app-core.rs`；排除 src/bin 才 172） | ✗ |
| 8 个测试工程 | 8 | ✓ |
| §4.5「无不可达页旧问题」 | AssemblyViewPage 全仓零引用 → 仍有 1 个不可达页 | ✗ |
| V6 新增 49 页（33→82） | `af341b914` 有 33 个 Pages xaml | ✓ |
| V6 新增 51 个 App.Core service | 111 − 60 = 51；§18.4 名单一致；但 CapabilityCatalog 是静态加载器，AppServices 注入 50 个 | ✓（注入 50） |
| §6 WorkbenchPage 2,211 行 / XAML 436 行 | **2,764 / 462** | ✗ |
| §3.1「所有 12 个服务」 | **62 个服务对象** / 63 个构造 | ✗ |
| §4.1「28 个导航 Button」 | 76 个 Button | ✗ |
| §9.2「164 名 op」/「Windows 调 51 个」/「167 op / digest 4a77…」 | 855 / 431 / 855，digest `bb41883597dc…` | ✗（过期） |
| §13 UiSmoke「26 nav + 26 pages + 52 项」 | 27 个 nav 断言；83 个 Check 位点（± Check 定义 = 84） | ✗（过期） |
| §18 V6 43 commits / 162 files / +28,793 / −9 | git 复算一致 | ✓ |
| §13.4 Windows 不在 verify.sh 门禁内 | verify.sh 0 处 app/windows | ✓ |
| §15 P1-2 两套数据根 | 已修：仅 HomePaths 读 NFSTUDIO_HOME，全 src 无硬编码 USERPROFILE 数据根 | 已过期 |
| §15 P1-4 ABI 只展示不校验 | AppServices.cs:126-135 已比对 `nf-app-core/1` fail-closed | 已过期 |

说明：`af341b914` 处的基线是 99 个 .cs / 9,832 行（不是文档括号里的 93 / 8,123）——12-13 的括号快照来自更早的中间时点，本轮未把它当错误。

---

## 5. 全量发现索引（89 条，标题机械抽取）

严重度分布：**S0 2 · S1 16 · S2 50 · S3 21**（跨报告重复未合并；归并见 §3）。完整证据、锚点、复跑命令在五份附录；这里只列编号/严重度/标题。

### L2 架构契约 / L3 正确性（16）

| ID | 严重度 | 一句话 |
|---|---|---|
| F-ARCH-01 | S2 | AppServices 服务数不是 12：62 个服务属性 / 63 个构造表达式，两个新服务甚至在“发布段”里构造 |
| F-ARCH-02 | S2 | “C# 唯一调用 op = 91”实测应为 431 个 op / 471 个调用点（少算 340 个） |
| F-ARCH-03 | S2 | AppServices “全成功后才一次性发布”不成立：Workbench 先于两个服务构造发布，失败后重试会返回半套/已 dispose 的客户端 |
| F-ARCH-04 | S2 | 两个 V6 服务绕过 C ABI，直接 `Process.Start("python") scripts/nf.py`；发布目录不带 Python/脚本，发布形态必然 NF-E-005 |
| F-ARCH-05 | S2 | Python 桥页面在 UI 线程同步调用，进入页面/点按钮可阻塞最长 180 秒 |
| F-ARCH-06 | S2 | Python 桥把 `--confirm` 写死在服务里，且部分 UI 写操作不检查确认框：CLI 的确认闸在这条通道上是空闸 |
| F-ARCH-07 | S2 | MappingPage「归档」直接覆写生产单文件：非原子、非 canonical、不查 expected_revision、orderId 路径未做包含性校验 |
| F-ARCH-08 | S2 | V6 服务把 core 纯计算结果用裸 `File.WriteAllText` 写回共享数据根，多个入口非原子（崩溃可截断 JSON） |
| F-ARCH-09 | S2 | 只读分类的 `recording-replay` 在 C# 侧静默改写录制文件；注册表 side_effect=none 与真实落盘不一致 |
| F-ARCH-10 | S2 | nf-tools request_fields 与 Windows 真实请求漂移：至少 2 个 op 缺 4 个实际字段，Rust 核心确实读这些字段 |
| F-ARCH-11 | S2 | 15s 超时后的迟到失败永远不会显示：ContinueWith 只处理成功；超时后点重试还会与仍在跑的 Ensure 并发全套 orchestrator |
| F-ARCH-12 | S2 | 文档仍在报告已修复的“双数据根 / ABI 不校验”P1；V6 服务全部遵守 HomePaths 唯一根 |
| F-ARCH-13 | S3 | §9.2 的 op 快照仍写 164/167 与旧 digest，和 §0 的 855 自相矛盾；§15 P3 的“字段未登记”也已过期 |
| F-ARCH-14 | S3 | §10 数据面布局未收录 V6 新目录；§3.2 的 Recovery 文件名与代码不一致 |
| F-ARCH-15 | S3 | V6 的 51 个新 .cs 在 8 个 Windows 测试工程里只有 2 个被引用；V6 服务层是“未验证”区 |
| F-ARCH-16 | S3 | §0/§18 的“35,118 行”是 split-LF 口径，含 199 个额外空尾行；常规 splitlines 为 34,920 |

### L6.4 代码质量 / L6.5 可用性（13）

| ID | 严重度 | 一句话 |
|---|---|---|
| CQ-01 | S1 | 侧栏 76 按钮塞进不滚动的 StackPanel，绝大多数导航按钮在默认窗口里不可见 |
| CQ-02 | S1 | 死代码 = 已写了但没接线的 V6 功能：AssemblyView 整条链不可达 + SlotTasks 3 个 handler 无按钮 + Editor 块插入无按钮 |
| CQ-03 | S2 | AppServices 是 65 个静态成员的 service locator：62 个服务对象手工装配、1,182 处引用，所有页面与全局状态硬耦合 |
| CQ-04 | S2 | 复制粘贴的页面模板：S() 54 份、Err() 47 份且已漂成 11 种格式、OnBack 48 份逐字相同、Call(op) 包装器 40 份 |
| CQ-05 | S2 | WorkbenchPage 是 2,764 行 God 类，单方法 100–143 行、分支粗估 61，是全仓最高维护风险点 |
| CQ-06 | S2 | 错误被静默吞掉：289 个 catch 里 75 个空体，43 个 async void 里 31 个无 try；写盘失败下次仍说"provenance ..."成功 |
| CQ-07 | S2 | 三档模式规则停在 V5：54/76 个按钮从不参与裁剪，46 个 x:Name 在 code-behind 零引用，OrdersNav 漏注册 |
| CQ-08 | S2 | 可访问性/主题：同一窗口 AccessKey 冲突 4 组共 10 个按钮、33/76 按钮无显式 Name、151 处 Foreground="Gray" 写死颜色 |
| CQ-09 | S3 | 无静态分析闸门；Lead 的 scratch 构建暴露 16 条 warning，含死字段/隐藏基类成员 |
| CQ-10 | S3 | 本地化零基础设施：没有一条资源路径 |
| CQ-11 | S3 | 裸字符串契约与魔法数字：431 个 op 名无常量、同一句中文错误 41 份、超时数字散落 |
| CQ-12 | S3 | XAML 单行巨型元素与"把规格书写进 AutomationProperties.Name" |
| CQ-13 | S3 | 文档量化偏差的根因补证（对 Lead F-02/F-09 的补充，不另计一次） |

### L4 安全信任 / L5 可靠性能（25）

| ID | 严重度 | 一句话 |
|---|---|---|
| SR-01 | S0 | Portable Export 把 Ed25519 私钥与整份数据根打进 zip，并在同级留下永不清理的明文副本 |
| SR-02 | S1 | Portable Merge 的 base 缺失分支无备份覆盖本地文件：一份 zip 即可换掉本地签名私钥，报告仍说成功 |
| SR-03 | S2 | C# Portable/Backup 的 zip 处理绕过核心 zipsec：无上限、可预测恢复目录、半解压不回滚 |
| SR-04 | S1 | IadeSigningService.Ensure 在公钥缺失或钥匙损坏时静默重生成并覆盖私钥，旧回执立刻失效 |
| SR-05 | S2 | 回执验签只认当前本机私钥派生公钥；回执非只读；C# 创建非原子 |
| SR-06 | S1 | Studio 的 FFI 直调没有 capability/consent 层，只有 op 自身的 confirm；多处 service 把 confirm 写死为 true |
| SR-07 | S1 | Workbench ADE 直写：前缀判断无目录边界，可写到同前缀兄弟目录；无确认、非原子、回滚仅内存 |
| SR-08 | S2 | 订单 id 未校验即拼路径：SetParams 与 MappingPage 可用 `..` 穿越读写 .json |
| SR-09 | S2 | AiProvider BaseUrl 只判非空：允许 http:// 明文发 Bearer API Key，无 host 白名单 |
| SR-10 | S2 | SecurityService 的 Allow/Redact/Scan 是演示性本地函数，不构成控制 |
| SR-11 | S3 | Ed25519 私钥 Windows ACL：核心路径默认继承；C# Harden 只在 C# 路径生效、写后才收紧、异常吞 |
| SR-12 | S3 | PackInstaller：verify 与复制源之间的 TOCTOU；id 穿越假设不成立（已否定） |
| SR-13 | S3 | 崩溃/错误日志无脱敏，部分无轮转 |
| SR-14 | S2 | 43 个 async void 里 33 个整段无 try/catch |
| SR-15 | S1 | ComboWorkbench / DomainPack 页面在 OnNavigatedTo 与按钮点击同步跑 Python CLI，WaitForExit(180000) 冻结 UI |
| SR-16 | S2 | Python CLI 桥接：ComboWorkbenchService 忽略进程退出码，任意带 schema 的 stdout JSON 都被当成功 |
| SR-17 | S2 | 其它 UI 线程同步重活：整根 zip/解压、Batch 重放、全量 List/Stats |
| SR-18 | S2 | 单实例/数据根锁 fail-open 且非原子；PID 复用可让正常启动静默 exit 2；--new-instance 走不通 |
| SR-19 | S2 | HomePaths.DataHome 静默第二数据根；迁移/维护边界 |
| SR-20 | S2 | 15s 启动超时不取消加载；超时后同步 Ensure 冻结 UI；重试可堆积等锁线程 |
| SR-21 | S2 | 批处理取消被报成 done；坏 jobs.json 静默清空全部 job；manifest 构造异常丢整批结果 |
| SR-22 | S2 | 非原子覆盖写 / 固定 .tmp 名 / 读改写无版本比较 |
| SR-23 | S2 | WorkbenchCodeOps.DiffLines：O(n·m) 内存的整表 LCS，在 UI 线程对任意大小文件调用 |
| SR-24 | S2 | 62 处裸 catch 吞真失败（重点：ProductionOrderService / Workbench / HomePaths / StartupDiag） |
| SR-25 | S3 | Dataset / ObjectModeler / OrderDetail 的性能核查：未发现可证的 O(n²)，问题是 O(n) 全量同步 |

### V6 新增页面（16）

| ID | 严重度 | 一句话 |
|---|---|---|
| V6-01 | S0 | 只修 4 个 XAML 转义后，WinUI 壳仍不能编译：还有 106 个 C# 编译错误（实测，scratch 副本） |
| V6-02 | S1 | ProtectionLockPage 的“留空 digest 由核心复算”与 core 契约矛盾，页面也没有任何算 digest 的入口 → 主写操作必然失败（静态 + 契约核对） |
| V6-03 | S1 | `S(bool)` 返回小写 `true`，但 4 个页面拿它跟 `"True"` 比 → 通过/完整/陈旧等判定被系统性反转（静态 + JSON 序列化实测） |
| V6-04 | S2 | HumanConfirmPage 无法表达 `ai_origin=false`（也无法给 `path`）→ 非 AI 内容在页面上永远被 fail-closed 当 AI-origin，恒真门永远 blocked（静态+core契约） |
| V6-05 | S2 | TaskCenterPage 在 UI 线程同步执行 task-center-run（可带 pacing，最长 60s/步），运行期间“取消”按钮不可点，“取消立即生效”在 Studio 内不可用（静态，core 循环已核） |
| V6-06 | S2 | AiActionsPage / CandidatesPage：用户在文本框输入非法 JSON 会抛未捕获 JsonException（全局 crash 对话框），而不是页面错误提示（静态） |
| V6-07 | S2 | TaskCenterPage.RenderTask 只在 logs 非空时清空旧日志 → 新任务的日志区会显示上一个任务的日志（静态） |
| V6-08 | S2 | “保护锁”只在 3 类写路径（6 个调用点）生效；其余主要写路径不受保护，页面却写成通用保护（静态，核心 grep） |
| V6-09 | S2 | 参数表/“做法卡”按 recipe **id** 取第一个文件，忽略 order 锁定的 version/digest → 多版本同 id 时用错 schema（静态） |
| V6-10 | S2 | V6 的若干核心写入被本地 `File.WriteAllText` 取代：绕过 core 的 fs_write/consent/guard 审计，且不是原子写（静态） |
| V6-11 | S2 | “我的动作”的写步骤在普通 Studio 启动下不可用：需要进程级 `NF_CAPABILITY_GRANT` 环境变量，而壳内无任何设置/说明；Run 也只传 approve_steps，不传页面上的 confirm/reason（静态+核心 grep） |
| V6-12 | S2 | 典型全量读盘 + N+1 core 调用：生产单列表每刷一次读全部 orders 并逐个 order-check；参数表每建一次重扫 recipes；AddressResolve 每次递归扫全部 runs 并逐 run 调 canonical（静态，规模未实测） |
| V6-13 | S3 | op 登记测试“通过”不等于契约齐全：C# 实际调用的 431 个 op 中有 84 个在 nf-tools.json 标 `documented:false`（request/result 为空）；测试盲区还包含 Python 桥接与动态名（静态+实测正则） |
| V6-14 | S3 | 容错基线：V6 49 页共 640 个 sender 事件 handler，333 个触达 service，其中 309 个没有 try/catch；`CoreResponse.Parse` 遇到非 JSON object/坏字段会抛异常（静态+计数） |
| V6-15 | S3 | OrderDetailPage “对象地址” 漏掉 `@<rev>`：复制的是“最新”，不是本页显示的 revision（静态） |
| V6-16 | S3 | ComboWorkbenchService 只看 stdout 有没有 `schema` 就判 `Ok=true`，忽略进程退出码（静态风险；未实际构造出失败样本） |

### L6.1–6.3 测试 · CI · 发布（19）

| ID | 严重度 | 一句话 |
|---|---|---|
| TRD-01 | S1 | 【实测-日志】当前 HEAD 的 WinUI 壳 MSBuild Release x64 因 4 个 XAML 非法字符直接失败（WMC9997） |
| TRD-02 | S1 | 【实测-日志】绕过 4 个 XAML 之后，V6 页面代码还有三波独立编译阻断（合计 123 条 error 诊断） |
| TRD-03 | S1 | 【静态】所有现存构建产物都停留在 V6 之前或 V6 中段，没有一份覆盖 82 页的产物 |
| TRD-04 | S2 | 【静态】publish.ps1 先删目标目录再编译，且无条件拷贝 bin 里剩余的 xbf；失败或半成品会让原有发布物消失、残缺包仍可过哈希 gate |
| TRD-05 | S2 | 【实测】按文档 §14.2 的 manifest 跑发布 gate，现在返回 ok:false / hashes_ok:false，exit 1 |
| TRD-06 | S3 | 【静态】版本号手工副本仍存在，但文档指认的第三处 DeliveryService.cs:45 已被修掉；真实漂移面是 app.manifest + MSIX 脚本默认值 + workflow |
| TRD-07 | S3 | 【实测】§13.4 的两条门禁现状已过期：workflow 策略 0 issue，verification_report 日期 2026-12-15 |
| TRD-08 | S1 | 【静态】V6 增量在 C# 测试面的覆盖近乎为零：51 个新 service 只被按名引用 2 个、49 个新页只有 Orders/OrderDetail 被 UiSmoke 流程触及、WorkbenchSmoke 未改 |
| TRD-09 | S1 | 【静态】CI 只跑 8 个工程中的 4 个；App.Core.Smoke 的 57 个核心集成门控在 CI 被跳过却仍打印 studio-core-smoke: ok（假绿） |
| TRD-10 | S2 | 【实测】test_windows_ops_registered.py 的阈值 >=50 已被实际 431 个 op 甩开一个数量级；只做单向、只扫字面量 |
| TRD-11 | S2 | 【实测+静态】UiSmoke 的结语仍是硬编码的 ui-smoke: ok (26 nav, 26 pages)，与它的 83 个 Check 位点、27 项 nav、133 条 ok 日志矛盾；文档仍写 52 项 |
| TRD-12 | S2 | 【静态】WorkbenchSmoke 的 code 模式只验证进程活过 2.5 秒，却打印 PASS code editor inline highlight；p2 的修复断言仍接受『重建 0』 |
| TRD-13 | S2 | 【实测】verify.sh 与 app/gates 对 app/windows 零覆盖；只有 app-native/app-ci 两个 workflow 间接涉及 |
| TRD-14 | S1 | 【静态】AssemblyViewPage 全仓无任何导航/引用 → 不可达；文档 §4.5 声称『无不可达旧问题』与事实不符 |
| TRD-15 | S3 | 【静态】CI 触发器 vs 测试归属：V6 期间 CI 文件零改动，测试新增全部依赖人工 scratch 运行 |
| TRD-16 | S1 | 【实测】§0 与 §18.1 重算表 5 项有 2 项错、2 项口径含混；91 和 35,118 是硬错 |
| TRD-17 | S2 | 【静态】正文大量 12-13 基线残留，与 §0/§18 的新数和已修记录互相矛盾（过期清单） |
| TRD-18 | S2 | 【静态】发行状态的内部矛盾 + 12-13 的『实测』被当成现证据 |
| TRD-19 | S3 | 【实测】§13.1 的测试工程覆盖描述过窄/过时：App.Core.Tests 的 47 个 Check + 7 throw 只被写成『布局 + Agent』；IadeSmoke 的 5 个 Check 状态描述仍准确 |

---

## 6. 盲区（本轮未验证，不能当作通过）

- **运行时黑盒全缺**：HEAD 不能构建 → 无法启动 WinUI → 未跑 `NFStudio.UiSmoke` / `WorkbenchSmoke` / `IadeSmoke`；V6 的 49 个页面从未在真实 UI 中打开；页面行为结论一律是「静态 + core 契约核对」，不是 UIA 实测。唯一新增的运行时证据是 security 子审计用仓库原文编译的 3 个 harness（Portable/Backup/Signing 的文件级实测）。
- **未跑完整门禁**：未跑 `verify.sh`、未跑全部 `app/tests`、未跑 `cargo test`。本轮实跑：`pytest app/tests/test_windows_ops_registered.py`（1 passed）、单工程 `dotnet build App.Core`（通过）、MSBuild（红）、子审计的 `nf_tools --check` 等只读扫描。
- **core 只审契约面**：`ffi.rs`、`ops/mod.rs` dispatch、以及被引用到的 `protection_lock.rs` / `human_confirmation.rs` / `consistency.rs` / `quick.rs` / `iade.rs` / `local_model.rs` / `zipsec.rs` 等抽样；173 个 .rs 未逐条审、未跑 Rust 测试。
- **安全只到静态/文件级**：zip bomb、TOCTOU、PID 复用、超大 DiffLines 内存、多窗口竞态未真实打；harness 是源文件编制、不是整机 exe。
- **12-13 基线**：文档括号里的 8,123 行 / 93 .cs 无法在 git 里精确复现（`af341b914` 是 99 / 9,832），只能视为更早快照；本轮不把它当错误。
- **子审计静态结论**：五份附录里的 B 级结论未逐条由 lead 二次复核（lead 复核了 A-01..A-12 的主干与关键锚点）；它们带 file:line，可直接抽查。
- **范围外**：macOS、Android、app/desktop、protocol/ 其余门禁、非 Windows IADE 文档。

---

## 7. 建议（按顺序；本轮未实施任何修改）

1. **先恢复可构建**（A-01 四波）：4 个 XAML 属性转义 → `OrderDetailPage.xaml.cs:761` 的 `lock` 参数改名 → `SlotTasksPage.xaml.cs:309-310` 字符串合并 → `RecipePage.xaml.cs` 补 using → 补/改 `CoreResponse.StructuredContent` 与 `CoreError.Path`（CoreClient.cs:8,10，或改页面为既有 API；core 的 error 是否带 path 需对齐）→ 改 `AppServices.Environment` 命名 → 修 3 条明确赋值/作用域错误。每步重跑 MSBuild，直到 0 error；不能只修 4 个 XAML 就称修好。
2. **把构建和 XAML 合法性变成门**：CI 跑 msbuild（当前必红）、`test_windows_ops_registered` 改为校验 request 字段、给 `App.Core.Smoke` 在 CI 设 `NF_CORE_DLL` 或去掉假 `ok`；把 UiSmoke 的 nav 断言扩到 82 页，补 V6 的 UIA smoke。
3. **先堵安全 S0/S1**：Portable/Backup 导出排除 `iade/keys`、日志/state 等敏感物并清理父目录 temp；Portable Merge 对 base 缺失不得无备份覆盖；IadeSigningService 缺/坏钥匙 fail-closed（不重生成覆盖）；Studio 写 op 统一走显式 confirm/reason 与 grant（去掉写死的 `--confirm` / `confirm=true`）；Workbench ADE 用带分隔符的包含性判据（复用 `validate_path` 语义）并改为 tmp+move；MappingPage/SetParams 的 orderId 校验。
4. **V6 逻辑必修**：ProtectionLockPage 调 `ProtectionLockService.Digest`（或改文案与契约）；统一 bool 比较（不要 `== "True"`）；修 HumanConfirm `ai_origin` 输入、TaskCenter 同步/取消与日志清除、bad JSON 校验、FindRecipeDoc 版本、MyActions 授权环境；补 `recording-replay` 的写语义/confirm。
5. **补齐测试再宣布 V6**：至少 51 个新服务里的写路径有单测；UiSmoke 逐页打开 49 个新页的最小断言；WorkbenchSmoke 覆盖 V6-01..62 的关键链路。
6. **恢复发布**：构建通过后 `publish.ps1` 先出到新目录再替换（当前 :50 先删旧目录）；加 xbf 覆盖 82 页的判据；重新生成 artifacts/manifest；`release_gate --allow-unsigned` 复跑；发行前修完安全 S0/S1 与未签名说明。
7. **改架构文档**：把 §0/§18 的 91→431、35,118→34,920、172→173、WorkbenchPage 2,764/462、UiSmoke 现状等改对；或在文档头加“12-21 复核仍留 12-13 基线段”，并删掉已修的 P1 旧账。
8. **结构性整债**：给 76 个侧栏按钮加 ScrollViewer；修 ApplyMode/OrdersNav；AccessKey 去重；抽走重复 S()/Err()/OnBack()；给 WorkbenchPage 拆纯函数边界（OnAdeApply/RunAssemble/OnAgentPlan）；在 CI 开 nullable 警告与 analyzer。

---

## 8. 复跑命令（本轮实际用到的）

```powershell
$msb = "C:\Program Files\Microsoft Visual Studio\2022\Community\MSBuild\Current\Bin\MSBuild.exe"
& $msb app\windows\src\NFStudio.App\NFStudio.App.csproj -p:Configuration=Release -p:Platform=x64 -nologo -v:minimal

dotnet build app\windows\src\NFStudio.App.Core\NFStudio.App.Core.csproj -c Debug --nologo -v:minimal
python -m pytest app\tests\test_windows_ops_registered.py -q

python .nf-logs\win-audit-2026-12-21\xamlcheck.py      # 84 XAML 的 XML 合法性 → 4 bad
python .nf-logs\win-audit-2026-12-21\recount.py       # 计数复核
python .nf-logs\win-audit-2026-12-21\call_regex_check.py  # 91 vs 431
python .nf-logs\win-audit-2026-12-21\navreach.py       # 可达性 / Navigate 目标
python .nf-logs\win-audit-2026-12-21\ops_contract.py   # 431 op 登记/文档覆盖
python .nf-logs\win-audit-2026-12-21\a11y_nav.py       # AccessKey 冲突

git rev-list --count af341b914..e8472a6ea -- app/windows
git diff --shortstat af341b914..e8472a6ea -- app/windows
python app\scripts\release_gate.py --manifest app\windows\dist\RELEASE-ARTIFACTS-win-x64.json --allow-unsigned   # exit 1
```

scratch 构建日志在 `WINDOWS_IADE_AUDIT-2026-12-21/logs/`；5 份附录每份自带各自的复跑段与脚本名（原脚本在 `.nf-logs/win-audit-2026-12-21/`，未入版本库）。

---

## 9. 附录（原样报告）

- [findings-arch-contract.md](WINDOWS_IADE_AUDIT-2026-12-21/findings-arch-contract.md) — L2/L3，16 条
- [findings-code-quality.md](WINDOWS_IADE_AUDIT-2026-12-21/findings-code-quality.md) — L6.4/L6.5，13 条
- [findings-security-reliability.md](WINDOWS_IADE_AUDIT-2026-12-21/findings-security-reliability.md) — L4/L5，25 条
- [findings-v6-surface.md](WINDOWS_IADE_AUDIT-2026-12-21/findings-v6-surface.md) — V6 49 页，16 条
- [findings-test-release-docs.md](WINDOWS_IADE_AUDIT-2026-12-21/findings-test-release-docs.md) — L6.1–6.3/L6.6，19 条
- [DEBT_LEDGER-2026-12-21.md](WINDOWS_IADE_AUDIT-2026-12-21/DEBT_LEDGER-2026-12-21.md) — 挂账台账（Q 系列 = 代码质量优先轨；全部 open）
- `WINDOWS_IADE_AUDIT-2026-12-21/logs/msbuild-release.log`、`msbuild-scratch{,2,3}.log` — 构建阻断原始输出
- `WINDOWS_IADE_AUDIT-2026-12-21/scripts/` — 本轮复算用的 6 个最小脚本

> 本审计只陈述现状与证据，不构成发布承诺；所有 S0/S1 在修复并复跑之前，不应当被写成「已通过」。
