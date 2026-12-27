# SUBAGENT-COVERAGE-GAPS REPORT — App.Core 最大分支缺口补测

- task: `coverage-gaps`; tree: `tree-b7203ba04c2ddfe4`; 生成时间 2026-12-27（Asia/Shanghai）
- 仓库: `D:\NinFenz`; HEAD `f18eda1336b6ccf02ea9ac491db324bf6ba4662b`（脏工作区，含并行代理改动）
- 结论: App.Core **branch 82.03% -> 83.46%**（12,105/14,756 -> 12,336/14,780，+231 covered / +24 valid）；
  **line 91.98% -> 92.32%**（24,517/26,656 -> 24,618/26,666，+101 covered / +10 valid）。
- 四项阈值/ratchet 只收严: 声明阈值仍 line 60 / branch 70；有效 ratchet floor 由 91.98/82.03 升到 **92.32/83.46**；没有降阈值、没有 exclusion、没有空断言。
- 评测器: `CSHARP COVERAGE: ok (scope appcore; line 92.32% >= 92.32%; branch 83.46% >= 83.46%)`

## 做了什么

针对缺口最大的四个文件加入有真实行为/错误/边界含义的测试（5 个新测试文件，220 个 `check(...)` 站点）。
全部测试从既有 `ProductionOrderServiceTests.Run` 入口接入（Program.cs 早已注册它，未改 Program.cs，降低与并行代理写冲突）。

| 文件 | line before -> after | branch before -> after | 分支缺口 before -> after |
|---|---:|---:|---:|
| `ProductionOrderService.cs` | 694/767 -> 745/777 | 480/672 -> 559/680 | 192 -> 121 (-79) |
| `HomePaths.cs` | 84/171 -> 114/171 | 39/122 -> 73/122 | 83 -> 49 (-34) |
| `DatasetText.cs` | 169/183 -> 183/183 | 184/256 -> 242/256 | 72 -> 14 (-58) |
| `DeliveryService.Verification.cs` | 78/83 -> 82/83 | 84/138 -> 116/138 | 54 -> 22 (-32) |

四目标文件合计贡献 **+99 covered lines / +203 covered branches**。整套 +101/+231 中其余 +2/+28 来自并行代理的源码/测试改动；
分母 +10 valid lines / +24 valid branches 全部来自并行源码改动（ProductionOrderService 自身 +10/+8），不是本任务新增代码。
所以整体增量不能全部归因于 coverage-gaps。

### 新增测试（均在 `app/windows/tests/NFStudio.App.Core.Tests/`）

- `ProductionOrderServiceContractTests.cs`（75 个 check 站点）：走产品既有的托管 `CoreClient.CreateForTest` 接缝（仍是真实 `Call`/`CoreResponse.Parse` 路径）。覆盖 `order-list` 十种信封漂移（错误信封、缺 result、orders/invalid 非数组、数量不符、条目非对象、重复/缺失文件名）必须退回逐文件 `order-check` 而不丢行；逐文件核心错误、无 error 对象、invalid 无 issues、valid 无 summary、错误标量 kind；`ReadOrderDetail` 非字符串/null canonical/latest_run、解析异常转 typed failure；`CreateDraft`/`GoalProposalCreate` 的 order-new/canonical 失败、空 canonical、缺 order；`SetParams` 的 validate/edit/canonical 失败、expectedDigest 时 order-check 失败、以及锁内读取后外部写者改写文件触发 `AtomicFile.WriteAllTextIfUnchanged` 第二道 CAS（`NF-ORD-008`，保留外部字节）；`ParamsView` 的两段核心失败；`LockChangeLatest` 成功请求 root/order_id/new_lock/confirm/reason/by/at/expected_lock_digest 及默认 ui/trim/省略，apply 失败/缺 lock 短路；`LockShow` 在 advisory upgrades 失败时保留锁显示且不伪造成功。
- `OrderFileLockBoundaryTests.cs`（13）：陈旧 guard（>10s）回收、新鲜 guard 忙等到 deadline 返回 guard-busy 且不建锁、旧/新/损坏/非对象/缺字段/错格式/空 lock_id/非 int pid/非数字 expires/过期租约/外主机未来租约/缺 host/非字符串 host/同主机死 pid 的 stale 判定；`Dispose` 面对非对象、坏 JSON、错 format、别人的 lock_id、非字符串 lock_id 都零删（含 guard 释放）。
- `HomePathsLifecycleTests.cs`（35）：`EnsureLayout` 写 schema/八目录/记录 migrated_from 且幂等；实例锁用真实其它存活 pid（ping 子进程）验证 fail-closed 且不改写持有者字节、死后回收、心跳保 pid/boot/started_at 并推进 heartbeat、只释放自己的锁、忽略别人 pid 的心跳/释放、新鲜损坏锁 2 分钟宽限内不夺锁、过期损坏锁回收；`RunMaintenance` 精确删除集合（tmp >7d 递归、portable backups >30d、startup-* logs >30d 递归、crashes 保留最新 20、root/backups 下 restore-* >30d）删除数恰为 12、用户备份与其它日志保留、二次运行/缺目录为 0。
- `DatasetTextBoundaryTests.cs`（65）：`NodeText` 所有 JSON kind、nullable null/undefined、RawOrNull/JoinArray/ArrayCount 非数组；IssueLine error/null severity 与缺省位置；长摘要省略号；非数组 enum；show/verify/import/data-check 的 null/缺失/非对象 checks；ResolvedText 空视图/null、四种 primitive、非数组 display_rows、非数组 table columns、null row identity/pk；RowsValueText null/index/未知 mode/range 的 NodeText 语义；BindingCheck/Swap 的空引用、非数组 bindings、非对象条目、字符串 truth/null target；ReassembleText 空 dataset/previous/rendered、ReadRendered 数字/布尔/表格/坏 columns/坏行/null/对象无 columns；ManifestText 全空默认值。
- `DeliveryVerificationBoundaryTests.cs`（32）：真实 zip 文件边界——不存在/非 zip/无 manifest/坏 JSON/非对象 manifest/缺 schema/非字符串 schema/未知 schema/missing 非空/files 非数组/文件项缺 path；formats 空/重复/delivered 不一致/不支持的格式；html-only 正常包（null title/cover 降级）、无 markdown_sha256 的 md 包 Verify 成功但 Replay 拒绝（不伪造回放）、markdown 摘要不一致拒绝；声明文件不在包/大小写错/0 字节/实际内容哈希错/多声明/重复声明/条目数碰巧相同但缺期望格式；sha256 大小写不敏感；schema2 合法 source 包（ABI 不同拒绝、ABI 相同但重建核心失败拒绝且无新包）、缺 assembly、缺 64 位 markdown 哈希、blank ABI、assembly 哈希不符、assembly 里 Recipe 版本不符。

### 真实缺陷检查

本任务未修改任何生产源码，也未发现需由本任务修复的真实缺陷：上述行为在现有实现下均为正确的 fail-closed/降级/零写语义，测试把它们固定下来。
未见需要绕过的缺陷或应加 exclusion 的路径。并行代理另有自己的源码修复（如 ProductionOrderService 等），不归因于本任务。

## 改了什么文件

- 新增测试（未跟踪，待 lead 收口）:
  - `app/windows/tests/NFStudio.App.Core.Tests/ProductionOrderServiceContractTests.cs`
  - `app/windows/tests/NFStudio.App.Core.Tests/OrderFileLockBoundaryTests.cs`
  - `app/windows/tests/NFStudio.App.Core.Tests/HomePathsLifecycleTests.cs`
  - `app/windows/tests/NFStudio.App.Core.Tests/DatasetTextBoundaryTests.cs`
  - `app/windows/tests/NFStudio.App.Core.Tests/DeliveryVerificationBoundaryTests.cs`
- 测试接线: `app/windows/tests/NFStudio.App.Core.Tests/ProductionOrderServiceTests.cs`（Run 开头调用五个新套件；未改 Program.cs）
- 证据/基线/文档（只收严）:
  - `results/app/WINDOWS_IADE_APPCORE_COVERAGE_BASELINE-2026-12-26.json`
  - `results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/coverage.cobertura.xml`
  - `results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/summary.json`
  - `results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/README.md`
  - `app/tests/windows_csharp_coverage/README.md`
- 本报告: `results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-COVERAGE-GAPS-REPORT.md`

未 commit；未改 GATES / SELF_AUDIT / conftest；未主动改 MyActionsService / ProtectionLockService。

## 验证证据

- `dotnet build app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --nologo`: 0 errors。
- `dotnet run --project app/windows/tests/NFStudio.App.Core.Tests/NFStudio.App.Core.Tests.csproj -c Release --no-build`: **PASS, exit 0, ~82.5 s**（最终一次，含并行代理全部已落改动）。
- `dotnet-coverage collect "dotnet run ... -c Release --no-build" -f cobertura -o .nf-logs/coverage-gaps/coverage.cobertura.xml -if <abs>/NFStudio.App.Core.dll`（TEMP/TMP 指向 `.nf-logs/coverage-gaps/covtmp`）: **PASS, exit 0, ~84.8 s**；测后 XML 字节复制到 evidence，SHA256 校验一致。
- coverage XML: `C5A446D996F6F29591DB6766722E4445371B9E2BDF3AFB78374326D712A0E42B`（大小 6,962,095 bytes）。
- `python -X utf8 scripts/windows_csharp_coverage.py --check --scope appcore --cobertura results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/coverage.cobertura.xml --summary-json results/app/WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/summary.json`: exit 0，`ok: true`，`CSHARP COVERAGE: ok (scope appcore; line 92.32% >= 92.32%; branch 83.46% >= 83.46%)`。
- `python scripts/windows_csharp_coverage.py --self-test`: ok（threshold / ratchet / zero-lines / schema / branch floor）。
- `python -m pytest app/tests/test_windows_csharp_coverage.py -q`: 12 passed。

## 遗留什么

- 全量 pytest / check12 / release gates 未按本任务范围运行；只跑了 App.Core 直跑套件、coverage 采集与评测器/其单测。
- 仍居前的分支缺口（Round76）: ProductionOrderService 121、OrderDetailPanelsViewModel 56、DomainPackWizardService 54、HomePaths 49、OrdersGoalViewModel 45、OrderPanelParser 44、PointText 41、ObjectTypeModelerService 40、CapabilityCatalog 39、NumberFormula 38、IadeReceiptService 34、StartupDiag 32。本轮覆盖了其中前四里的三项（ProductionOrderService/HomePaths/DatasetText/DeliveryService.Verification），其余留给后续。
- HomePaths 仍缺 49 分支，主要是文件系统异常/权限/legacy profile 迁移的防御分支；DatasetText 缺 14、DeliveryService.Verification 缺 22，多为极罕见组合/写盘异常；ProductionOrderService 剩余 121 主要是随机 id 重试耗尽、写盘异常捕获、少数并发/防御 catch 与复杂锁 fallback 组合。这些未用 mock 硬造的异常路径本轮未覆盖。
- 测量发生在有并行代理改动的脏工作树上，整体计数不是本任务单独归因；实际口径与分母变化已写入基线 `measured.round76_tests`、`measured_worktree` 及证据 README。

## 设计偏差 / 说明

- 为降低与并行代理冲突，新增套件接入点选在已被 Program.cs 注册的 `ProductionOrderServiceTests.Run`，未改 Program.cs；只接线一次。
- ProductionOrderService 的失败路径用产品已有 `CoreClient.CreateForTest` 托管 seam，仍经过真实 `CoreClient.Call`/`CoreResponse.Parse`；其余文件用临时 home/真实 zip/真实子进程/真实文件时间，不 mock 文件系统。
- evidence 目录沿用既有 `WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/` 命名（与 Round75 相同约定），XML/summary/README 已更新为 Round76，基线同步升 ratchet。
- 未写源码修复不是遗漏：本任务范围内未发现真实缺陷。