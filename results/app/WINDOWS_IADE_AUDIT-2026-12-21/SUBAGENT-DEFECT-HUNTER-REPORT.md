# SUBAGENT-DEFECT-HUNTER-REPORT — 常设 Windows 底层缺陷猎手

- task: `defect-hunter` · tree: `tree-b7203ba04c2ddfe4` · agent: `defect-hunter-system`
- 起点 HEAD：`f18eda1336b6ccf02ea9ac491db324bf6ba4662b`（工作区在使用中：最终快照 dirty_entries=42；并行子任务正在改同一棵树）
- 最终快照 generated_at：`2026-12-27T12:49:02Z` · as_of：`2026-12-27`
- 结论：已落地可重复执行、带自测/反例/对抗例与退出码的常设猎手；不是一次性报告。
  - 最终快照：raw findings **77** → 7 条已审豁免 → active **70**（S1 0 / S2 23 / S3 47）；默认 `--fail-on S2` → **exit 1**。
  - `--self-test` 通过；`pytest app/tests/test_windows_defect_hunter.py` **8 passed**；加 `test_text_hygiene.py` 共 **3439 passed**。
  - 产品代码本任务 **0 修改**（未 commit）。扫描期间并行 `jsonnode-cas-closure` 修掉 10 处 JsonNode 复用、`risk-ledger-full-review` 刷新了 risk.json；修复后本工具重扫确认归零（见「并发已修」）。

## 交付物

| 文件 | 作用 |
|---|---|
| `scripts/windows_defect_hunter.py` | 常设猎手：8 个 hunter + opt-in mutation probe + 豁免/过期/陈旧控制 + --self-test / --json / --out / --fail-on / --hunter / --as-of |
| `app/tests/test_windows_defect_hunter.py` | 8 条 pytest：自测、规则清单、合成快照排序/去重/严重度、豁免过期语义、TTL 重算、CLI 退出码、真实仓库快照 well-formed、mutant 生成确定性（app-ci 的 `pytest app/tests` 自动收集） |
| `docs/qa/WINDOWS_DEFECT_HUNTER.md` | **常设可复用流程**（何时跑、怎么分诊、豁免/到期、变异探针、新缺陷类扩规则、误报控制、可选 CI） |
| `results/app/WINDOWS_IADE_AUDIT-2026-12-21/DEFECT_HUNTER_EXEMPTIONS.json` | 7 条已审豁免（reason + owner + expires=2027-06-30），过期/失配会被报回 |
| `results/app/WINDOWS_IADE_AUDIT-2026-12-21/DEFECT_HUNTER_SNAPSHOT-2026-12-27.json` | 最终机读快照（70 active / 7 suppressed 全量 findings） |
| `results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-DEFECT-HUNTER-REPORT.md` | 本报告 |

未改 GATES / SELF_AUDIT / conftest；未 commit；没有新增 workflow（CI 步骤为可选项，见 docs）。

## 怎么跑（常设流程摘要）

    python -X utf8 scripts/windows_defect_hunter.py --self-test
    python -X utf8 scripts/windows_defect_hunter.py --as-of YYYY-MM-DD --out .nf-logs/windows-defect-hunter.json
    python -X utf8 -m pytest app/tests/test_windows_defect_hunter.py -q
    python -X utf8 scripts/windows_defect_hunter.py --mutate ux-contract --as-of YYYY-MM-DD --json

退出码：0 = 没有达到 `--fail-on`（默认 S2）的 active finding；1 = 有；2 = 用法/内部错误。
每次 Windows IADE 预览/合并前按 docs 里 7 步走：self-test → 固定 as-of 快照 → S2→S3 分诊（修 / 有 owner+到期日的豁免 / 保留债务）→ 豁免卫生 → mutation（改 helper 时）→ risk ledger → 新缺陷类扩规则。**不依赖 cron。**

## Hunters 与最终快照命中（raw → active）

| rule | 抓什么 | 默认严重度 | raw | active | 说明 |
|---|---|---|---:|---:|---|
| `jsonnode-reuse` | 调用方持有的 JsonNode/JsonObject/JsonArray 被直接挂入请求（没 DeepClone） | S2 | 0 | 0 | 初扫原型 10 处；并行修复后重扫 0（见下） |
| `unlocked-write` | 同方法同路径 read→write，无锁且无 CAS/expected 版本 | S2（诊断类 S3） | 6 | 5 | 1 条 IadeSigning 互斥分支假阳性已豁免；残余 2×S2 + 3×S3 |
| `async-void` | async void 没有把整个函数体放在顶层 try + 非空 catch 内 | S2 | 6 | 6 | 49 个 async void 中 43 个完整兜底，6 个有 try 之前/之后未保护语句 |
| `empty-catch` | catch 体为空/只有分号（有注释 S3，无注释 S2） | S2 / S3 | 9 | 9 | 9 条都带说明注释 → 全 S3；无注释的由自测覆盖 |
| `absolute-timing-assert` | assert 直接比较时间污点数值，绕过 perf_gate | S2 | 6 | 0 | 6 条均为 2026-12-27 sweep 归类为 semantic timeout wait 的残留；已豁免 |
| `copy-anchor` | 测试通过 copy fallback 断言中文 UI 文案（命中 resw 值） | S3 | 35 | 35 | 35 个文件 / 869 个字面量；按文件聚合为 1 finding |
| `stale-evidence` | 按 as-of 重算 risk.json 证据：stale 汇总 S3 / expired 汇总 S2 | S2 / S3 | 0 | 0 | 最终 36/36 current（初测 35 stale / 1 current，被并行 agent 复核刷新） |
| `weak-assertion` | 可被平凡变异击穿的恒真断言（or True / 常量 / x==x / len>=0） | S2 | 15 | 15 | 14 条 `or True` + 1 条同下标自比较 |
| `mutation-survivor` | 仅 `--mutate`：AST mutant 仍全绿 | S2（opt-in） | — | — | ux-contract：11 mutants，10 killed，1 survived，kill_rate 0.9091 |
| `stale-exemption` | 过期豁免（S2）/ 不再匹配 finding 的豁免（S3） | S2 / S3 | — | 0 | 最终 0 expired / 0 stale |

合计：raw **77**，已审豁免 **7**，active **70** = S2 23 + S3 47；`--fail-on S2` ⇒ exit 1。

### S2 当前命中（23 条）

- **unlocked-write（2）**：`app/windows/src/NFStudio.App.Core/CcosService.cs:68 ReviewResult`（读 resultPath → 写回 resultPath，无锁/CAS）、`app/windows/src/NFStudio.App.Core/Domain/Workbench/AdeArtifactApplier.cs:31 Apply`（读 before → AtomicFile 覆盖同 path，无锁/CAS）。建议按文件锁 + 读时版本/摘要 CAS；ArtifactApply 至少做 before 内容 CAS。
- **async-void（6）**：49 个既有 handler 中 43 个完整兜底；以下 6 个在 try 之前（或 catch 之后）有未保护语句，异常会从 async void 逸出到 UI 同步上下文：
  - `BatchPage.xaml.cs:48 OnRun`、`BoardPage.xaml.cs:58 OnQueue`、`BoardPage.xaml.cs:84 OnRetry`、`BoardPage.xaml.cs:105 OnReplay`
  - `TaskCenterPage.xaml.cs:190 OnRun`、`WorkbenchPage.Assemble.cs:216 OnResumeCheckpoint`
  - 例：`var lease = PageOps.Begin(); … try { await … }`、`_resuming = true; try { … }`、`_svc.TaskCenter … try`。修法：把整个 body 纳入 try（保持 XAML handler 薄），catch 内 `App.ReportUiException`；不要只包 await 一行。
- **weak-assertion（15）**：全部是 `assert ... or True` 或同下标自比较，恒真、任何变异都能通过。12 个文件：
  - `test_e2e_first_loop.py:110`（`map_out.read_bytes() == import_out.read_bytes() or True`）
  - `test_v6_45_e2e.py:1082`；`test_v6_61_e2e.py:806,809`；`test_v6_66_e2e.py:240,639`；`test_v7_03_e2e.py:746`；`test_v7_10_e2e.py:306,825`；`test_v7_22_e2e.py:439`；`test_v7_24_e2e.py:211`；`test_v7_34_e2e.py:343`；`test_v7_36_e2e.py:716`；`test_v7_47_e2e.py:1155`；`test_v7_63_e2e.py:624`
  - 完整证据/修复建议见 snapshot JSON。

### S3 当前命中（47 条）

- **copy-anchor（35 文件 / 869 个中文 UI 字面量）**：测试用 `(anchor in page or anchor in copy)` 且 anchor 命中真实 resw 文案值。改一句文案就假红。最多：`test_windows_combo_workbench_typed_view.py`（106）、`test_windows_iade_typed_view.py`（57）、`test_windows_impact_typed_view.py`（47）、`test_windows_candidates_typed_view.py`（45）、`test_windows_start_typed_view.py`（43）。修法：断言稳定资源 key（`ux_keys`）与行为，不断言文案（参考 3 处已转 key 的先例）。
- **empty-catch（9）**：均有说明注释 → S3：`AppSettings.cs:215 Save`、`AssetLibrary.cs:31 List`、`ComboWorkbenchService.cs:94 Run`、`DomainPackWizardService.cs:90 Run`、`PackStore.cs:36 List`、`ProjectStore.cs:92 List`、`RecipeStore.cs:34 List`、`WorkbenchSessionStore.cs:156 RecordConflict`、`WorkbenchPage.xaml.cs:150 SaveSession`。复核这些「静默兜底」是否应至少留痕；无注释空 catch 会以 S2 报。
- **unlocked-write（3，诊断类）**：`HomePaths.cs:235 HeartbeatLock`、`StartupDiag.cs:301 BeginBoot`、`StartupDiag.cs:321 CompleteBoot`（S3；诊断/实例心跳文件，丢一次更新影响低；仍建议加锁或 CAS）。

### 已审豁免（7 条；0 expired / 0 stale）

- **absolute-timing-assert × 6**：`test_integrity_lock.py:100`、`test_plugin_sandbox.py:409`、`test_v6_51_e2e.py:377`、`test_v6_51_e2e.py:564`、`test_v7_network_http_e2e.py:401`、`test_v7_network_http_e2e.py:831`。与 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/perf-assert-sweep-2026-12-27/residual_timing_asserts_final.json` 的 6 条语义超时等待逐条一致；2026-12-27 sweep 明确归类为 semantic wait（不是延迟预算）。owner=windows-qa，expires=2027-06-30；过期会重新 active。
- **unlocked-write × 1（误报）**：`IadeSigningService.cs:188 EnsureLocked` —— 只有 key 文件已存在时才读并 return；写只在两文件都不存在的生成分支，且 `File.Move(..., false)` first-writer-wins；不是同路径 RMW lost-update。owner=appcore，expires=2027-06-30。

## 并发已修（不是本任务改的，但本工具实测确认）

- 本任务开工时 `jsonnode-reuse` 原型实扫 10 处：`HumanConfirmationService.Batch`（subjects/subjectDigests）、`Gate`、`GateApply`（subjects）；`MyActionsService.Save/Update`（action）、`Show/Run`（parameters）；`ProtectionLockService.Digest`（target）、`CheckChange`（changes）。并行 `jsonnode-cas-closure` 在本任务扫描期间已把它们全部改成 `.DeepClone()`（其报告 `SUBAGENT-JSONNODE-CAS-REPORT.md` 列 10 处修复）。本工具最终重扫 `jsonnode-reuse = 0 findings`；修复生效可见 `git diff`。
- 开工时 `scripts/windows_risk_ledger.py --check --json --as-of 2026-12-27` 给出 `by_state={current:1, stale:35}`、`freshness_ok=false`；并行 `risk-ledger-full-review` 刷新了 risk.json，最终快照重算为 **36/36 current，0 stale，0 expired**。
- 因此本任务 **未新增产品缺陷修复**；本工具的 77 raw 是最终快照（已被并行修复影响）。原始 10 个 jsonnode 与 35 stale 的计数来自本报告写作过程中本工具的真实运行，非推测。

## 误报控制 / 已做的对抗用例

- `--self-test` 只用临时合成夹具（不读真实仓库），每个 hunter 同时断言正例被报、负例不报；并含对抗例：
  - JsonNode：`action?.DeepClone()`、`JsonNode.Parse`、字符串里的 `["action"] = action` 不报；表达式体方法（`=>`）参数直接挂载会报。
  - unlocked-write：有 `lock` / `WriteAllTextIfUnchanged` / 读写不同路径 不报；读一次写两次同路径报。
  - async-void：顶层 try+非空 catch（含 `finally`）不报；无 try、空 catch、catch 后还有语句 都会报；字符串里的 `catch (Exception) { }` 不参与解析。
  - empty-catch：注释说明的降为 S3，无注释 S2；有 `throw;` / `Debug.WriteLine` 不报。
  - timing：纯 `perf_counter` 差值、`statistics.median(samples)`、数值阈值变量都能被污点追踪；无关变量/字符串/`x < 2` 不报；`>= 0` 的下界琐碎断言跳过（语义等待则走带到期日的豁免）。
  - copy-anchor：只认「正向 in + 右侧 copy/resw/catalog + CJK 字面量 + 命中 resw 值」；`"保存成功" not in page`、`ux_keys` 断言、嵌套函数里的反向断言不报。
  - weak-assertion：`assert True`、`or True`、`len(x) >= 0`、无 Call 的 `x == x` 报；`json.dumps(...) == json.dumps(...)` 的确定性双调用与 `x["ok"] is True` 不报。
  - mutation probe：自测用合成 helper 覆盖「有边界断言 → killed」「缺边界断言 → survived」；真实 ux-contract：11 mutants / 10 killed / 1 survived / 0 invalid，唯一 survivor 是 `windows_ux_contract.py:115` `catalogs is not None → is None`（`referenced_key_problems` 显式传 catalog 且 key 合法时应返回 [] 没有断言钉住）。这给出 1 条真实 `mutation-survivor` S2（仅 `--mutate` 时计入）。
- 豁免策略：fingerprint = sha256(rule|path|identity)（不含行号，抗行移动）；豁免必须带 reason/owner/expires；过期会重新 active 且报 `stale-exemption` S2；不再匹配 finding 的豁免报 S3，防止 baseline 腐烂。自测覆盖 live / expired / stale 三种。最终 0 expired / 0 stale。

## 已知局限（不伪装成全量证明）

- 全部是启发式静态/属性探针，不是形式证明；C# 结构解析是自写的 comments/strings-aware 扫描，不含 Roslyn 语义。
- `unlocked-write` 只认「同一方法内、同一个文本路径表达式」的 RMW，且只看 `File.ReadAllText/ReadAllBytes/ReadAllLines` 与有限写 API；跨方法/通过 helper 读、或 `_lock` 由外层把持的情况不在模型内；可能漏报也可能报出需人工判分支的候选（本次唯一假阳性已豁免）。
- `async-void` 把 try 之前的语句也算「未完整兜底」——这是真实风险（async void 的同步段异常同样会逸出），但对纯赋值/无 throw 的前置语句偏保守。
- `absolute-timing-assert` 只覆盖「时间污点 vs 数值字面量/字面量阈值变量」的 assert；不自动区分 semantic timeout wait，需按 sweep 结论走有期限豁免；`duration_ms` 这种内核回报字段（未经 time 调用）当前不纳入。
- `copy-anchor` 只认 CJK 且命中 resw 值的文案；英文/短词与不经过 copy 变量的文案不在范围；它标的是测试可维护性债务（S3），不是产品错误。
- `mutation-survivor` 目前只有一个已配置 target `ux-contract`（11 mutants，约 11s），不是全仓 mutation score；其它 helper 可按 `MUTATION_TARGETS` 逐项扩。
- 真实仓库快照受并行修改影响，只对 `generated_at`/HEAD/dirty_entries 负责；最终合并后请按同一命令重跑。

## 验证证据（实跑）

| 命令 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_defect_hunter.py --self-test` | `windows_defect_hunter self-test ok`（含合成 mutation probe 的 killed≥1、survived≥1 断言） |
| `python -X utf8 -m pytest app/tests/test_windows_defect_hunter.py app/tests/test_text_hygiene.py -q` | **3439 passed in 24.47s**；其中 hunter 8 passed（真实仓库快照 17.76s、自测 1.34s、CLI 0.85s） |
| `python -X utf8 scripts/windows_defect_hunter.py --as-of 2026-12-27 --json --out results/.../DEFECT_HUNTER_SNAPSHOT-2026-12-27.json` | exit 1（默认 fail_on S2）；active 70 / raw 77 / suppressed 7 / S1 0 S2 23 S3 47；expired 0 / stale 0 |
| `python -X utf8 scripts/windows_defect_hunter.py --hunter weak-assertion --mutate ux-contract --as-of 2026-12-27 --json --out .nf-logs/defect-hunter-mutation-final.json` | exit 1（有 S2 weak-assertion + mutation survivor）；mutation: killed 10 / survived 1 / invalid 0 / mutants_total 11 / kill_rate 0.9091；survivor: line 115 IsNot → Is `catalogs is None` |
| `git diff --check` | exit 0（只有并行改动文件原有的 CRLF warning，不是本次新增） |
| `python -m py_compile scripts/windows_defect_hunter.py app/tests/test_windows_defect_hunter.py` | ok |

## 遗留 / 下一步建议（按优先级）

1. 修 **S2**：6 条 async-void partial guard（把前置语句纳入顶层 try，catch 报告）；2 条 unlocked-write（CcosService.ReviewResult、AdeArtifactApplier.Apply 加锁与内容 CAS）；15 条 weak-assertion（恢复真实比较/期望值，或对确实不稳定的断言先显式 xfail 并注明原因，不能留 `or True`）。
2. 清 **mutation survivor**：给 `windows_ux_contract.referenced_key_problems` 增加「显式 catalogs + 合法 key 返回 []」断言，kill line 115 的 `is not None` mutant，再跑 `--mutate`。
3. 降 **S3**：35 个 copy-anchor 文件（869 个文案锚点）迁到 `ux_keys` 资源键断言；9 个注释空 catch 复核是否应留痕；3 个诊断类 unlock-write 补锁。
4. 合并后重跑快照（同一命令固定 `--as-of`），按新 fingerprint 更新/删除豁免；若并行 `jsonnode-cas-closure`/`risk-ledger-full-review` 的修复已入最终树，确认 jsonnode-reuse=0 与 stale-evidence=0 仍在。
5. 可选 CI：在 `app-ci` 的 pytest 后追加猎手命令（docs 有示例）；本任务未改 workflow。新缺陷类按 docs 第 7 步扩 fixture + rule + negative control。

## 设计偏差

- 多加了 `stale-exemption` 规则（管豁免过期/失配）与 opt-in `mutation-survivor`；满足「stale evidence/risk」和「mutation-test 击穿」要求，但不属于初始点名的 8 类。
- `--fail-on` 默认 S2（因此当前仓库 exit 1 是预期；`--fail-on S1` 或 `--fail-on none` 可作为暂缓门）。工具默认会在存在 `DEFECT_HUNTER_EXEMPTIONS.json` 时自动加载；`--no-exemptions` 可看原始全部。
- 新增 docs/qa 流程文档与 audit 目录下 exemptions/snapshot 两个文件；没有新增 workflow、没有 commit、没有改 GATES / SELF_AUDIT / conftest、没有改产品代码。
- 扫描期间工作树被多个并行 agent 改写（最终 dirty_entries=42），因此「已修」里明确区分并发修复与本次工具产物；报告数字只对应 `2026-12-27T12:49:02Z` 的 snapshot JSON。
