# SUBAGENT EVI-FRESH REPORT — 轻量 evidence-freshness + risk 证据年限

- Tree: `tree-1f64f5597aee964a`
- Task: `evi-fresh`
- Repo: `D:\NinFenz`；实现时 HEAD：`52382eb2f10946bf3767a32895e6640c653f12be`
- 日期：2026-12-27
- 未执行 git commit；未改写 `app/results/GATES.json`、`app/results/SELF_AUDIT.json`、任何 conftest。

## 做了什么

### 1) 新轻量 guard：`scripts/windows_evidence_guard.py`

根因：`GATES.head == git HEAD` 这种自引用绑定无法在提交后保持绿色——被提交的 GATES.json 不可能包含“包含它自身的那个提交”的 SHA（提交 id 由文件内容决定）。所以每次提交必 stale，且把旧快照的 head 直接改成新 HEAD 是在造假。

实现改为**内容寻址 + 回执**：

- 新的回执/审计记录：`app/results/EVIDENCE_FRESHNESS.json`（schema `nf-windows-evidence-freshness/1`）。
  - `subject`：`git ls-tree -r -z --full-tree HEAD` 的全部 blob 的 sha256 汇总（kind `gate-input-head-tree-sha256/1`）。
  - `evidence.gates/self_audit.sha256`：当前 GATES/SELF_AUDIT 文件字节的 sha256；`attestation.run_head` 记录生成该快照的提交。
  - `history[]`：追加式审计记录（每次 attestation 的 UTC 时间、action、run_head、subject_digest、evidence sha256）。
- 给 gate 输入的定义：HEAD tree 的所有被跟踪 blob，**排除**生成物/审计记录：`app/results/GATES.json`、`app/results/SELF_AUDIT.json`、`app/results/EVIDENCE_FRESHNESS.json`、`app/results/logs/**`、`results/app/WINDOWS_IADE_AUDIT-2026-12-21/**`。提交证据文件本身不再让绑定失效；改动任何跟踪的 gate 输入会失效。
- GATES/SELF_AUDIT 保留真实 `head`（run head），guard 永不改它们；避免伪造 provenance。
- `--check` 只读验证：既有 G-06 快照一致性（schema/tally/QA 完整性/owner 等复用 `windows_gates_freshness.py::evaluate`，但按快照自己的 head 校验）+ receipt 的 evidence sha256 + subject digest == HEAD tree + 被跟踪 gate 输入相对 HEAD 无未提交改动。
- `--refresh`：已 fresh 时 no-op；若快照完整且 heads == HEAD 且有 tracked gate 输入无未提交变化，则签发/更新回执；否则 exit 3 要求全量重跑。
- `--refresh --full`：输入变化时先跑一次 `app/gates/run_gates.py`，再签发回执（约 20 分钟的慢路只在该走时走一次）。
- `--after-commit`：给 git post-commit 用的快速模式；fresh → exit 0；输入变了 → exit 3 提示全量刷新；加 `--full` 才自动跑全量。never commits。
- `--install-hook`：向 `.git/hooks/post-commit` 追加受管块（保留既有内容、幂等、带 sentinel）。
- 退出码：`0` fresh/attested/已安装/self-test ok；`1` `--check` stale/invalid/missing；`3` refresh/after-commit 需要 commit 输入或需要 full run；`2` 用法/IO/非 git/全量运行失败。
- 所有模式支持 `--json`（`--quiet` 抑制文本）；报告 schema `nf-windows-evidence-guard-report/1`。

典型（lead 集成时）流程：

```
# 1. 先把所有被跟踪 gate 输入改动 commit（本任务要求我不能 commit，所以留给你）
python scripts/windows_evidence_guard.py --refresh --full --json   # 跑一次全量 gates 并写回执
# 2. 把 app/results/GATES.json、SELF_AUDIT.json、EVIDENCE_FRESHNESS.json commit 为证据提交
python scripts/windows_evidence_guard.py --check --json             # 提交证据后仍应 fresh
python scripts/windows_evidence_guard.py --install-hook            # 可选：本地提交后自动检查
```

注意：subject 来自 **HEAD tree**，未 `git add` 的 untracked gate 输入不纳入绑定；全量刷新前请把新脚本/测试/文档都 stage/commit 掉。

### 2) gate 测试

- 新增 `app/tests/test_windows_evidence_guard.py`（7 个隔离临时 git repo 测试，不触碰真实 GATES/SELF_AUDIT）：
  - self-test；证据文件提交后跨 HEAD 仍 fresh（验证自引用问题已解）；untracked 快照 attest；
  - stale 输入 → check exit 1、fast refresh exit 3、证据字节不被改写；commit 输入后仍 stale → needs_full_run；模拟全量快照后 refresh green；
  - `--after-commit` 空提交绿、改输入后 exit 3 且不自动 commit/不静默绑定；
  - `--install-hook` 保留既有 hook 内容且幂等；tampered GATES 不绿。
- 更新 `app/tests/test_windows_gates_freshness.py`：保留旧只读字面 head 诊断测试；blocking green 改为验证 guard 回执（subject digest、snapshot_ok、evidence sha256、dirty gate inputs 空）。
- 更新 `app/tests/test_windows_risk_ledger.py`：结构与完整性、freshness 诚实性（current 1 / stale 35）、过期与 strict gate。

### 3) risk.json 证据年限/过期状态

修改 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/risk.json`：

- 顶层新增 `evidence_policy`：schema `nf-windows-risk-evidence-policy/1`、`as_of: 2026-12-27`、`max_age_days: 90`、`unreviewed_default: stale`、状态释义、本轮 review_scope。
- 每项新增 `evidence_freshness`：`state` / `verified_at` / `reviewed_at` / `age_days` / `max_age_days` / `expires_at` / `reason`。
- **SR-23**：`status: fixed`、`evidence_freshness.state: current`、`verified_at/reviewed_at: 2026-12-27`、`age_days: 0`、`expires_at: 2027-03-27`，证据：
  - `app/windows/src/NFStudio.App.Core/MyersLineDiff.cs`（O(ND) forward+trace；MaxTraceEdits 有界回退）；
  - `app/windows/src/NFStudio.App.Core/WorkbenchCodeOps.cs`（`DiffLines` 调 `MyersLineDiff.Compute(a,b)`，不再整表 DP）；
  - `app/tests/test_windows_p01_perf.py`（Myers 静态约束/无 DP/5000-10000 行测试登记）；
  - `app/windows/tests/NFStudio.App.Core.Tests/P01DiffTests.cs`（5000/10000 行精度+性能、随机 oracle、4000×4000 fallback）；
  - `SUBAGENT-P01-REPORT.md`（2026-12-26 实测：5000/25=2ms、10000/~1MB/50=6ms、fallback=43ms；App.Core tests exit 0）。
- 其余 **35 项全部标 `state: stale`、`reviewed_at: null`**（`verified_at` 保留 2026-12-23 上次快照，age 4 天；不把旧绿当 current）。
- `generated_at`/`head` 更新为 2026-12-27 / `52382eb2f…`，并用 `regenerated_from` 保留旧 head `2fb58146c…` 便于审计；`notes` 说明 head 只是台账重生成元数据，逐项 freshness 才是准绳。
- `scripts/windows_risk_ledger.py` 扩展：校验 policy/每项 freshness 字段与算术；`--as-of YYYY-MM-DD` 现场计算过期；`--strict-freshness` 让 stale 也红；默认 `--check` 结构合法且无 expired 即 exit 0，但 JSON 明确输出 `freshness_ok=false`、`stale_ids`、`by_state`，绝不把 stale 写成 current。

### 4) docs / CI（minimal）

- `app/gates/README.md` 增加“证据新鲜度（轻量 guard）”段：口径、命令、退出码、回执/排除项、hook、CI、risk 台账 freshness、与旧 `windows_gates_freshness.py` 的定位区分。
- 新增 `.github/workflows/evidence-freshness.yml`：push(main)/PR/dispatch 触发，仅 checkout + `python3 scripts/windows_evidence_guard.py --check --json`，无依赖、秒级。

## 验证证据（2026-12-27，本机）

| 命令 | 结果 |
|---|---|
| `python -X utf8 scripts/windows_evidence_guard.py --self-test` | exit 0，`self-test ok (stale/green/evidence-commit/after-commit)` |
| `python -X utf8 -m pytest app/tests/test_windows_evidence_guard.py -q` | **7 passed**（17.57s） |
| `python -X utf8 -m pytest app/tests/test_windows_risk_ledger.py -q` | **4 passed** |
| `python -X utf8 scripts/windows_risk_ledger.py --self-test` | exit 0，freshness current/stale/expired 覆盖 |
| `python -X utf8 scripts/windows_risk_ledger.py --check --json --as-of 2026-12-27` | exit 0，ok=true，freshness_ok=false；current 1 / stale 35 / expired 0；issues=[] |
| `python -X utf8 scripts/windows_risk_ledger.py --check --json --as-of 2027-04-01` | exit 1，expired_ids 含 SR-23（过期门生效） |
| `python -X utf8 -m pytest app/tests/test_windows_quality_ratchet.py app/tests/test_windows_internal_quality_ratchet.py app/tests/test_windows_on10_migration_guard.py app/tests/test_windows_docs_stats.py app/tests/test_windows_feature_ledger.py -q` | **39 passed**（10s） |
| `python -X utf8 -m pytest app/tests/test_windows_p01_perf.py desktop/tests/test_ci_supply_chain.py desktop/tests/test_allstar_dangerous_workflow_contract.py -q` | **25 passed**（8s；SR-23 测试与 workflow 供应链约束） |
| `python -m ruff check ...`（5 个改动 py 文件） | All checks passed |
| `python -X utf8 scripts/windows_evidence_guard.py --check --json`（真实仓库当前状态） | **exit 1 / state=stale**；`receipt_present=false`、`snapshot_ok=true`、`gates_head=self_audit_head=7623f7d57…`、`git_head=52382eb2f…`、`subject_digest=sha256:044d7abe…`；同时 `dirty_gate_inputs` 有 29 项（含其他并行 agent 的改动与本任务改动）——如实红，不假绿。 |

说明：`test_windows_gates_freshness.py` 的 blocking green 现在需要真实回执；在 lead 完成“提交输入 → `--refresh --full` → 提交回执”前，它按预期红（当前全量三文件测试：14 passed, 1 failed；唯一失败即这个待刷新的 blocking case）。

## 遗留 / 交接给 lead

1. 我未触碰 `app/results/GATES.json`、`SELF_AUDIT.json`；它们仍是工作区旧改（head 7623f7d57）且当前没有 `app/results/EVIDENCE_FRESHNESS.json`。
2. 需要在所有并行改动落定并 **commit 后** 执行 `python scripts/windows_evidence_guard.py --refresh --full --json` 跑一次全量 gates，生成 GATES/SELF_AUDIT 新 head + 回执，再 commit 证据文件。此后仅改证据/审计/日志的提交保持 green；改 gate 输入提交时 guard 会红并提示再跑 `--full`（内容变了就必须重跑，这是诚实性边界）。
3. 可选：`python scripts/windows_evidence_guard.py --install-hook` 安装 post-commit 快速检查；要自动重跑则用 `--install-hook --full`（每次改输入提交都会跑约 20 分钟，默认不装 full）。
4. `risk.json` 仅复核了 SR-23；其余 35 项保持 stale，需要后续按项复核后更新 `evidence_freshness`（`--check` 会按 `max_age_days` 自动过期并红）。

## 设计偏差（如实）

- 没有把 `refresh` 做成“把 GATES.head 改成当前 HEAD”：那会制造假绿且提交后立即再 stale；已改为内容寻址回执，并把原因写进脚本/docstring/README/测试。旧 `windows_gates_freshness.py`（ON-06 冻结 SHA 钉住）未改，只保留为字面 head 诊断。
- subject digest 覆盖整个 HEAD tree 除明确排除的生成/审计输出，因此任何 tracked gate 输入（包括 docs/README、CI 文件）变化都会要求全量刷新——保守但不会漏影响。变更只涉及排除列表内文件（GATES/SELF_AUDIT/receipt/logs/审计报告）时无需重跑。
- 不是所有未跟踪文件都纳入 digest/ dirty 检查（本仓并行 agent 常有未跟踪临时件）；新 gate 输入请先 `git add`/commit。
- `risk.json` 里的 `age_days` 是按 `evidence_policy.as_of=2026-12-27` 存储的快照值；`--check --as-of` 会用给定日期现场重算 state/expired，不依赖静态 age 字段。
