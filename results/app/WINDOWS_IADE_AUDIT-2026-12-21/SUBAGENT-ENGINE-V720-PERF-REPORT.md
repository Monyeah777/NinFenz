# SUBAGENT-ENGINE-V720-PERF-REPORT — v7_20.engine_15_rounds.sum 性能阻塞收口

- Timeline: tree=`tree-b7203ba04c2ddfe4`; task=`engine-budget`
- Repo: `D:\NinFenz`; HEAD `19db79f2bd4984e7ea5c84554cf6740f93619290` (未 commit)
- 日期: 2026-12-27 (Asia/Shanghai)
- 结论: **可收尾**。`v7_20.engine_15_rounds.sum` 优化后安静实测 5774.45ms <= 15000ms budget，perf_gate verdict=ok / env_noisy=false；未改预算、未 skip、未改测例。

## 做了什么（根因 + 改动）

### 根因（改动前实测/cProfile）

- 改前 perf_gate 安静基线（`results/app/perf-gate/BASELINE.json`，captured 2026-12-27T13:38:21Z）: `v7_20.engine_15_rounds.sum` baseline_ms=24439.3877, budget_ms=15000.0；独立复测 15 轮 = 24.013s（verify 5.95s / compare 6.10s / show 6.04s / list 5.92s）。
- cProfile（2×15 轮，65.54s，3250 万次调用）累计时间: `resolve_source_ref` 39.97s / 16800 calls；`_build_comparison` 20.68s；`nt.stat` 25.26s；`nt._getfinalpathname`（`Path.resolve()` realpath）9.39s；`io.open` 6.03s；`schema_errors`/`jsonschema.iter_errors` 10.45s；`rr._bundle_digest` 7.46s。
- 结构原因: 每次 `_verify_core` 都从磁盘重算来源，且同一次调用内同一批文件被反复读取——35 行 comparison × 2 alt 的 `_make_ref` 在 `_build_comparison` 里解析一遍 source_ref（70 次），随后校验记录自带 `comparison.rows[].source_refs` 又解析一遍（70 次），共 140 次 `resolve_source_ref`/verify_core；每次还要重做 `Path(root).resolve()`、`_check_rel` 逐段 `is_symlink()` lstat、`is_file()` stat、`read_bytes` + `loads_strict`。此外同一份 standoff record / verify / compare / show / list 文档每轮被 jsonschema 重复校验 4 次，`_bundle_digest` 每 alt 每 verify_core 被调用 3 次（`_verify_core` 显式 stale 检查 + `_load_run` + `_inspect_parent` 内部）。
- 计时分解（改动前 15 轮，带 wrapper 的嘈杂轮 50.67s，仅看占比）: `_verify_core` 94.7%，`resolve_source_ref` 71.0%，`_build_comparison` 36.6%，`schema_errors` 7.1%，`_bundle_digest` 12.8%。

### 优化（唯一改动文件: `app/cli/nf_app/recipe_standoff.py`, +194 / -27）

1. **per-public-call 读缓存（contextvars）**：新增 `_OpCache` + `_op_scope()` + `_cached_op` 装饰器，套在 `create_standoff` / `verify_standoff` / `compare_standoff` / `show_standoff` / `list_standoffs` / `select_standoff` / `resolve_source_ref` 上（嵌套调用复用外层作用域，异常时 finally reset）。缓存只活在一次公开调用内、返回即丢弃：每次公开调用仍从磁盘重新读字节、重算 sha256、重走 tamper/stale 校验，跨调用语义不变。
2. **调用内去重**：`_resolve_root`（缓存 realpath 结果）、`_check_rel`/`_source_file`（缓存成功的路径安全检查/存在性）、`resolve_source_ref` 内缓存文件 bytes+sha、`loads_strict` 解析出的 JSON doc、JSON Pointer 取值的 value_digest、文本解码结果；`_bundle_for` 在 recipe_standoff 侧缓存 `rr._bundle_digest` 结果（未改 run_replay.py）。
3. **schema 校验内容寻址缓存（唯一跨调用缓存）**：`schema_errors(name, doc)` 以 `(schema name, sha256(canonical_bytes(doc)))` 为 key 复用校验结果（FIFO 上限 64 条，命中时返回新建的 dict 列表）。schema 校验是文档内容的纯函数；tamper 改了内容 → canonical 摘要不同 → 必然 miss 重新校验。含 tuple 或不可 canonical 的文档不走缓存（避免 canonical_bytes 把 tuple 当数组而 jsonschema 只认 list 的差异）。

### 边界/未改

- 未改 `app/tests/test_v7_20_e2e.py`、`app/tests/perf_gate.py`、`app/tests/conftest.py`、`results/app/perf-gate/BASELINE.json`、schema、CLI 文档；未 commit。
- 过程中曾给 `run_replay._bundle_digest/_inspect_parent` 加可选 `cache=` 参数，导致 `test_v7_43_e2e.py::test_t14_regression_hygiene_docs_and_no_temp_leaks` 的 git-diff hygiene 断言（run_replay.py 必须相对 HEAD 无 diff）失败；已**完整回退** run_replay.py（`git diff` 为空），最终只改 recipe_standoff.py，该测试恢复通过。

## 前后实测

| 项 | 改前 | 改后 |
|---|---|---|
| `v7_20.engine_15_rounds.sum` 安静实测 | baseline_ms 24439.39（2026-12-27T13:38:21Z capture；独立复测 24.013s） | **5774.4511ms**（perf_gate verdict=ok, env_noisy=false, ratio=0.2363, rounds=1） |
| budget | 15000ms | 15000ms（未动） |
| 相对基线 | 1.000（超预算 1.63x） | 0.236（约 4.23x 提速；距 15s 预算余量 ~9.2s / 62%） |
| 同轮 `v7_20.cli_main_flow.sum` | baseline 3078.41ms | 715.14ms（verdict=ok, budget 30000ms；该轮环境标 env_noisy=true，但在预算内即 ok） |

- 最终 perf_gate 记录: `results/app/perf-gate/sessions/session-23496.jsonl`（recorded_at 2026-12-27T14:17:59Z；`v7_20.engine_15_rounds.sum` measured_ms=5774.4511, budget_ms=15000.0, baseline_ms=24439.3877, ratio=0.2363, env_noisy=false, env_noise_reasons=[], verdict=ok）。
- 独立脚本（复现测例 15 轮同一路径，含同一 create→compare→select×3 前置状态）改后实测: warmup 3.955s；3 个测量轮 5.744s / 5.548s / 5.636s；分函数 15 次: verify 1.402s、compare 1.402s、show 1.406s、list 1.374s（合计 5.58s）。
- 改后 cProfile（2×15 轮，15.50s，1434 万次调用）残余热点: `_verify_core` 13.38s cum；`rr._bundle_digest` 4.71s / 480 calls；`nt.stat` 4.95s；`io.open` 1.87s；canonical `_check_value` 2.36s；`schema_errors` 1.19s（基本都花在 `_schema_cache_key` 的 canonical 序列化上）。

## 验证（均在本机运行）

- `python -m pytest app/tests/test_v7_20_e2e.py -q -p no:cacheprovider` → **14 passed**（首次改后 28.57s；最终代码并入下述合并跑）。
- `python -m pytest app/tests/test_v7_20_e2e.py app/tests/test_v7_19_e2e.py app/tests/test_v7_43_e2e.py app/tests/test_v6_recording_contract.py -q -p no:cacheprovider` → **51 passed in 59.26s**（最终代码，run_replay.py 已回退为 HEAD）。
- 覆盖点: q12 stale（改 run/recipe/删 recipe/移走 run → NF-RSO-004、零写）、q13 tamper 矩阵（跨调用改文件必须被重新发现）、q14 性能与确定性、V7-19 run-replay 全量、V7-43 hygiene guard。

## 残余 / 遗留

- 每次 `_verify_core` 每 alt 仍做 2 次 run 目录 bundle digest：`_verify_core` 里显式 stale 检查 1 次（须先于 `_load_run`，错误序 004 优先于 003，未改顺序）+ `rr._inspect_parent` 内部 1 次（run_replay.py 被 V7-43 hygiene 测试钉住不能改）。若以后要再提速，可在不改变错误优先级前提下重构或由 owner 调整 V7-43 守卫；当前 5.77s 已远低于 15s，无需再动。
- 单次公开调用内部的读缓存假设调用期间磁盘文件不被并发修改（原实现也是非原子的 TOCTOU 语义）；跨调用一律重新读盘，tamper/stale 检测保持原样（q12/q13 通过）。
- schema 内容缓存为进程级全局、上限 64 条；摘要碰撞概率可忽略；schema 文件本身仍走既有 `_validator_file` lru_cache，行为未变。
- 未跑全仓全量套件（不在本任务范围）；只跑了 V7-20/V7-19/V7-43/V6 recording 相关面。
- perf_gate BASELINE.json 未重捕获：measured<=budget 时 verdict 直接 ok，ratio 仅归因用；如需反映新性能基线，由主会话决定是否单独重捕获。

## 交付物

- 代码: `app/cli/nf_app/recipe_standoff.py`（唯一改动；未 commit）
- 本报告: `results/app/WINDOWS_IADE_AUDIT-2026-12-21/SUBAGENT-ENGINE-V720-PERF-REPORT.md`
- 证据: `results/app/perf-gate/sessions/session-23496.jsonl`（最终）、`session-17316.jsonl`（更早的含 run_replay cache kwarg 的版本，4593.33ms，仅参考）
