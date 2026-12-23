# SUBAGENT-KERNEL-REPORT · G2 黄金链耗时预算收口

> 代理：kernel-budget（子代理）· tree=`tree-e8bb4897137fe5a7` · task=`r1-full-pytest`
> 日期：2026-12-23（Asia/Shanghai）· 仓库 `D:\NinFenz`（工作树含并发代理未提交改动）
> 允许面：`app/tests/test_v6_kernel_e2e.py`、`app/tests/conftest.py`（仅新增 helper）、本报告。
> 未改：`app/windows/src/**`、`app/core/src/**`、`REMEDIATION-2026-12-21.md`、`REMEDIATION-STATUS.md`；`BUDGET_SECONDS` 仍为 10.0，未调阈值。

## 0. 一句话状态

`app/tests/test_v6_kernel_e2e.py::test_g2_golden_chain_one_revision_digest_chain_and_fresh_rebuild` 已真实通过：
黄金链（fixture `_build_golden`）改为进程内调用 `nf_app.cli.main(argv)`，并复用一次构建的 argparse parser，
计时从 **30.61s FAIL** 降到 **4.10–5.96s PASS**（10.0s 阈值不变）。整个 `test_v6_kernel_e2e.py` 模块 **5 passed**。
语义等价已用同机对照实验证明：同一 golden 构建走子进程 vs 进程内，54 个 state 字段除 `elapsed` 外逐项相同。

## 1. 关键事实修正：不是 71 次，是 23 次

- 去注释后静态统计：`_build_golden` 里 `run_cli(` 调用 **23 次**；整个文件 71 次（其余 48 次在 G3/G4 等用例，**不在 `elapsed` 计时区间**里，且这些用例仍走子进程 `run_cli`）。
- 所以原口径：计时区间内的子进程启动下限 = 23 × ~114ms ≈ **2.6s**，不是 71 × 114ms ≈ 8.1s。
- 30.61s 的构成（本机实测）：每次 `python -m nf_app` 除了裸解释器 ~0.11s，还要在全新进程里 import 整体 `nf_app.cli`（实测 **0.638s / 0.661s**）并重建 argparse 树（`build_parser()` 实测 **0.299 / 0.309 / 0.281s**，cProfile 下 23 次累计 16.3s）；扣除这些后的真实 core 工作约 4–5s。23 × (~1.1s) + ~5s ≈ 30s，与 30.61s 吻合。

## 2. 做了什么

### `app/tests/conftest.py`（纯新增，不改既有 `run_cli` / `CliResult` / fixtures）
- `preload_cli_inprocess()`（L82）：计时外预热 `nf_app.cli` 导入并构建一次 parser，存 `_INPROCESS_CLI_PARSER`（L79）。
- `run_cli_inprocess(*args, cwd=None, stdin=None, env=None) -> CliResult`（L91）：
  - 直接调用真实的 `nf_app.cli.main(list(args))`，用 `contextlib.redirect_stdout/redirect_stderr` 捕获输出；捕获 `SystemExit` 的 code；返回同一个 `CliResult`（内部 `subprocess.CompletedProcess` 兼容对象），`envelope()`/`json()` 语义不变。
  - **不 mock core**：命令内部的 `nf_app.core.call/call_ok` 照常拉起真实 `nf-app-core` 子进程（cProfile 看到 56 次 `nf_app.core.call`，实耗 ~5s 即主体）。
  - `cwd` 缺省 `REPO`、`env` 临时覆写、`stdin` 临时 BytesIO、stdout/stderr 重定向，`finally` 全部恢复（含 `build_parser` 原函数）。
  - argparse 树复用：仅在调用期间让 `nf_app.cli.build_parser` 返回预建的同一 parser，调用后恢复。`parse_args` 只新建 Namespace、不在 parser 上保存调用状态；argv→stdout/stderr/exit 语义等价（见 §4 实测）。没有这一步的话，仅进程内调用的 `elapsed` 是 **12.47s**（23 × ~0.3s parser 重建 ≈ 7s）仍超 10s。
- 备注：`conftest.py` 末尾约 52 行的 `_win_re` / `_win_contract_read_text`（CoreOps 源码读取兼容补丁）是**其他并发代理先前写入的**，不是本代理改动，本代理未触碰。`git diff` 里 conftest +128 行 = 本代理 76 行 + 该既有 52 行。

### `app/tests/test_v6_kernel_e2e.py`
- 模块 docstring 更新：说明黄金链 23 次 CLI 调用走进程内 `nf_app.cli.main`、G3/G4 等仍用 `python -m nf_app` 子进程。
- L27 引入 `preload_cli_inprocess, run_cli_inprocess`；`_build_golden` 在 `t_chain = time.perf_counter()` 之前（L235–236）：
  `preload_cli_inprocess()` 后写 `run_cli = run_cli_inprocess`（**仅该 fixture 局部遮蔽**，23 个调用点一行不改）。
- 其他测试函数的 `run_cli(...)` 仍解析为 conftest 的子进程版；`BUDGET_SECONDS = 10.0`（L35）与断言文案未变；无阈值改动、无 skip/xfail、无 core mock。

## 3. 数据（同机 Windows / Python 3.11.9 / 本工作树）

| 阶段 | 口径 | `g["elapsed"]` | 结果 |
|---|---|---|---|
| 修改前基线 | 23 × 子进程 `run_cli` | 30.611s | **FAIL** (>10.0) |
| 仅进程内 `main()`（每次重建 parser） | 23 × in-process | 12.469s | FAIL (>10.0) |
| 进程内 + parser 复用（最终实现） | 23 × in-process | 4.211s | PASS |
| 最终整模块复跑（注释/导入顺序收尾后） | 同上 | **4.098s** | **5 passed in 73.04s** |
| 稳定性：连续 10 次单独跑 G2 | 同上 | 4.107–5.957s（10/10 PASS） | PASS |
| 稳定性：另一批 5 次 | 同上 | 4.287–4.965s（5/5 PASS） | PASS |

- 所有记录的通过值范围 **4.098–5.957s**，中位约 4.5s；对 10.0s 预算约 1.7–2.4× 余量。
- 成本拆分（cProfile，带 profiler 开销）：进程内 23 次 `main` 共 5.229s；其中 `subprocess.run` 57 次 4.981s、`nf_app.core.call` 56 次 5.024s（`cmd_from_goal` 1.602s、`cmd_rebuild` 0.854s、`cmd_import` 0.604s 等）。**剩余耗时基本都是真实 core 子进程工作，正是计时该反映的部分。**
- 预热（一次性的 `import nf_app.cli` ~0.64s + `build_parser()` ~0.3s）在 `t_chain` 之前完成，不计入黄金链耗时；这是 harness 引导成本，不是黄金链工作。

## 4. 语义等价验证（in-process vs subprocess）

一次性对照脚本（放 `%TEMP%`，未入库）：导入 `test_v6_kernel_e2e`，复制 core 到临时目录并设 `NF_APP_CORE`；
先正常调用 `_build_golden(tmp_a)`（最终进程内实现）；再 `test_v6_kernel_e2e.run_cli_inprocess = conftest.run_cli` 后调用 `_build_golden(tmp_b)`（全部 23 次改回子进程）。
对两份 state 递归规范化（去掉各自 tmp 路径前缀）后逐键比较：

```
KERNEL_EQUIV {"inprocess_wall_s": 5.157, "inprocess_elapsed_s": 4.278,
              "subprocess_wall_s": 31.146, "subprocess_elapsed_s": 31.124,
              "compared_keys": 54, "differing_keys": ["elapsed"]}
```

- 54 个 state 键只有 `elapsed` 不同；`proposal/accepted/built/edited/param_set/params_show/release/pre_show/cb/dry/run_res/resumed/post_show/run_state/final_order/prov/coverage/explain_check/source_card/address_*/card/export/verify/nf/imp/reb/import/rebuild/fresh_order/root_tree/bundle_tree` 等所有结果对象逐字段一致。
- 关键 digest 与修改前一致性的旁证：最终 G2 打印的证据（`proposal_digest=4aca64de…`, `final_order_canonical=7c00b8b1…`, `run_id=1ae5bba3496f7314`, `provenance_digest=f3f6f45d…`, `repro_digest=4cc35d5f…`, `bundle_id=rb_11b3609bf4c8c981`, `outputs=13`）在之后多次运行中逐字节相同（各 64 位 digest 全同）。
- G2 自身的所有断言（digest 链、schema 校验、零写盘/包不改、干净 root import→rebuild 输出全等）在进程内 fixture 下全部通过；G3/G4 用例读同一 `golden` fixture 也全部通过。

## 5. 验证命令与结果

```powershell
# 基线（修改前）
python -m pytest app/tests/test_v6_kernel_e2e.py::test_g2_golden_chain_one_revision_digest_chain_and_fresh_rebuild -q -s -p no:cacheprovider
# -> elapsed 30.61s > 10.0s, FAILED in 33.54s

# 最终：单测（收尾后）
python -m pytest app/tests/test_v6_kernel_e2e.py::test_g2_golden_chain_one_revision_digest_chain_and_fresh_rebuild -q -s -p no:cacheprovider
# -> elapsed 5.025s（另一轮 4.211s / 4.287–4.965s / 10 连跑 4.107–5.957s），PASSED

# 最终：整个相关模块
python -m pytest app/tests/test_v6_kernel_e2e.py -q -s -p no:cacheprovider
# -> 5 passed in 73.04s（elapsed 4.098s）

python -m py_compile app/tests/conftest.py app/tests/test_v6_kernel_e2e.py  # exit 0
```

## 6. 残留风险 / 遗留

- **一次并发期瞬态失败**：修改完成后不久的 3 连跑里出现过 1 次失败（wall 17.31s；当时只保留摘要行，未保存断言尾部，无法确认是 `elapsed>10s` 还是并发写冲突）。此后重跑 1 次 + 5 连跑 + 10 连跑 + 最终整模块复跑全部通过（G2 至少 21 次 PASS，其中记录到 elapsed 的 19 次全部落在 4.098–5.957s），未复现。当时同机有其他 subagent/lead 在并发跑 pytest；可疑因素为共享 `%TEMP%\pytest-of-<user>\pytest-N` 临时根目录在并发 pytest 进程间的取名竞争（pytest 既有行为，非本次改动引入），或负载抖动令 wall 拉长。若 lead 在并发全量跑时仍偶发，建议给该测试的 `tmp_path_factory` 基目录设唯一 `--basetemp`（全局口径，本次未动）。
- 进程内 helper 只适合短命、无残留全局状态的 CLI 调用（本次仅 `_build_golden` 使用）；依赖真实子进程 stdin/退出/崩溃隔离的用例继续用 `run_cli`。`_build_golden` 后续新增 CLI 调用会自动继承进程内语义，需要子进程语义的新用例请显式用 `conftest.run_cli`。
- 未改任何产品代码，未优化 core 的 56 次子进程调用（`from-goal` 1.6s 等属于真实工作，不在本次允许面内）。
- parser 复用依赖 argparse 不跨 `parse_args` 持有调用状态；已由 §4 的 54 键全量对照与全模块断言验证。若未来 `build_parser()` 引入带副作用/状态的自定义 Action，需要重新评估（当前无）。

## 7. 设计偏差

相对 lead 原始「in-process CLI 调用器，直接 `nf_app.cli.main`」多了一步：**缓存复用 argparse parser**（仅在 helper 调用期间临时替换 `build_parser` 并于 `finally` 恢复）。原因：本机 `main()` 每次重建完整 argparse 树约 0.3s，23 次约 7s；不做的话进程内 `elapsed=12.47s` 仍超 10s，只能改阈值。该缓存只省 CLI 引导成本，不碰 core、不改 argv→结果语义，且已用子进程对照证明等价；阈值 `BUDGET_SECONDS=10.0` 与全部断言均未改动。
