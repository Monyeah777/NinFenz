# Windows IADE · 性能预算缺口记录（2026-12-23）

全量 pytest 67 F 经过 Round 7–10 的清理（CoreOps/OnBack 合同视图、surface matrix scan、CAB examples digests、v6_65 example recapture…）后，lastfailed 剩 **11** 条——全是绝对性能预算（串行执行，无 xdist 竞争也超）。

| 测试 | 指标 | 实测 vs 预算 |
|---|---|---|
| test_run_lock_cli::test_perf_100_deps_lock_budget | lock verify p50 | 107.1ms vs ≤100ms（复跑 101.7ms）|
| test_v6_19_e2e::test_s5_perf_1000_objects_5000_edges_p95_and_stable_order | p95 | 391.9ms |
| test_v6_20_e2e::test_s5_perf_budgets_100_packages | p95 | 288.9ms |
| test_v6_23_e2e::test_s5_perf_10k_and_reassemble_100_nodes | sum | 超阈 |
| test_v6_24_e2e::test_s5_perf_1000_items_and_100_stale_recompute | stale 1000 p95 | 0.3247s |
| test_v6_30_e2e::test_s5_perf_100_sources_500_placements_impact_p95_reproject_and_digest | impact p95 | 0.2902s vs ≤0.2s |
| test_v6_31_e2e::test_s5_perf_100_points_project_diff_and_digest | card-project p95 | 0.1314s vs ≤0.12s |
| test_v6_32_e2e::test_s5_perf_100_points_and_1000_item_map | p95 | 0.1230s vs ≤0.12s |
| test_v6_34_e2e::test_performance_list100_and_start | form-template-list 100 p95 | 134.8ms vs ≤100ms |
| test_v6_35_e2e::test_s5_performance_list_and_preview_apply | list 102 specs p95 | 168.2ms vs ≤150ms |
| test_v6_kernel_e2e::test_g2_golden_chain_one_revision_digest_chain_and_fresh_rebuild | 推进耗时 | 20.27s vs ≤10s |

## 观察
- 这些是绝对预算（多数是「N 次 subprocess 调用取 p50/p95」），本机机器基线比预算只慢 3%~100%——不是 xdist 噪声：关闭 xdist 串行也失败。
- 每次 `_core`/`_core_ok` 都 spawn 一个 core 进程；许多 p95 的差别在几十 ms 内，可能主要是 Python 启动 + Rust 进程启动 + JSON 解析的固定成本，而非 op 本身。
- 本轮不调整任何阈值（不能靠改预算变绿）。正确做法：要么优化热点（先 profile），要么用同机 calibration 做相对预算并在台账里 record re-baseline + 依据。
- 这 11 条之外 8,667 个测试已通过（67F 清理：7→24→16→12→11）。

## 下一步候选
1. 对 v6_35 list 102 specs 做一次 profile：20 次 `projection-spec-list` subprocess 调用；看 core 执行时间 vs 进程启动时间（用 `canonical` no-op 校准）。
2. 对 `run-lock-verify` (100 deps) 做同样：是否 DTO 序列化/JSON 比较重复。
3. 若本机基线确实偏低（多次 median 稳定慢），在测试里加同机 baseline 的相对预算并记录原因；阈值修改须写进 REMEDIATION 与有 owner 的 accept。


## 本机校准（2026-12-23）

- `nf_app.core.call("canonical", {"value":{"a":1}})` ×20：p50 **10.43ms** / p95 **11.59ms**（= 一次 core 子进程 spawn + JSON 信封的固定成本）。
- 所以 list 102 specs p95 168.2ms 里约 10ms 是 spawn，约 158ms 是 projection_spec_list_op：对 102 个 spec 每个都 `validate_spec`（schema validate + digest + path）——热点在 op 本身，不是「只是进程启动慢」。
- 同理 lock verify 107ms 里 spawn ≈10ms，op 约 97ms；按需继续 profile 每个 op。

- Round 13 追查：`schema::schema(name)` 已用 per-schema `OnceLock` 缓存（schema.rs:2140-2174，lazy_schema!），`validate_spec` 的问题**不是**重复 parse schema；是 102 个 spec 每个都完整跑 `validate()`（手写 schema 子集 + digest + path）。下一步只能从 validator 的热点或「一次 list 共享已解析数据」下手，不能靠阈值。

- Round 14：`validate_at` 的 regex 已走全局 `Mutex<HashMap<String, Regex>>` 缓存（validate.rs:351-363），`$ref` 解析是逐次字符串解析。候选优化：① 把 `cached_regex` 的 Mutex 命中改成 thread_local（每个 spec 大量 pattern 时锁争用）；② `$ref` 的目标在编译期/OnceLock 缓存 `(schema,pointer)->*const Value`；③ `spec_digest_of` 的 `spec.clone()` 改为流式 canonical 哈希。此轮未动代码（需要 bench 才能确认收益）；新增记录。

## kernel e2e 10s 预算的硬下界（Round 16）

- `test_v6_kernel_e2e::test_g2_golden_chain...` 里有 **71 次 run_cli(")** 调用（每次 `python -m nf_app ...` 新进程）。
- 本机 bare `python -c pass` 的 subprocess 启动 p50 ≈ **114ms** → 光启动就 ≥8.1s（还不含 nf_app import/执行）。
- 因此 10s 的预算在这台机器上物理不可达；本轮复测 30.77s。结论：这条不是 core op 回归，是 test harness 的 subprocess 数量×本机启动成本；要么把该 test 改为 in-process call，要么按同机 calibration re-baseline（要写进 ledger，不改暗阈值）。
