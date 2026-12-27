# SUBAGENT FULL-AUDIT FIX REPORT — F1/F2/F3/F4 修复完成

- task：`defect-hunter` 续作（lead 已批准 F1–F4） · tree：`tree-b7203ba04c2ddfe4`
- HEAD（未 commit）：`19db79f2b` + 本报告对应的未提交修复工作区；未改 GATES / SELF_AUDIT / conftest。
- 结论：F1（7 处 Rust 预删除）、F2（resume liveness）、F3（perf_gate 墙钟断言）、F4（order_merge 锁内 + digest 回滚守卫）均已修复并通过相关测试。新增回归测试覆盖 F1（静态 hunter==0）、F2（live-runner resume 拒）、F4（锁内 receipt + 外来修改保留）。F5 真实超预算未修（仅报告，需 perf owner profile）；旧的 async-void / Ccos / AdeArtifactApplier 按 lead 指示未碰。

## 修复清单

### F1 — Rust core atomic_write 删除预删除（7 文件）

删除「先 `fs::remove_file(path)` 再 `fs::rename(tmp, path)`」的窗口，改为直接 `fs::rename` 覆盖（Rust 1.99.1 Windows 实测已能覆盖）：

- `app/core/src/task_center.rs`（删 `if path.exists(){ remove_file(path) }`）
- `app/core/src/my_action.rs`
- `app/core/src/protection_lock.rs`
- `app/core/src/offline_task_package.rs`（去掉「rename 失败再删旧重试」fallback，改为单次 rename + 失败清 tmp）
- `app/core/src/reading_set.rs`（同上）
- `app/core/src/workspace_bundle.rs`（同上）
- `app/core/src/build_plan_render.rs`（删 if path.exists remove）

验证：`cargo build --release --manifest-path app/core/Cargo.toml` → exit 0（Finished release，2m36s）；`python -X utf8 scripts/windows_defect_hunter.py --hunter rust-rename-gap --json` → 0 findings（此前后 7）；`--self-test` 绿；`app/tests/test_windows_defect_hunter.py` 的 real-repo 快照新增 `rust-rename-gap findings == 0` 的静态回归（若有人重新引入预删除即红）。

### F2 — task-center `--resume` 只接管死 runner

`app/core/src/task_center.rs`：

- 新增 `process_alive(pid)`：Windows 用 kernel32 `OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION) + GetExitCodeProcess == STILL_ACTIVE`（CloseHandle）；Unix `kill -0`；其它平台 fail-safe true。
- `acquire_run_lock(..., resume=true)` 先读 run.lock 的 owner pid（file 内容就是 pid）。owner 存活或无法解析（fail-safe）→ 返回 `NF-TC-007`「runner 仍在运行」并保留锁；只有 owner 已退出才 `remove_file` 再接管。
- 说明：`nf_app.core.call` 是 subprocess 桥，真正执行 task-center-run 并写 run.lock 的 PID 是 `nf-app-core` 子进程，不是 Python CLI wrapper。原 `test_09` 的「崩溃模拟」只 kill 了 Python wrapper，core 子进程仍活着（原先 resume 无条件删锁掩盖了这一点）。现 `test_09` 改为 kill run.lock 里的真实 owner PID，并轮询 resume 直到该 PID 退出。新增 `test_v6_58_e2e.py::test_15_live_runner_resume_is_rejected_by_liveness`：runner1 progress>=1 时 `run --resume` 必为 `NF-TC-007`、不删活锁；runner1 完成后任务 succeeded。

### F3 — `test_perf_gate.py` 去掉墙钟断言

`app/tests/test_perf_gate.py::test_cpu_calibration_waits_out_boost_window_once_per_process`：
删除 `t0 = time.perf_counter(); assert time.perf_counter() - t0 < 0.02`；改为记录 deadline、monkeypatch `pg.time.sleep` 为 sleep 记录器、断言第二次 `_wait_cpu_steady_state() == 0.0` 且 `sleeps == []`、deadline 不变。文件不再 import time。hunter 的 `absolute-timing-assert` 该条消失（raw 7→6，active 1→0；余 6 为已审豁免 semantic wait）。

### F4 — `order_merge.apply_merge` 锁范围 + 回滚 digest guard

`app/cli/nf_app/order_merge.py`：
- 把 `with _order_cmd._locked(root/"orders", oid):` 扩到包含：写新 order、写 plan、写 receipt，以及失败时全部回滚（receipt/plan/order）。不再在锁外写 plan/receipt 或在锁外 `unlink`。
- 回滚时逐文件校验仍属于本次写入：receipt 的 `receipt_digest`、plan 的 `plan_digest`、order 的 `digest(odoc)==merged_dig` 才 unlink；不再删后来 writer 的版本。
- 新增 `app/tests/test_order_merge_failure_atomicity.py`（2 passed）：(a) 注入 receipt 写失败时验证 receipt 写入瞬间 order 锁仍被持有（同进程再取锁得 `NF-ORD-008`）、失败后 order/plan/receipt 全回滚且锁释放；(b) 在 receipt 写失败前把 order 改成“外来版本”，回滚不得删除该 order（digest 不匹配）。

## 回归测试（实跑，本机）

| 命令/范围 | 结果 |
|---|---|
| `cargo build --release --manifest-path app/core/Cargo.toml` | exit 0（2m36s） |
| F2/F3/F4 定向（v6_58 test_04/09/15、test_perf_gate 新 test、order_merge_failure_atomicity） | **6 passed in 16.60s** |
| `test_v6_58_e2e.py test_v6_60_e2e.py test_v6_61_e2e.py`（task-center / my-action / protection-lock） | **43 passed in 45.75s** |
| `test_v6_53_e2e.py test_v6_54_e2e.py test_v6_59_e2e.py test_v7_06_e2e.py`（offline / reading-set / workspace-bundle / order-merge） | **55 passed in 52.51s** |
| `test_hardtech_wave0.py test_sdir_roundtrip.py`（build_plan_render 路径） | **27 passed in 3.92s** |
| `test_windows_defect_hunter.py test_perf_gate.py` | **32 passed in 37.67s**（含 real-repo hunter 快照；rust-rename-gap==0） |
| `--self-test` | `windows_defect_hunter self-test ok` |

## 修复后快照

`python -X utf8 scripts/windows_defect_hunter.py --as-of 2026-12-27 --json --out results/app/WINDOWS_IADE_AUDIT-2026-12-21/DEFECT_HUNTER_SNAPSHOT-2026-12-27-POSTFIX.json`（19db79f2b 工作区）→ exit 1：
**raw 77 → 7 豁免 → active 70（S1 0 / S2 23 / S3 47）**。
- `rust-rename-gap` 7→**0**；`absolute-timing-assert` raw 7→6（6 条仍豁免）active 1→**0**；其余 unchanged：async-void 6、unlocked-write 5、weak-assertion 15（S2），copy-anchor 35、empty-catch 9、unlocked-write S3 3（S3）。
- 上轮 `SUBAGENT-FULL-AUDIT-REPORT.md` 的 78 active（含 7 rust +1 timing）被本快照取代（同目录旧 snapshot 保留历史）。

## 修改文件（均未 commit）

- Rust：`app/core/src/{task_center.rs,my_action.rs,protection_lock.rs,offline_task_package.rs,reading_set.rs,workspace_bundle.rs,build_plan_render.rs}`
- Python：`app/cli/nf_app/order_merge.py`、`app/tests/test_perf_gate.py`、`app/tests/test_v6_58_e2e.py`、`app/tests/test_v6_58_e2e.py` 的 test_09/test_15、`app/tests/test_windows_defect_hunter.py`、新增 `app/tests/test_order_merge_failure_atomicity.py`
- 猎手/文档：`scripts/windows_defect_hunter.py`、`docs/qa/WINDOWS_DEFECT_HUNTER.md`（上轮新增 rust-rename-gap + docs）、本报告、`DEFECT_HUNTER_SNAPSHOT-2026-12-27-POSTFIX.json`
- 未改：GATES / SELF_AUDIT / conftest / 其它产品逻辑；未 commit。

## 未在本次修复范围（按 lead 指示 / 另报）
- F5 `v7_20.engine_15_rounds.sum` 真实超预算（profit owner profile；未改预算）。
- async-void 6 partial guard（旧）、CcosService.ReviewResult / AdeArtifactApplier.Apply unlocked-write（旧 S2）、weak-assertion 15、copy-anchor 35（S3）、empty-catch 9（S3）。lead 明确先不碰高风险 async-void/Ccos/Ade，本轮未碰。
- 残余注意：task-center run.lock 只存裸 PID，PID 复用/无法解析时 fail-safe 拒绝 resume（可能需人工确认）；跨机共享目录 PID 语义不适用（原设计未处理）。
