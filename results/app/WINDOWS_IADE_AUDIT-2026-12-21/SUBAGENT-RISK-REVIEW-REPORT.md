# SUBAGENT RISK REVIEW REPORT — 2026-12-27 全部 stale 风险复核

- Timeline: `tree=tree-b7203ba04c2ddfe4` / `task=risk-review`
- 仓库：`D:\NinFenz`
- 复核 HEAD：`f18eda1336b6ccf02ea9ac491db324bf6ba4662b`（`reviewed_at=2026-12-27`；本任务未 commit）
- 复核对象：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/risk.json` 全部 36 项（此前 35 stale + SR-23 current）
- 约束：未改 `app/results/GATES.json` / `app/results/SELF_AUDIT.json` / conftest；未执行 commit/stash/reset。工作区存在其它并行 agent 的改动，本任务未触碰、未回滚。

## 0. 结论

**fixed 22 / accepted 13 / deferred 1 / open 0**（total 36）。

- 旧：fixed 20 / accepted 14 / open 2（SR-12、SR-25），evidence current 1 / stale 35 / expired 0。
- 新：fixed 22 / accepted 13 / deferred 1 / open 0，evidence **current 36 / stale 0 / expired 0**；`--strict-freshness --as-of 2026-12-27` **exit 0**。
- 改判：**SR-12 open→fixed**（staging verify + 原子 move）、**SR-20 accepted→fixed**（Ensure 非阻塞 + 超时取消 + 重试链）、**SR-25 open→deferred**（S3 性能面延后）。SR-05 与 SR-22 原状态已是 fixed，本轮用当前源码/测试把残留关闭并更新证据。
- 其余 accepted 保留并更新现状：SR-06、SR-10、SR-17、SR-24、Q-02、Q-03、Q-05、Q-06、Q-07、Q-08、Q-09、Q-10、Q-11（13 项）。

计数分组：fixed=22；accepted=13；deferred=1；open=0。

## 1. 做了什么

1. 逐项重读当前源码 + 对应测试/ADR/结果，不照抄旧 `fix_note`/`residual`；更新每项 `status`、`evidence`、`fix_note`/`accept_reason`/`residual`/`defer_reason`。
2. `risk.json`：全部 36 项 `evidence_freshness.state=current`、`verified_at=reviewed_at=2026-12-27`、`age_days=0`、`max_age_days=90`、`expires_at=2027-03-27`、`reviewed_head=f18eda133…`；每项写 `reason` 与 `next`。顶层 `head` 改为当前审阅 HEAD，新增 `review` 块，`evidence_policy.review_scope`/`notes` 更新。
3. `scripts/windows_risk_ledger.py`：新增 `deferred` 状态（要求 `owner` + `defer_reason` + 合法 `review_after`）；`evidence_freshness.reason/next` 必填；self-test 增加 deferred 与 next 反例。
4. `app/tests/test_windows_risk_ledger.py`：按新事实更新（old stale 35 的断言已过时），断言 current 36、stale 0、strict-freshness 绿、fixed 22/accepted 13/deferred 1、SR-12/SR-20/SR-05/SR-22/SR-25 的新判别锚点；过期门（2027-04-01 → 36 expired）保留。
5. 验证并写本报告。

## 2. 本轮关键改判依据（当前源码/测试）

- **SR-12 → fixed**：`PackInstaller.Install` 现在先把源复制到私有 staging，再对 **staging** 调 core `pack-verify`，校 staged id 后 `Directory.Move` 原子落位；本地 id 正则、拒 reparse point、失败清理。新增 `PackInstallerTests.cs` 覆盖“verify 期间源被改仍装原快照”、verify 失败零残留、`../escape` 零 core/零写、junction 拒绝、并发安装恰一个赢家。残余：同用户可写 root 下的 staging 篡改属同权限信任域（OS ACL 隔离未做）。
- **SR-20 → fixed**：`AppServices.Ensure()` 不再等 `Gate`（`Monitor.TryEnter(Gate,0)` 失败 → `PublishLoading()` 返回 false）；`EnsureAsync` 单飞；`MainWindow.HandleStartupTimeout` 调 `_svc.CancelEnsure()`；`AbandonCancelled` 不发布被取消加载的迟到结果；取消后重试经 `ChainAttemptLocked` 排在旧加载收尾后，不新增等锁线程。`EnsureConcurrencyTests.cs` 断言同步 Ensure <500ms、加载中 loading、重试合并、恰好一个新 attempt、真实 missing 错误。残余：`CoreClient.Load` 原生同步调用不可中途抢占；后台加载未完成前页面需再次操作。
- **SR-05（原 fixed，但带 accept_reason/残余）→ 现在真正 fixed**：回执已内嵌 `public_key`（Ed25519 SPKI DER）+ `key_fingerprint`；核心 `iade.rs::receipt_verify_public_key` 与 C# `IadeReceiptService.Verify` 优先用回执公钥并校指纹，旧回执才回退本机公钥。`SecurityRegressions.ReceiptAndSigning` 新增“无本机钥匙也验签 / 换钥后旧回执可验 / 篡改 fingerprint 拒绝”，`test_windows_e2e_journeys.py` 覆盖 core 内嵌公钥路径。
- **SR-22（原 fixed，但残余写读改写无 CAS）→ 现在 fixed（带残余备注）**：`ProductionOrderService.SetParams` 走 `OrderFileLock` + 锁内重读 + `revision` + `canonical_digest` CAS + `AtomicFile.WriteAllTextIfUnchanged`（`SetParamsCasTests.cs`）；MappingPage 保留 CAS；IadeReceipt/AppSettings/WorkbenchSession 等改 `AtomicFile` 唯一临时名；Python order edit/params set 等 9 个 leaf 加 `--if-match-digest`（ADR-0007、`test_order_transaction_boundary.py`、`TransactionBoundaryTests.cs`）。残余：非订单 store（RecipeCard/AgentPolicy/TranslationMemory 等）仍 last-write-wins；`--if-match-digest` 是可选参数。
- **SR-14 / Q-03 / SR-24 的计数已变**：内部质量棘轮 baseline 现为 `async_void(non-event)=0`、`empty_catch=0`、`null_forgiving=0`、`max_lines=58`、`ge_60=0`；49 个 `async void` 全为事件入口且 quality ratchet 逐方法断言 await 在含 `ReportUiException` 的 try 内。`empty catch` 已归零；但仓内仍有 ~74 个 `catch{WriteCrash}` 后继续的半吞点，所以 SR-24/Q-03 仍 accepted。
- **Q-02 的旧残余“143 行”已过时**：当前最大成员块 58 行、`ge_60=0`；纯逻辑 AgentPlanFactory/WorkbenchPlanText/AdeGraphView 已有行为断言。但 WorkbenchPage 主文件仍 1548 行 + 4 个 partial（约 2.9k 行），未达“只剩编排”，保留 accepted。
- **Q-08 / Q-10 的新证据**：i18n source CJK=0/605 文件、resw 双语 5268 key 一致、page_x_uid=1893；真实 WinUI 窗口 UIA smoke **63/63 PASS**（真 HWND/UIA 树/SendKeys，`logs/winui-uia-smoke.json`，run 2026-12-27）；App.Core coverage **line 91.98% / branch 82.03%**（`WINDOWS_IADE_APPCORE_COVERAGE_MEASURED-2026-12-27/summary.json`）；app-native CI 已跑 App.Core.Tests/多个 Smoke/perf 6-op SLO/startup bench/MSBuild+MSIX。但 UIA 只 1 条主旅程、需交互桌面未入 CI；IadeSmoke/WorkbenchSmoke/UiSmoke 仍未入 CI、verify.sh 无 app/windows → Q-08/Q-10 仍 accepted。
- **SR-25 → deferred**：仅复核未改动。原始结论仍成立（未发现可证 O(n²)，问题是 Dataset/ObjectModeler/OrderDetail 的 O(n) 全量同步 core/渲染）；本轮 perf 收口集中在 Orders 1000/perf gate/Myers，未对这三页实测或异步化。`defer_reason` + `review_after=2027-03-31` 已记录，owner=lead。
- **SR-23** 保持 fixed：MyersLineDiff O(ND)+trace、有界回退仍为当前实现；本轮重跑 App.Core.Tests exit 0，P01 DiffLines 5000/25=2ms、10000/~1MB/50=10ms、4000×4000 fallback=40ms（该构建的实际输出，与本报告末“验证边界”一致）。

## 3. 验证证据（本机，2026-12-27）

| 命令 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_risk_ledger.py --self-test` | exit 0；`self-test ok`（含 deferred/reason+next 反例） |
| `python -X utf8 scripts/windows_risk_ledger.py --check --as-of 2026-12-27 --strict-freshness` | exit 0；items 36；`fixed 22 / accepted 13 / deferred 1`；freshness `current 36 / stale 0 / expired 0` |
| `python -X utf8 scripts/windows_risk_ledger.py --check --json --as-of 2027-04-01` | exit 1；36 项 expired（过期门仍生效） |
| `python -X utf8 -m pytest app/tests/test_windows_risk_ledger.py -q` | **4 passed** |
| 相关 Windows 静态门 19 文件（quality/internal ratchet、i18n lint/resources、xaml_wellformed、v6_pages、ops_registered、docs_stats/doc_numbers、csharp_coverage、ux_contract、setparams_session_conflict、ux_save_shortcuts、p01_perf、perf_gate、iade/mapping/orders typed view） | **130 passed in 16.30s** |
| `python -X utf8 scripts/windows_internal_quality_ratchet.py --check` | ok（20 metrics <= baseline；当前 async_void 0 / empty_catch 0 / null_forgiving 0 / max_lines 58 / ge_60 0） |
| `python -X utf8 scripts/windows_docs_stats.py --check` | ok（issues=[]；advisory 仍在：README 静态门命令漏列；pages 82 / page_buttons 685 / page_x_uid 1893 / test_projects 8） |
| `$env:NF_CORE_DLL=<repo>/app/core/target/release/nf_app_core.dll; dotnet app/windows/tests/NFStudio.App.Core.Tests/bin/Release/net8.0/NFStudio.App.Core.Tests.dll` | **exit 0**，末行 `PASS: ...`（输出含 P01 DiffLines 2/10/40ms；此前 19:05 的 Release 构建） |

未重跑全量 `pytest app/tests`（远大于本任务范围）；未重跑真实桌面 UIA（引用 2026-12-27 已记录且 JSON/日志/哈希保留的 63/63 证据）；未重跑 live perf gate（引用已记录 baseline/coverage 证据与当前源码检查）。

## 4. 仍存风险（accepted / deferred 与 fixed 项残余）

- **SR-06 [accepted, S1] Studio FFI 直调无 capability/consent 层；多处 service 把 confirm 写死 true**
  - 残余：`FFI 无 capability/consent 层；其余 iade-* 写 op（Annotate/UpdateBlock/Delete*/Import*/CreateReceipt 等）无 C# 确认闸。`
  - next：`2027-03-31 前引入统一 capability/consent 层并把默认 confirm=true 写入口改显式确认（逐项盘点 iade-* 写 op）。`；deadline=`2027-03-31`
- **SR-10 [accepted, S2] SecurityService Allow/Redact/Scan 是演示页本地函数，Allow 无执行面调用、Scan 未接入口**
  - 残余：`Allow 仍仅 SecurityPage 展示；Scan 仍未接入口。`
  - next：`2027-03-31 前把 Allow/Scan 接入真实执行面（AI/工具调用/导入）或删除演示壳。`；deadline=`2027-03-31`
- **SR-17 [accepted, S2] 大量 UI 线程同步重活：整根 Export/Backup zip、Restore 解压、Batch 重放、IadePage.Refresh 等**
  - 残余：`IadePage.Refresh、OrderDetail/Dataset/Mapping/Board/Settings 等同步 UI 重活仍在。`
  - next：`2027-03-31 前逐页盘点并后台化/取消化 IadePage.Refresh 等剩余同步重活。`；deadline=`2027-03-31`
- **SR-24 [accepted, S2] 62 处裸 catch 吞真失败（坏订单/坏 run/坏 recipe/快照写失败仍称可回滚等）**
  - 残余：`74 个 catch{WriteCrash} 后继续点仍在（含清理/启动/读取路径）；empty_catch 计数 0。`
  - next：`2027-03-31 前分类 74 处 WriteCrash 后继续点，把 ProductionOrderService/HomePaths/StartupDiag 等真实失败改显式错误。`；deadline=`2027-03-31`
- **SR-25 [deferred, S3] Dataset/ObjectModeler/OrderDetail 性能核查：未发现可证 O(n²)，问题是 O(n) 全量同步 core/渲染**
  - 残余：`S3 性能核查：原始结论未发现可证 O(n²)，残余是 Dataset/ObjectModeler/OrderDetail 的 O(n) 全量同步 core/渲染；本轮 perf 收口集中在 Orders 1000/perf gate/Myers，未对这三页实测或改异步化，延后到下一次性能专项。`
  - next：`延后到下一次性能专项（review_after=2027-03-31）：先实测 display_rows 上限与同步刷新耗时，再决定虚拟化/异步化。`
- **Q-02 [accepted, S2] WorkbenchPage God class：2,764 行/138 方法，装配/证据/ADE/Agent 混在 UI 类**
  - 残余：`WorkbenchPage 主文件 1548 行 + Agent/Ade/Assemble/Code partial 仍含大量 UI 编排；未全部拆成可单测对象。`
  - next：`2027-03-31 前继续把 WorkbenchPage 编排中的剩余 UI/状态逻辑抽为可单测纯对象并降主文件行数上限。`；deadline=`2027-03-31`
- **Q-03 [accepted, S1] 错误处理：空 catch 75、async void 43/33 无 try、provenance 写失败仍报成功、超时迟到失败不显示**
  - 残余：`错误出口未统一；超时后失败不自动刷新（需手动重试）；74 个 WriteCrash 后继续点仍在；async_void 49 均为白名单事件入口。`
  - next：`2027-03-31 前统一错误出口模型，补超时后自动重试/失败刷新，分类处理 74 个半吞点。`；deadline=`2027-03-31`
- **Q-05 [accepted, S2] 字符串契约：S(bool)=="True" 判定反转、471 个 Call 字面量、request_fields 2 处漂移、84/431 documented:false**
  - 残余：`运行期 request_fields schema 校验未建；documented:false 未清。`
  - next：`2027-03-31 前在 C# 调用边界加 request_fields 运行期/测试期 schema 校验并清 documented:false 账。`；deadline=`2027-03-31`
- **Q-06 [accepted, S2] 写盘不统一：7 页裸 File.WriteAllText；recording-replay 只读 op 被改写成写；orderId 可 .. 穿越**
  - 残余：`写操作 confirm/reason 未处处强制（InductionService/ReflowService 默认 confirm=true）；非订单 store 仍 last-write-wins/CAS 未覆盖。`
  - next：`2027-03-31 前统一写入口 confirm/reason 强制与 CAS 策略，补齐剩余页面/服务。`；deadline=`2027-03-31`
- **Q-07 [accepted, S2] 死代码/未接线：AssemblyViewPage 零引用、SlotTasks/Editor handler 无按钮、AppServices.Iade 等零参考**
  - 残余：`无 analyzer/引用扫描零引用门禁；残余死代码未系统清理。`
  - next：`2027-03-31 前接 analyzer 或引用扫描门禁并清理残余死代码。`；deadline=`2027-03-31`
- **Q-08 [accepted, S2] 可用性/可访问性：76 按钮无 ScrollViewer、ApplyMode 只裁 22/76、AccessKey 10 冲突、151 Gray 写死、i18n 全 0**
  - 残余：`真窗 UIA 只覆盖 1 条主旅程，82 页逐页 UIA 未做；需交互桌面，未入 CI；i18n allowlist 24 条纯数据仍留源码。`
  - next：`2027-03-31 前扩展真窗 UIA 到关键页面族（或接入有桌面的 runner），持续补 i18n/a11y 覆盖。`；deadline=`2027-03-31`
- **Q-09 [accepted, S2] 无 Analyzer/TreatWarningsAsErrors；CS0108/0649/0219/8602；XAML 长行 929 字符**
  - 残余：`analyzer 基线/长行 XAML 格式化门禁未建；warning=0 依赖本机 MSBuild 实测，无 CI 门。`
  - next：`2027-03-31 前加 analyzer 基线与 XAML 格式化/长行 ratchet 并在 CI 钉住。`；deadline=`2027-03-31`
- **Q-10 [accepted, S1] 没有质量闸：HEAD 编译不过；CI 只跑 4/8 工程；Smoke 假绿；UiSmoke 27 旧 nav；verify.sh 0 处 app/windows**
  - 残余：`IadeSmoke/WorkbenchSmoke/UiSmoke 未入 CI；UIA 需桌面无 CI；verify.sh 未含 Windows；V6 逐页行为断言未做。`
  - next：`2027-03-31 前补齐 CI 工程/verify.sh 接线，评估 self-hosted desktop runner 跑 UIA，补 V6 行为断言。`；deadline=`2027-03-31`
- **Q-11 [accepted, S2] 量数与文档：91→431、172→173、2,211→2,764、UiSmoke 52→83、旧基线残留；已修 P1 仍挂旧账**
  - 残余：`README 静态门命令漏列大量静态测试（advisory）；架构文档剩余旧数字段未全清。`
  - next：`2027-03-31 前让 README 静态门命令自动取自 docs_stats/baseline，清架构文档旧数字段。`；deadline=`2027-03-31`
- **fixed 项仍登记的小残余**：SR-12（同用户 staging 信任域）、SR-20（native Load 不可抢占/需再次操作）、SR-22（非订单 store 仍 last-write-wins）、SR-15（真窗 UIA 未覆盖两页时序）、Q-01（OnPageKeyDown 26 份重复）、Q-04（页面默认 ServiceGraph.Current 97 处）。
- **验证口径残余**：perf gate baseline 391 checks 中 339 条仍 provisional（含旧 11 条被噪声拒绝的重录）；UIA 真窗需交互桌面非 CI；App.Core coverage 是 App.Core 范围，不含 WinUI App；全量 pytest / live perf gate 本任务未跑。

## 5. 逐项复判表（36/36）

| ID | 旧状态 | 新状态 | 复核依据（current HEAD） | next |
|---|---|---|---|---|
| SR-01 | fixed | **fixed** | 当前 HEAD 复核：PortableService.Export 排除 iade/keys 与 backups 且 temp 在 finally 清理；BackupService.Create 跳过 iade/keys；Program.cs 安全回归锚点仍在。 | 无新增动作；由 App.Core.Tests 安全回归与发布前全量门持续守卫。 |
| SR-02 | fixed | **fixed** | 当前 HEAD 复核：PortableService Merge/Import 先 BackupLocal 再覆盖、base 缺失计冲突；Program.cs 对应回归仍在。 | 无新增动作；回归测试守卫。 |
| SR-03 | fixed | **fixed** | 当前 HEAD 复核：SafeZip.ExtractTo 保留 entry/byte/压缩比/重名/路径边界与失败回滚；BackupService.Restore 唯一目录；SecurityRegressions.ZipRollbackAndBackupRestore 仍在。 | 无新增动作；由安全回归持续守卫。 |
| SR-04 | fixed | **fixed** | 当前 HEAD 复核：IadeSigningService.EnsureLocked 仅公私钥都不存在时生成，缺失/不匹配抛 InvalidOperationException 且不改私钥；SecurityRegressions.ReceiptAndSigning 仍断言。 | 无新增动作。 |
| SR-05 | fixed | **fixed** | 当前 HEAD 复核：回执已内嵌 public_key(Ed25519 SPKI DER)+key_fingerprint；核心 iade.rs receipt_verify_public_key 与 C# Verify 优先用回执公钥并校指纹（旧回执才回退本机公钥）；SecurityRegressions 新增换机/换钥/篡改指纹断言，e2e journeys 覆盖内嵌公钥。 | 无新增动作；旧回执无 public_key 时回退本机公钥属向后兼容。 |
| SR-06 | accepted | **accepted** | 当前 HEAD 复核：ComboWorkbench/DomainPack/IadeRestore 已显式 confirmed 且缺确认返回 NF-E-CONSENT（ConsentGates 回归）；但无统一 FFI capability/consent 层，InductionService.Apply/ReflowService.Apply 仍默认 confirm=true，其余 iade-* 写 op 无统一 C# 闸。 | 2027-03-31 前引入统一 capability/consent 层并把默认 confirm=true 写入口改显式确认（逐项盘点 iade-* 写 op）。 |
| SR-07 | fixed | **fixed** | 当前 HEAD 复核：DataRootPath.IsInside 用规范化路径 + 目录分隔符边界，单测覆盖同前缀兄弟与 traversal；Workbench ADE 仍走该守卫。 | 无新增动作。 |
| SR-08 | fixed | **fixed** | 当前 HEAD 复核：SetParams 保留 po_ 前缀/禁分隔符 id 守卫并经 OrderFileLock 锁内重读；MappingPage 保留 IndexOfAny 守卫；test_sr08_order_id_guards 与 test_windows_setparams_session_conflict 通过。 | 无新增动作。 |
| SR-09 | fixed | **fixed** | 当前 HEAD 复核：AiProvider.IsAllowedBaseUrl 只允许 https 或 loopback http，拒 userinfo/query/fragment/file；Program.cs 的 SR-09 断言仍在。 | 无新增动作。 |
| SR-10 | accepted | **accepted** | 当前 HEAD 复核：RedactText 仍覆盖 JSON 键/Bearer/sk-/URL 凭据/PEM 并有 RedactionAndLogs 回归；Allow 仍仅 SecurityPage 展示，Scan 仍只由 SecurityPage 调用，无执行面入口。 | 2027-03-31 前把 Allow/Scan 接入真实执行面（AI/工具调用/导入）或删除演示壳。 |
| SR-11 | fixed | **fixed** | 当前 HEAD 复核：IadeSigningService 保留 HardenKeyDirectory/HardenFile、先收紧后原子改名与配对校验，AppServices 启动接线；SecurityRegressions 配对不匹配/私钥不变断言仍在。 | 无新增动作。 |
| SR-12 | open | **fixed** | 当前 HEAD 复核：PackInstaller.Install 先复制私有 staging，再对 staging 调 pack-verify、校 staged id 并 Directory.Move 原子落位；本地 id 正则/拒 reparse point/失败清理。新增 PackInstallerTests.cs 覆盖源 verify 期间被改、verify 失败、穿越、junction、并发单赢家；SUBAGENT-ERROR-CONCURRENCY-REPORT 记录实现与验证。 | 无新增动作；同用户可写 root 的 staging 篡改属同权限信任域，OS ACL 隔离未做（残余备注）。 |
| SR-13 | fixed | **fixed** | 当前 HEAD 复核：SafeLog 仍先 SecurityService.RedactText 再写，超 DefaultMaxBytes=2MB 轮转 .1；SecurityRegressions.RedactionAndLogs 旧/新文件脱敏断言仍在。 | 无新增动作。 |
| SR-14 | fixed | **fixed** | 当前 HEAD 复核：内部棘轮 async_void=0（非事件 async void 为 0）；49 个 async void 均为事件入口，quality ratchet 按方法体断言每个 await 在 catch 链含 ReportUiException 的 try 内，MainWindow retry lambda 也有 try/catch。 | 无新增动作；结构 gate 持续守卫。 |
| SR-15 | fixed | **fixed** | 当前 HEAD 复核：ComboWorkbenchPage.OnNavigatedTo 只 _ = LoadCatalogAsync()，DomainPackWizardPage 只 _ = LoadDraftsAsync()，内部经 PageOps.RunAsync/BackgroundWork.Run 后台执行；不再同步 WaitForExit 180000。 | 无新增动作；时序仍需真窗/UIA 复跑（当前真窗 UIA 仅 1 条主旅程）。 |
| SR-16 | fixed | **fixed** | 当前 HEAD 复核：ComboWorkbenchService.Run 先判 run.ExitCode!=0 即返回错误（带 stdout/stderr 摘要与退出码），再解析 schema；SecurityRegressions.ConsentGates 走该服务入口。 | 无新增动作。 |
| SR-17 | accepted | **accepted** | 当前 HEAD 复核：Portable/Backup/Batch 仍用 BackgroundWork；IadePage.Refresh() 仍是同步 List/Stats 实现（IadePage.xaml.cs:98），OrderDetail/Dataset/Mapping/Board/Settings 等同步重活未清。 | 2027-03-31 前逐页盘点并后台化/取消化 IadePage.Refresh 等剩余同步重活。 |
| SR-18 | fixed | **fixed** | 当前 HEAD 复核：HomePaths 锁仍 CreateNew 原子获取、记录 process_started_at、LockHeldByOtherProcess 失败 fail-closed；App 启动预检/--new-instance 提示与 RootLock 回归仍在。 | 无新增动作。 |
| SR-19 | fixed | **fixed** | 当前 HEAD 复核：HomePaths 保留 FallbackNotice/迁移原子复制/维护边界与 restore-* 清理，维护不删用户备份 zip；SecurityRegressions.MaintenancePreservesUserBackups 仍在。 | 无新增动作。 |
| SR-20 | accepted | **fixed** | 当前 HEAD 复核：AppServices.Ensure 不再等 Gate（Monitor.TryEnter(0) 失败→PublishLoading 返回 false）；EnsureAsync 单飞、超时 CancelEnsure 取消在飞加载且 AbandonCancelled 不发布取消结果，重试 ChainAttemptLocked 排在旧加载收尾后；MainWindow.HandleStartupTimeout 调 CancelEnsure 并给重试；EnsureConcurrencyTests 断言 <500ms/attempt 合并不堆积/真实 missing 失败。 | 无新增动作；CoreClient.Load 原生调用仍不可中途抢占（残余备注）。 |
| SR-21 | fixed | **fixed** | 当前 HEAD 复核：BatchJobService 取消为未处理项补 cancelled 结果/事件/台账状态；JobStore 坏 jobs.json 先隔离 jobs.corrupt-* 再 Upsert；SecurityRegressions.JobsAndBatchCancel 仍在。 | 无新增动作。 |
| SR-22 | fixed | **fixed** | 当前 HEAD 复核：SetParams/ProductionOrderService 订单写入走 OrderFileLock+锁内重读+revision+canonical_digest CAS+AtomicFile.WriteAllTextIfUnchanged（SetParamsCasTests）；MappingPage 保留 WriteAllTextIfUnchanged；IadeReceiptService/AppSettings/WorkbenchSessionStore 等改用 AtomicFile 唯一临时名；Python order edit/params set 等 9 个 leaf 加 --if-match-digest（ADR-0007、test_order_transaction_boundary、TransactionBoundaryTests）。 | 无新增动作；其它非订单 store（RecipeCard/AgentPolicy/TranslationMemory 等）仍 last-write-wins，后续按需 CAS（残余备注）。 |
| SR-23 | fixed | **fixed** | 当前 HEAD 复核：DiffLines 仍为 MyersLineDiff.Compute O(ND)+trace、MaxTraceEdits 有界回退；P01DiffTests 与 test_windows_p01_perf 断言/实测仍通过（App.Core.Tests 本轮 exit 0，diff 2-10ms/40ms fallback）。 | 无新增动作。 |
| SR-24 | accepted | **accepted** | 当前 HEAD 复核：空 catch 计数已归零（内部质量棘轮 baseline=0，当前 0）；Workbench 持久化写失败改显式错误（WorkbenchPersistenceTests/WorkbenchPersistence）；但仓内仍有 74 个 catch 块记 WriteCrash 后继续（含清理/启动/读取 best-effort），半吞失败宽口径未清零。 | 2027-03-31 前分类 74 处 WriteCrash 后继续点，把 ProductionOrderService/HomePaths/StartupDiag 等真实失败改显式错误。 |
| SR-25 | open | **deferred** | 2026-12-27 仅复核未改动：原始结论仍成立——未发现可证 O(n²)，问题是 O(n) 全量同步 core/渲染（Dataset/ObjectModeler/OrderDetail 每次选择/按钮全量读或重建控件）；本轮 perf 收口集中在 Orders 1000/perf gate/Myers，未对这三页实测或改异步化。 | 延后到下一次性能专项（review_after=2027-03-31）：先实测 display_rows 上限与同步刷新耗时，再决定虚拟化/异步化。 |
| Q-01 | fixed | **fixed** | 当前 HEAD 复核：PageUi S/Err 各 1 份、PageBack→PageUi.Back、CoreClientExtensions.CallOp、Truth 替换与 4 项 ratchet 断言仍在；OnPageKeyDown 26 份重复未收敛（残余备注）。 | 无新增动作；后续页面重构可收敛 OnPageKeyDown 重复（残余备注）。 |
| Q-02 | accepted | **accepted** | 当前 HEAD 复核：内部棘轮 max_lines=58、ge_60=0、ge_100=0；AgentPlanFactory/WorkbenchPlanText/AdeGraphView 由 Program.cs 行为断言覆盖；WorkbenchPage 仍为 1548 行主文件+4 个 partial（共约 2.9k 行），未达只剩编排。 | 2027-03-31 前继续把 WorkbenchPage 编排中的剩余 UI/状态逻辑抽为可单测纯对象并降主文件行数上限。 |
| Q-03 | accepted | **accepted** | 当前 HEAD 复核：empty_catch=0；49 个 async void 全为事件入口且 await 在含 ReportUiException 的 try 内；provenance/manifest/搜索历史写失败改显式错误（WorkbenchPersistenceTests）；超时取消+重试改为不堆积且定时显示真实 missing 错误（EnsureConcurrencyTests/SR-20）；但错误出口仍未统一为 Result/单出口，超时后失败不会自动刷新（需手动重试），74 个 WriteCrash 后继续点仍在。 | 2027-03-31 前统一错误出口模型，补超时后自动重试/失败刷新，分类处理 74 个半吞点。 |
| Q-04 | fixed | **fixed** | 当前 HEAD 复核：ServiceGraph 快照/导航注入/ServiceCatalog 原子发布仍由 4 项 ratchet 断言守卫；null_forgiving 已清零（0）；AppServices 引用仅组合根 5 处；页面仍默认取 ServiceGraph.Current（97 处）但可由导航注入测试实例。 | 无新增动作；页面默认值可后续去掉 ServiceGraph.Current 回退（残余备注）。 |
| Q-05 | accepted | **accepted** | 当前 HEAD 复核：== "True" 清零（Truth）、CoreOps 常量替换与 ops 注册测试、request_fields 2 处漂移修复仍在；Windows C# 全仓无 request_fields 运行期 schema 校验消费者，documented:false 未清。 | 2027-03-31 前在 C# 调用边界加 request_fields 运行期/测试期 schema 校验并清 documented:false 账。 |
| Q-06 | accepted | **accepted** | 当前 HEAD 复核：裸 File.WriteAllText 写盘已清零（AtomicFile，ratchet）；SetParams 锁/CAS、MappingPage CAS、Python order --if-match-digest、WorkbenchSession 冲突 CAS 已落地（SetParamsCasTests/TransactionBoundaryTests/test_order_transaction_boundary）；但写操作 confirm/reason 未处处强制（Induction/Reflow 默认 true），其它 store 仍 last-write-wins。 | 2027-03-31 前统一写入口 confirm/reason 强制与 CAS 策略，补齐剩余页面/服务。 |
| Q-07 | accepted | **accepted** | 当前 HEAD 复核：AssemblyViewNav 入口、SlotTasks 3 按钮、Editor 5 按钮、AppServices.Iade 删除与 82 页 typeof/v6_pages 静态门仍在；仍未建 analyzer/零引用扫描门，残余死代码未系统清理。 | 2027-03-31 前接 analyzer 或引用扫描门禁并清理残余死代码。 |
| Q-08 | accepted | **accepted** | 当前 HEAD 复核：i18n 已铺开——i18n_lint source CJK=0/605 文件、allowlist 24 条数据字面量、resw 双语 5268 key 一致（ux_contract）、page_x_uid=1893；a11y 全局静态门覆盖 H1/对比度/200% 缩放/可见名/键盘等价；真窗 UIA smoke 63/63 PASS（1 条主旅程）JSON/日志/哈希保留；但 82 页逐页 UIA 未做，真窗脚本需交互桌面未入 CI。 | 2027-03-31 前扩展真窗 UIA 到关键页面族（或接入有桌面的 runner），持续补 i18n/a11y 覆盖。 |
| Q-09 | accepted | **accepted** | 当前 HEAD 复核：App/Core csproj 仍 Nullable enable + TreatWarningsAsErrors=true；未新增 analyzer 基线/Directory.Build.props，XAML 长行/格式化门禁未建，warning=0 仍依赖本机 MSBuild。 | 2027-03-31 前加 analyzer 基线与 XAML 格式化/长行 ratchet 并在 CI 钉住。 |
| Q-10 | accepted | **accepted** | 当前 HEAD 复核：app-native CI 现跑 CoreClient.Tests/AiSmoke/App.Core.Smoke/App.Core.Tests、100+ Windows pytest、6-op perf/SLO 回归门与 startup bench、WinUI MSBuild+MSIX；新增 AppCore coverage job（line 91.98%/branch 82.03% 实测 baseline）；真窗 UIA 63/63 本地通过并留证据。仍未接 IadeSmoke/WorkbenchSmoke/UiSmoke 入 CI、UIA 无桌面 CI、verify.sh 无 app/windows、V6 49 页行为断言未做。 | 2027-03-31 前补齐 CI 工程/verify.sh 接线，评估 self-hosted desktop runner 跑 UIA，补 V6 行为断言。 |
| Q-11 | accepted | **accepted** | 当前 HEAD 复核：windows_docs_stats --check ok（issues=[]；pages=82/buttons=77/page_x_uid=1893/test_projects=8 与代码一致）；test_windows_doc_numbers 2 passed；仍有 advisory：README 静态门命令漏列大量静态测试文件，架构文档旧数字段未全清。 | 2027-03-31 前让 README 静态门命令自动取自 docs_stats/baseline，清架构文档旧数字段。 |

## 6. 文件改动 / 设计偏差 / 交接

- 本任务改动：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/risk.json`、`scripts/windows_risk_ledger.py`、`app/tests/test_windows_risk_ledger.py`、本报告。未 commit；未改 GATES/SELF_AUDIT/conftest。
- 设计偏差：为表达“明确延后的 S3 残余”新增 `deferred` 状态（纳入 script STATUSES 与校验：owner + defer_reason + review_after）；`evidence_freshness` 新增必填 `next` 与可选 `reviewed_head`，`reason` 改为必填且检查非空。旧 pytest 断言“35 stale / current 1 / strict 必红”是上一轮诚实快照，本轮事实变了必须更新；过期门/strict 门本身保留并实测。
- 交接：本轮全部 stale 已清（strict-freshness 在 2026-12-27 绿）；若 lead 之后改代码并提交，`verified_at` 不会自动过期（90 天 TTL 到 2027-03-27），但本报告的复核只对 HEAD `f18eda133…` 及当时工作树负责；后续提交如触及上述证据锚点应重跑 risk ledger 与相关测试。并行 agent 的 C#/CLI 改动（本任务审阅后出现）未被本报告逐项重验。
