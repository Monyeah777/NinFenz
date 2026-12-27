# SUBAGENT FULL-AUDIT REPORT — 合并后的全量底层审查（第二轮）

> 后续状态：F1–F4 已修复并验证（见同目录 `SUBAGENT-FULL-AUDIT-FIX-REPORT.md`）；修复后快照 `DEFECT_HUNTER_SNAPSHOT-2026-12-27-POSTFIX.json` active 70（原 78）。下文保留发现时原文；F5 仍开放。

- task：`defect-hunter` 续作「全量审查，各个方面挖漏洞」 · tree：`tree-b7203ba04c2ddfe4` · agent：`defect-hunter-system`
- 审查起点 HEAD：`9314b628e`（工作期间被并行任务推进到 `d9313cfcf`、`19db79f2b`；本报告新发现按最后快照 `19db79f2b` 复核）
- 最终快照：`generated_at=2026-12-27T14:06:55Z`、`as_of=2026-12-27`、HEAD `19db79f2b`、dirty_entries=10
- 约束：未 commit；未改 GATES / SELF_AUDIT / conftest；未改产品代码（仅扩了 hunter 与其测试/流程文档；详见末尾「本轮改动」）。
- 结论：新发现 **5 类问题**，其中 4 类是产品/测试代码缺陷（Rust Windows 原子写、task-center live resume、perf_gate 新定时断言、order_merge 锁范围），1 类是 perf 基线已暴露的真实超预算（`v7_20.engine_15_rounds.sum`）。同时给 defect hunter 新增 `rust-rename-gap` 规则（自测+单测通过），新快照 raw **85** → 7 豁免 → active **78**（S2 31 / S3 47，S1 0）。

## 0. 本轮新增/更新的交付

| 文件 | 说明 |
|---|---|
| `scripts/windows_defect_hunter.py` | 新增 `rust-rename-gap` hunter（Rust core: remove-target-then-rename）；修复 `--hunter` 过滤时把未运行规则的豁免误报成 `stale-exemption` 的噪声 |
| `app/tests/test_windows_defect_hunter.py` | RULES 加 `rust-rename-gap`；合成夹具期望计数 22→23；8 passed |
| `docs/qa/WINDOWS_DEFECT_HUNTER.md` | 规则表加 `rust-rename-gap` 行 |
| `results/app/WINDOWS_IADE_AUDIT-2026-12-21/DEFECT_HUNTER_SNAPSHOT-2026-12-27-FULL-AUDIT.json` | 本轮最终快照（85 raw / 78 active / 7 suppressed） |
| `results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/full-audit-2026-12-27/live_resume_repro.py` | task-center live-resume 复现脚本 |
| `results/app/WINDOWS_IADE_AUDIT-2026-12-21/logs/full-audit-2026-12-27/audit-v6_58-stress.log` | v6_58 5 次隔离复跑 5/5 pass（该竞态是间歇性的；见 F1 的已记录失败） |
| 本文件 | 全量审查结果 |

（旧 `SUBAGENT-DEFECT-HUNTER-REPORT.md` / 旧 snapshot 是 `f18eda133` 时点的历史快照，不覆盖修改；本轮数据以新 snapshot 为准。）

## 1. 新发现

### F1 [S2 × 7 个文件] Rust core 的 atomic_write 先删目标再 rename：Windows 上出现「文件暂时消失 / 崩溃丢旧文件」窗口

**证据**（逐行）：

- `app/core/src/task_center.rs:237-240`：`if path.exists() { let _ = fs::remove_file(path); } match fs::rename(&tmp, path)`
- `app/core/src/my_action.rs:121-124`、`offline_task_package.rs:181-185`、`protection_lock.rs:76-79`、`reading_set.rs:190-194`、`workspace_bundle.rs:141-146`、`build_plan_render.rs:268-270` 同形（后几个是「先 rename 失败 → 删旧再 rename」的 fallback）。
- 我另写了最小 Rust 程序，本机 `rustc 1.99.1`（Windows）实测 `std::fs::rename` 会覆盖已有目标：输出 `rename-overwrite OK: NEW`。因此「Windows rename 不能覆盖」的前提不成立，预删除是多余且有害的。
- 并发读者已真实中招（不是推演）：`results/app/perf-gate/capture-sweep-2026-12-27-rest.pytest.log` 里 `test_v6_58_e2e.py::test_04...` 失败在 `_wait_progress → task-center-show`，`NF-TC-002 任务不存在 tc_8ca0621fddd8f8fb ... .json 未找到`。与 `task_center.rs` 的删除-重命名窗口完全一致。之后隔离复跑 5 次都 pass（`audit-v6_58-stress.log`），说明是间歇性竞态而不是确定性失败。
- 影响面：所有使用这些 atomic_write 的持久化（task-center 每步状态/事件、my-action、保护锁、读集、offline task package、workspace bundle、build 产物）。窗口内读侧看到 NotFound / 业务失败；若进程在窗口内崩溃或被终止，旧文件已被删除而新文件尚未改名 → **丢失上一版完整文件**（temp 残留）。
- 修法：去掉 remove_file，直接 `fs::rename(&tmp, path)`（Windows/POSIX 都由 std 处理覆盖）；若担心跨平台差异用 Windows 的 ReplaceFile/MoveFileEx 替代，但不要先删目标；加「并发读者不失败 / 在删除与 rename 之间注入崩溃后旧文件仍在」的测试。
- 已纳入常设机制：`rust-rename-gap` hunter（7 files，S2）已加正例/负例自测（负例：`safe_write` 直接 rename；注释里的 remove 不报）；`--hunter rust-rename-gap --json` 实测 7 findings，`--self-test` 仍绿。

### F2 [S2] task-center `--resume` 无条件删除活 runner 的 run.lock：可让同一任务同时有两个 runner

- 代码：`app/core/src/task_center.rs:279-299` `acquire_run_lock(root,id,resume=true)` 只要 `path.exists()` 就 `fs::remove_file(&path)`；没有检查 `run.lock` 里的 PID 是否还活着（`run.lock` 实际写入了 pid）；`task_center_run_op` 在 `1019-1040` 先看 status 非 succeeded/failed/cancelled 就调用它。
- 文档（`app/docs/CLI.md` 第 54 节）只说「进程崩溃遗留 run lock → --resume 接管」；对活 runner 传入 `--resume` 不会给 `NF-TC-007`，而是抢锁继续跑。
- 已实测（脚本存 `logs/full-audit-2026-12-27/live_resume_repro.py`）：提交 `pace_ms=1500` 的 import 任务，等 `progress.current>=1`（runner1 正在 running 且持有 run.lock）后用 `run --resume` 启第二进程。两进程都 `returncode=0`，最终 `status=succeeded`、verify ok（说明第二进程确实没有被 `NF-TC-007` 拒绝并参与了执行；正常并发 `run` 会拒绝）。本次未观察到重复事件/日志（结果仍 4 started/4 done、11 logs、1 artifact），但双 runner 已违反 run lock 的不变量，最坏会重复计算/写产物（步骤在锁外计算，running 步骤的「重做」分支 `1107-1109` 会对同一 running 步骤再算一次）。
- 修法：`--resume` 接管前读 run.lock 的 pid（同机）做存活检查；活 PID 返回 `NF-TC-007`（像普通 run 一样），只有 PID 已死/租约过期才删除。或者 run.lock 存 token+心跳，resume 必须证明旧 runner 已死。补一个「活跃 runner 存在时 --resume 必须被拒」的测试。
- 这不是本任务新引入的（task-center V6-58 起），但属于本轮全审新发现；此前 `test_09` 只覆盖「kill 后遗留锁 → resume 成功」，未覆盖 live-runner 场景。

### F3 [S2] 新一轮 perf_gate 自测引入绝对墙钟断言：`app/tests/test_perf_gate.py:331`

- `test_cpu_calibration_waits_out_boost_window_once_per_process` 里 `assert time.perf_counter() - t0 < 0.02`（t0 在第二次 `_wait_cpu_steady_state()` 调用前）；断言的是「第二次调用不睡」，但用 20ms 墙钟判定；在共享 Windows 主机上可被调度/杀软抖动假红，且绕过了本仓刚建立的 `perf_gate` 归因。
- 它是在 perf-baseline 修复 commit `d9313cfcf` 新增的（`app/tests/perf_gate.py` 的 warmed calibration 改动）；defect hunter 在 HEAD `d9313cfcf` 自动扫到（`absolute-timing-assert`，fingerprint `8345f8566c9f4839780f`）。
- 修法：删掉 `< 0.02` 的墙钟断言，只保留 `assert pg._wait_cpu_steady_state() == 0.0` ＋（如需）monkeypatch `time.sleep`/计数器断言没睡；若保留延时语义断言，走 `perf_gate.check_samples` 并给明确预算。
- 备注：这并不否定刚修好的 warmed calibration 方案；只是新增的这条测试自测违反了本仓「绝对时间断言必须过 perf_gate」的规则。

### F4 [S2，静态判断] `order_merge.apply_merge` 的订单锁过早释放，失败回滚在锁外删除新订单

- `app/cli/nf_app/order_merge.py`：`with _order_cmd._locked(root/"orders", oid):` 只包了 `write_json_atomic(op, merged)`（约 835-839）；随后在锁外写 plan / receipt（840-844）。若 plan/receipt 写失败，`except` 的 `op.unlink()`（856-860）在锁外删除刚建的 merged 订单。
- 后果：另一进程在锁释放后拿到 `orders/<oid>.lock` 并已对这个新订单做修改/使用后，旧 writer 的回滚仍会把它的 op 删掉（丢更新）；另外 readers 在 receipt 缺失时能看到半创建的 merge（`_merge_context` 依赖 receipt/plan 二者）。这是本轮统一锁改造没覆盖到的窗口（`order_branch` / `production_series` 的回滚在锁内，是对的）。
- 修法：把 plan/receipt 写入和失败回滚也放进同一个 `_locked` 作用域（至少回滚 unlink 前重新取锁并校验 op 仍等于自己写的 digest）；更稳妥：锁内先写 plan/receipt 再写 op，失败只回滚自己写的文件。
- 置信度：由代码路径静态推导，本轮未构造故障注入复现；建议 lead 决定是否本轮修（一行测试：让 receipt 写失败并让另一 writer 拿锁改 op，再触发回滚即可验证）。

### F5 [已由 perf 基线复测暴露，S2 真实超预算] `v7_20.engine_15_rounds.sum`

- `results/app/perf-gate/BASELINE.json`：`budget_ms=15000.0`、`baseline_ms=24439.3877`、`capture_rounds_ms=[24439.3877]`、source=quiet capture `capture-quiet3-2026-12-27-v7_20.jsonl`、`preflight env_noisy=false`、`provisional=0`。
- 同报告 `SUBAGENT-PERF-BASELINE-REPORT.md` 明确：这是真实 over_budget（不是噪声），正常非 capture 运行会判红。测试位置 `app/tests/test_v7_20_e2e.py:1105-1120`（15 轮 verify+compare+show+list 求和 <15s）。
- 归因建议：这是性能回归/预算不足信号，需 perf owner 拆 profile 定位（本轮全审只确认记录，不重复改阈值或预算）。

## 2. 自动猎手重扫结果（本轮最终快照）

命令：`python -X utf8 scripts/windows_defect_hunter.py --as-of 2026-12-27 --json --out .nf-logs/defect-hunter-fullaudit.json` → exit 1（默认 fail_on=S2），随后保存为 `DEFECT_HUNTER_SNAPSHOT-2026-12-27-FULL-AUDIT.json`。
**raw 85 → 7 已审豁免 → active 78：S1 0 / S2 31 / S3 47。**

| rule | raw | active | 备注 |
|---|---:|---:|---|
| jsonnode-reuse | 0 | 0 | 并行修复后保持 0 |
| unlocked-write | 6 | 5 | S2 CcosService:68 ReviewResult、AdeArtifactApplier:31 Apply；S3 3；1 条 EnsureLocked 豁免 |
| **rust-rename-gap（本轮新增）** | **7** | **7** | **S2，F1：7 个 Rust 文件** |
| async-void | 6 | 6 | S2：BatchPage:48、BoardPage:58/84/105、TaskCenter:190、WorkbenchPage.Assemble:216（try 前预置语句未被兜底；既有质量棘轮只查 await 是否在 try 内，覆盖不到这些） |
| empty-catch | 9 | 9 | S3，全带注释（质量棘轮按 `catch{ }` 字面量为 0，口径差，非假称） |
| absolute-timing-assert | 7 | **1** | 原 6 条 semantic wait 豁免不变；新增 F3 = test_perf_gate.py:331 |
| copy-anchor | 35 | 35 | S3，35 文件 / 869 个中文 resw 字面量 |
| stale-evidence | 0 | 0 | 36/36 current，0 expired |
| weak-assertion | 15 | 15 | S2，14 条 or True + 1 条自比较（上轮已列） |

> 与上轮 `SUBAGENT-DEFECT-HUNTER-REPORT.md`（70 active）相比：+7（新 rust-rename-gap）+1（perf 新测试的 timing finding）→ 78 active；7 条豁免仍有效（0 expired / 0 stale）。

## 3. 误报控制 / 回归验证

- `--self-test` → `windows_defect_hunter self-test ok`（含新增 rust-rename-gap 正例：remove+rename 1 条；负例：safe_write 直接 rename 不报、注释里的 remove 不报）。
- `python -X utf8 -m pytest app/tests/test_windows_defect_hunter.py -q` → **8 passed in 31.91s**（真实仓库扫描 85 raw/78 active 也通过 well-formed 断言）。
- `rustc 1.99.1` 小程序明示 `fs::rename` 覆盖已存在文件 → 「预删除不得已」的证据；此前复现过 `task-center-show` 的 `NF-TC-002`；5 次隔离重跑未见（间歇竞态）。
- `--hunter rust-rename-gap` 单跑 7 findings 且不会把未运行规则的豁免报 stale（本轮顺手修了该过滤 bug）。
- Bandit（product Python，medium+）只报既有设计面：`schema_gen.py:489 exec`（固定内置源码）、`gate_inproc.py:136/218 exec`、`style_pack.py:575/584 XML`、`trust/public_anchor.py:274/282 urllib` → 未提升为 finding；Python 产品侧未发现 `os.remove + replace` 同类删除窗口（0 命中）。
- 未做的：未重跑全量 pytest / 全量 cargo test / 真实桌面 UIA；本轮新发现的 Rust 修复与 `order_merge` 修复建议均未改产品代码（见下）。

## 4. 建议的修复顺序 / 下一步

1. **F1（S2×7）**：改 7 个 `atomic_write` 的预删除（改 `fs::rename` 直接覆盖），cargo test 相关模块 + 重跑 `test_v6_58`；建议同时加一条并发读者/崩溃窗口回归。
2. **F2（S2）**：`--resume` 前检查 run.lock PID 存活；活 runner 返回 `NF-TC-007`；补 live-runner 测试（本轮 repro 可直接改 pytest）。
3. **F3（S2）**：删 `test_perf_gate.py:331` 的 `< 0.02` 墙钟断言或改走 `perf_gate`；这是本轮刚进 HEAD 的测试，改完 hunter 变 0。
4. **F5**：`v7_20.engine_15_rounds.sum` 真实超预算，perf owner 按 capture 复测做 profile；不要调预算掩盖。
5. **F4**：`order_merge.apply_merge` 把 plan/receipt + 回滚纳进同一 `_locked` / digest 校验后回滚。
6. 上轮已挂起的 6 条 async-void partial guard、2 条 unlocked-write（CcosService/AdeArtifactApplier）、15 条 weak-assertion、35 文件 copy-anchor 继续按原 report 的 S2→S3 次序修；其中 6 条 async-void 不在既有质量棘轮检查面内（它只查 await-in-try），建议补 gate。
7. 本轮修改的 hunter/测试/文档是未 commit 的 gate input；lead 若要重新做 fresh attestation，需在合并后重算（当前 worktree dirty）。

## 5. 本轮改动（均未 commit）

- 改 `scripts/windows_defect_hunter.py`（+rust-rename-gap；--hunter 过滤豁免修复）
- 改 `app/tests/test_windows_defect_hunter.py`（规则清单+计数）
- 改 `docs/qa/WINDOWS_DEFECT_HUNTER.md`（规则表加一行）
- 新增 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/DEFECT_HUNTER_SNAPSHOT-2026-12-27-FULL-AUDIT.json`、`logs/full-audit-2026-12-27/{live_resume_repro.py,audit-v6_58-stress.log}`、本报告
- 未改 `app/core/src` / `app/cli/nf_app` / `app/tests/perf_gate*.py`（F1–F4 仅报告与修复建议；等 lead 分配）
