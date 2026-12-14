# 发布结论复跑 v0（release conclusion）

状态：**已实装**（判据：`desktop/tests/test_release_conclusion.py` 65 项；入口：`scripts/release_conclusion.py`）。
> ⛔ 操作指令：阅读即执行——本文含可直接执行的命令与判定，勿当资料阅读。
> 最后更新：2026-12-14
> **复核（2026-12-14）**：五步流程、快照/并发/锁语义、绿红台账口径**复核不变**；权重预算同步到单一真源：
> `verify_tests` 逐测试权重 **2186.4 s / 5810 条**，占 `test_check12_budget.BUDGET_S`（**2200 s**）的 **99.4%**；
> 预算常量与容量调整理由只由 `desktop/tests/test_check12_budget.py` 承载，本页不再自设 2000 s 旧线。与 precheck 分工实读
> **25 门（`GATES` 23 + `--full` 2 慢门），覆盖关键判据**。常驻判据 `test_release_conclusion` **65 项**。
> **本轮未跑快照全量**（55–85 分钟且与判据冲突），绿红台账沿用历史取证。见「§现状对照」。
> **Status**: v0 已实装（scripts/release_conclusion.py）· 与 nf release 分工不同

## 是什么

一条命令给出「这台机器现在能不能发布」：**干净树闸门 → payload 对账 → 供应链核对 →
生成物新鲜度 → 静态棘轮 → checks-only → N 个独立分片 → 汇总**。

与 `nf release` 的分工：`nf release` 管**次序**（一致性报告 → 批准 → 回执的冻结链）；
本件管**结论**（冻结之后全部门禁到底过没过）。两者不替代。

## 为什么有它（三条都是实测教训，2026-11-04）

1. **full 档单进程太慢**：本机 35–40 分钟。分片跑与全量跑判据等价——执行器自带「分片并集 ==
   discover 全集」断言，切分只改进程数、不改判据面。
2. **脏树上跑分片会产生假红**：文档改到一半去跑分片，报了一堆 conformance / living-docs
   失败，全是中间态。所以脏树默认**拒跑**（rc=2），确需跑加 `--allow-dirty`（并打印警告）。
3. **单片跑全量 ≠ 分片跑全量**：单片（`--shards 1`）让所有测试共享一个进程，套件级顺序敏感性
   全部暴露——实测同内容「单片全量」出 8 处红、「8 片独立进程」全绿。故缺省是 **8 片**。

## 怎么用

```bash
python scripts/release_conclusion.py                 # 缺省：8 片、顺序跑（每片独立进程）
python scripts/release_conclusion.py --shards 4      # 分区数（并集必须 == 全量，执行器自带断言）
python scripts/release_conclusion.py --jobs 8        # 并发：只建议给独立 runner（单机有争用）
python scripts/release_conclusion.py --dry-run       # 只打印计划（含脏树判定），不跑
python scripts/release_conclusion.py --only-preflight   # 只跑前置面（脏树/payload/供应链/新鲜度/棘轮，约 45 秒）
python scripts/release_conclusion.py --json          # 机读汇总（含每片 rc/墙钟；失败片带输出尾部）
```

退出码：0 = 可发布 · 1 = 有失败 · 2 = 前置不满足（脏树 / 参数错 / bash 身份不对）。

### Windows 上的两个坑（2026-11-06 各花掉 30+ 分钟）

1. **bash 落到 WSL**：从 PowerShell 启动本件时，PATH 里的 `bash` 可能是
   `C:\Windows\System32\bash.exe`（WSL）。它把 `/d/NinFenz` 当成不存在的路径，
   `bash verify.sh --checks-only` 于是 **rc=1 且零输出**——看起来像「checks-only 未过」。
   现在 checks-only 之前会先跑 `bash -c 'uname -o'` 验身份（git-bash/MSYS/cygwin 才放行），
   不对就 rc=2 并说明怎么改。**跑本件请用 git-bash 的 bash**（或项目自带的 ops_bash）。
2. **日志别写进仓库**：`python scripts/release_conclusion.py > gate.log` 会把日志落在工作树里，
   脏树闸门直接拒绝（`?? gate.log`）。日志写到仓库外（如 `D:/nf-gate-logs/`）。

## 快照模式：`--snapshot`（并发会话在场时取结论）

```bash
python scripts/release_conclusion.py --snapshot            # 在 HEAD 的临时 worktree 里跑全量
python scripts/release_conclusion.py --snapshot --keep-snapshot   # 排障：跑完不删，打印路径
```

**它解决什么**：本仓常有并发会话。普通模式在**主工作区**跑，任何一方中途提交/改文件都会让结论作废
（HEAD 移动即无效；分片途中变更会即刻停）。快照模式先把 HEAD 的树**检出到临时 worktree**
（`.worktrees/gate-snap/<run>/wt`），在快照里跑内层脚本——主树之后再怎么改都不影响这次结论。

**绑定语义**：结论证明的是「**该 SHA 的那棵树**是绿的」，不是「当前工作区现在能发布」。外层仍守脏树闸门
（启动时主树必须干净；运行中的改动无影响）。

**环境隔离**（都是实测踩出来的）：
- payload 在快照里按该 SHA 重新暂存（忽略文件不跟 HEAD 走）；
- 独立 `NARRATIVE_FORGE_HOME`（快照内的守护/缓存自成一户，不会连上活树里的守护）；
- `TEMP/TMP` 指到**盘根独立目录**（`.nf-gate-tmp/<run>/tmp`）：与快照同盘（C 盘满时测试会 ENOSPC），
  且不在任何仓库树的祖先链上（否则 `findRepoRoot` 从 %TEMP% 向上命中活树，npm 包的解包机制不会被触发）；
- 内层日志边跑边落盘（`<run>/inner.log`），外层结束前不再「静默 36 分钟」；
- 陈旧快照（被强杀的 run）会自动清理；`--keep-snapshot` 可显式留存。

**边界**：快照是**干净检出**——gitignored 的构建产物（如 `engine/dotnet/dist/`）按设计不在场，
文档路径判据对「引用 gitignored 路径」放行（fresh clone 同样不在场）；判据面与普通模式**同一批**
（checks-only + 8 片），不存在「快照更松」。

## 五步各判什么

| 步 | 判据 | 不过的含义 |
|---|---|---|
| 1 供应链核对 | `node site/tools/sync-numbers.mjs` 与 `python scripts/sync_llms.py --check` | 发布文案里的数字与真源不一致（站点件数/体积、根投影）→ 先修再跑 |
| 2 生成物新鲜度 | `python scripts/freshness_check.py`（职能坐标 / 门检报告 / 一致性报告 / 审计摘要 == 实时重算） | 我改了东西忘了重跑生成器；**这一条以前要 25 分钟才在分片里出现，现在约 20 秒** |
| 3 静态棘轮 | `style_check` / `code_metrics` / `coupling_metrics` / `sast_check`（合计约 12 s） | 命中超基线：跑测试也变不绿，必须当场修 |
| 4 checks-only | `bash verify.sh --checks-only` | 结构性红（契约/回执/纯度/文档面） |
| 5 分片 | 8 个独立进程跑完全部测试，并集 == 全量 | 测试面红 |

#### 第 1、2 步为什么必须在跑测试之前

它们都是「秒级就能判、但错了会在 25 分钟后的分片里以一条红出现」的东西：

- **供应链数字（G5）**：站点件数/体积与根投影此前是「记得手动跑」的命令，而它们正是发布文案数字的
  来源——忘了跑就把旧数字发出去（实测犯过两次）。
- **静态棘轮**：风格 / 代码度量 / 耦合 / SAST 四条都是「超基线即红」，合计约 12 秒——
  2026-11-05 实测：跨会话留下的风格债正是靠这条在 checks-only 之前被拦住的。
- **生成物新鲜度**：角色坐标 / 门检报告 / 一致性报告 / 审计摘要必须是「提交件 == 实时重算」。
  实测在三轮里各让我白跑一次全量，根因永远是「改了东西忘了重跑生成器」。现在任一不过，gate 停在
  20–30 秒处并打印逐项修复命令。

## 修复回路：`--affected`（本地快回路，**不是**发布结论）

发布结论要全量（上面五步），但「改一处、验一处」不必每次都花 36 分钟。分片执行器提供选片：

```bash
python scripts/verify_tests.py --affected --list    # 先看会跑哪些（含选择理由）
python scripts/verify_tests.py --affected           # 跑受影响模块
```

选片分四类，**宁慢勿漏**：

| 变更面 | 选中 | 实测（2026-11-05） |
|---|---|---|
| 干净树 | 只跑常驻集（纯度/风格/死代码/套件隔离/预算/机器面三判据/隔离/参数登记） | 151 条（~100 s） |
| `desktop/tests/test_*.py` | 该模块的测试 | 89 条 |
| `desktop/src/core/*.py` | 反向 import 闭包（谁依赖它） | 135 条 + 常驻集 |
| 其它路径（CLI/文档…） | 测试源码里**引用了该路径**的模块（文档按 `docs/` 目录前缀） | 594 / 1007 条 |
| `verify.sh` / `protocol/` / `.github/` / 门禁本体 | **全量兜底**（改的是判据本身，选片不可信） | 全量 |

判据：`python -m unittest desktop.tests.test_verify_tests_selection`（11 项，纯函数）。

常驻集里放 `test_cli_error_framing`（~100 s）是有意的：2026-11-05/06 两次红都是「新增 argparse
参数却漏登记编码/路径闸门名单」，只有这组判据会红——不常驻就要等 36 分钟的分片才发现。
用 100 秒换 36 分钟。

**并发**：快照跑之前先拿 `.worktrees/gate-snap/.snapshot.lock`（互斥，含 pid/HEAD/时间）；
拿不到就拒绝（或 `--lock-wait N` 排队等）——单份全量在并发机器上实测 **55–75 分钟**
（第 32 次 72 分钟；负载来自同机其他会话与本仓自身的全量判据）；三份并发会显著更长
（早期实测 65+ 分钟，近期未复测）；且两份外层会互相清对方 worktree。锁的自清 `unlink` 已登记 `purity_scan.SINK_ALLOW`。

**纪律**：`--affected` 只用于本地修复回路；「可发布」的结论必须来自上面的全量五步。

供应链对象（材料清单 / 验证器摘要 / 结论绑定）见 [supply-chain-v0.md](supply-chain-v0.md)。

## 判据（可证）

```bash
# 纯函数判据（脏树闸门 / 分片汇总 / 计划生成）+ dry-run 集成
python -m unittest desktop.tests.test_release_conclusion    # 65 项全绿

# 真跑（干净树上）：checks-only + 8 片顺序跑（墙钟随机器变，不在此钉数字）
python scripts/release_conclusion.py
```

**预算线（单一真源 = `test_check12_budget.BUDGET_S`）**：`verify_tests` 逐测试权重合计 ≤ **2200 s** 视为健康——
**2026-12-14 实读 2186.4 s（5810 条逐测试权重）**，占预算 **99.4%**；最慢的 `test_precheck` 与
`test_verify_report` 的若干项是「判据跑判据」的递归成本，若越线应先拆它们。快照墙钟 55–85 分钟随机器负载浮动；
**快照运行期间避免跑全量判据**（会争 CPU，实测可拉长 10 分钟以上）。

**与 `scripts/precheck.py` 的分工**：precheck 是「高频横向面」的 4 分钟快车道（**25 门 = `GATES` 23 + `--full` 2 慢门**，
覆盖关键判据子集），用于提交前自查；它**不能**替代本件的全量结论——发布判定仍只认上面的五步。

## 绿结论台账（发布结论的取证记录）

每次 `--snapshot` 的绿结论绑定一个 SHA 与一次墙钟；下表只记「8 片 rc=0 + `checks_only_rc=0` + `head_moved=false`」的结论，
来自本地 `gate-close*.log`（不入库）。

**收录口径（第 182 轮补）**：本表是**选集**——只记本会话内跑出的发布级结论；
仓库外 `/d/nf-gate-logs/` 现存 45 份日志（18 绿 / 17 红 / 10 未完成），本表不收早期会话与调试跑。
红结论单列在下一节，**不与绿结论混号**（此前有两条红混在绿表里、还占用了序号 10，已拆开）。

| 序 | HEAD | 墙钟 |
|---|---|---|
| 1 | `8330a373` | 2870 s |
| 2 | `34f657c5` | 2804 s |
| 3 | `a5c99710` | 2658 s |
| 4 | `228253c2` | 2918 s |
| 5 | `89f499a2` | 2755 s |
| 6 | `7bca052e` | 3051 s |
| 7 | `654ad9bc` | 3894 s |
| 8 | `6fd9e3ce` | 3215 s |
| 9 | `cd0ac722` | 3656 s |
| 10 | `888299d8` | 3570 s |
| 11 | `9373ef33` | 3680 s |
| 12 | `1e0d8c20` | 3663 s |
| 13 | `0f2b5ba6` | 3625 s |
| 14 | `6d768e24` | 3720 s |
| 15 | `0aa34cc2` | 3419 s |
| 16 | `8217fc2e` | 4320 s |
| 17 | `0b355dbe` | 5039 s（84 分钟，负载异常高） |
| 18 | `715f521a` | 4581 s |
| 19 | `1d56122b` | 3915 s |
| 20 | `75ecc5b6` | 3560 s |
| 21 | `e50d6f9d` | 4023 s |

## 红结论台账（修复记录，不与绿结论混号）

| HEAD | 墙钟 | 红因与修法 |
|---|---|---|
| `3bffa75f` | 3589 s | 两片红（`gate-close43`：0/8、4/8）：文档计数漂移 + 生成物被误判死链；补文档同步与死链判定 |
| `e39ae062` | 2858 s | 四片红（`gate-close47`：1/8、2/8、4/8、5/8）：五处横向门禁失配；逐条对齐门禁名单 |
| `cb4ce9e9` | 3870 s | 一片红（`gate-close57`：7/8）：报告根含构建日期，跨午夜重算必然不同；改为「用提交日期重建」+ 钟纯度判据 |
| `2777fbb8` | 3543 s | 两片红（`gate-close76`：0/8、3/8）：编码闸漏登记 `pack_checklist` + 判据只支持包路径导入（裸名导入报 ERROR）；均已修 |
| `b2ec8512` | 超时 | 无结论：快照撞 5400 s 墙钟上限被回收（会话长时间空闲 / 机器休眠所致，非判据红）；重跑前先确认机器无并发占用 |

**红不是失败，是判据在干活**——每一行红都对应一次真实修复，记下来是为了让「红过什么」可查，
而不是把红铺平成一排绿。

## 现状对照（2026-12-14 · 以实跑为准）

| 面 | 本文声明 | 复核结果（读到本行时请重跑） |
|---|---|---|
| 五步 | 供应链 → 新鲜度 → 棘轮 → checks-only → 8 分片 | **不变**（顺序即前 1、2 步必须跑在测试前） |
| 快照模式 | HEAD 树检出到 `.worktrees/gate-snap/`，结论绑 SHA | **不变**（含 payload 暂存 / 独立 HOME / 盘根 TEMP / 锁） |
| 判据 | `test_release_conclusion` 65 项 | **65 项** |
| 权重预算 | ≤ 2200 s 健康（`test_check12_budget.BUDGET_S`） | **2186.4 s / 5810 条权重（99.4%）** |
| precheck 分工 | 「快车道，不能替代全量」 | **25 门（`GATES` 23 + 2 慢门）** |
| 绿红台账 | 绿 21 条 / 红 5 条，**不混号** | **不变**；台账来自本地 `gate-close*.log`（不入库） |
| 本轮取证 | — | **未跑快照全量**（55–85 分钟且会与判据争 CPU），只做静态核对 |

> 本表只作「当时 → 现行」导航，不替代实跑。

## 复现与引用口径

```bash
python scripts/release_conclusion.py --dry-run          # 只打印计划（含脏树判定），零成本
python scripts/release_conclusion.py --only-preflight   # 前置面约 45 秒（脏树/payload/供应链/新鲜度/棘轮）
python -m pytest desktop/tests/test_release_conclusion.py -q   # 65 项纯函数判据
```

- 引用本文时：「一条命令给结论 + 结论绑 SHA + 分区≠并发」= 长期口径；数字以 `release_conclusion --dry-run` 与权重件实读为准。
- 发布级全量（`--snapshot`）**只在需要取证时跑**；跑前确认机器无并发占用、日志写到仓库外。

## 边界

- **分区 ≠ 并发**：`--shards` 决定切几片（每片独立进程），`--jobs` 决定同时几片。发布结论用缺省。
- **不等于 `bash verify.sh` 全量档的逐条对照**：它跑的是同一批门禁（checks-only 覆盖结构面，
  分片覆盖测试面）。要在 CI 上做「单进程全量」仍用 `bash verify.sh`。
- **不冻结任何东西**：本件只判读，不写仓库（冻结请用 `nf release --freeze --apply`）。
- **payload 与 HEAD 耦合（前置闸门）**：npm 门槛要求 `packaging/npm/payload/payload-manifest.json`
  的 `source_commit == HEAD`，而 payload 是忽略文件——**「工作树干净」不代表 payload 是最新的**。
  故本件跑之前会先比一次：不一致直接 rc=2 并给出重新暂存的命令，不浪费 30 分钟跑完才发现。
  反过来说：**任何新提交都会让上一次结论失效**，重新取证前先 `node packaging/npm/tools/stage-payload.mjs`
  （只写忽略文件，不产生提交）。
