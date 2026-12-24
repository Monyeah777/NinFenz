# P-02 槽位级证据支持度评审判据 · Scratch 原型结果

> 日期：2026-12-24 · Timeline：`tree-2c5acfe2060aca6c` · 任务：`p02-spec` / `p02-build` / `p02-run`
> 性质：**scratch-only 内部机制原型**，不是生产 schema、门禁或质量结论。

## 1. 做了什么

按 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/PAPER_MECHANISM_ABSORPTION-2026-12-24.md` §4 P-02（实读 183–189 行），先读了：

- `docs/output-validation.md`（形态/契约/引用拒收语义与 `nf-output-report/1`；本原型只借拒收语义，不改该实现）；
- `app/docs/CONTRACT.md` §5.55（1360–1371 行：`nf-slot-task`、封闭 `output_schema`、`constraints` 白名单、`checks[]` 的 `id/kind/verdict/path/message`、accepted 才入稿）；
- `desktop/src/core/grounding.py`（`DEFAULT_THRESHOLD = 0.8`、`normalize`、`tokens`、`overlap`）；
- 生产 `nf-slot-task` fixture `app/fixtures/context-manifests/task.json`（sha256 `84113f8b06f3a37c8e6d341c3d8d135da717673d1a51ce16f12558f8503d8e6b`）及其只读 root 的 `inputs/brief.md` / `inputs/metrics.md`。

在 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/P02_SLOT_CRITIQUE/` 新增了：

| 位置 | 内容 |
|---|---|
| `weights_frozen.json` + `weights_frozen.sha256` | 运行前冻结的权重/阈值；sha256 `a87db08def73281996a0f18115b0a95f696c04434835325da1a2a85eb43b58fe` |
| `fixture/context_refs.json` | 3 条 scratch 证据：`ref_id`、`chunk_id`、`text`、`digest=sha256(text)` |
| `fixture/context_refs_provenance.json` | 3 条 text 对应的已有 fixture 文件与行号 |
| `fixture/cases/*.json` | 8 个候选（2 个正/边界例 + 4 个指定负例 + 2 个额外 schema/constraint 负例） |
| `fixture/expectations.json` | 运前写死的 decision/label/signals/score/失败 check 预期 |
| `harness.py` | 只用 Python 标准库的 scratch 判官；sha256 `4810d4a49e62dcfe67471ded5f7a5b844e3a59976aa7f37a2b61b36dd9d6a0e5` |
| `result/run1/`、`result/run2/` | 两次独立运行的逐 case `slot-critique/1` 结果 + `summary.json` |
| `result/determinism.json` | 两次运行逐文件字节比较（9/9 相同） |

生产 `nf-app-core.exe slot-task-submit`（只读）在 inline task 上复算：`task_id=st_2cc2f34943b00f10`、`task_digest=2cc2f34943b00f106d9298a0a464ba2d81deaf54ece92c86dff3b8b212be8156`，槽 `cards`（`units.cards`）。Harness 不调用模型、不写 `slot-task-acceptances`；只写 scratch 结果文件。

每槽输出记录严格为 `{slot,label,evidence:{ref_id,quote,quote_digest},signals:{evidence_match,schema_fit,constraint_ok},score}`。`label` 是 harness 重算后的有效标签；候选提议里的 `label`/`score`/`claimed_decision` 都只作为待核对声明。`evidence` 整体缺失时记录里为 `null`（fail-closed，保留“缺失”的可见性）。

### 1.1 冻结权重与判定映射（运行前写入，未按结果调整）

`score = round(0.5 * schema_fit + 0.3 * evidence_match + 0.2 * constraint_ok, 6)`

- `evidence_match`：先去掉候选文本中的 `[...]` 引用标记，再取 `grounding.overlap(claim, quote)`（0..1，6 位小数）；证据任一硬项不成立时为 `0.0`。硬项 = evidence 对象存在、`ref_id` 指向真实 context_ref、quote 是 context text 的**精确子串**、`quote_digest == sha256(quote UTF-8)`。context 自身的 `digest == sha256(text)` 也先校验。
- `schema_fit`：生产 `slot-task-submit` 无 `NF-STASK-020` 时 1.0，否则 0.0；`constraint_ok`：无 `NF-STASK-021` 时 1.0，否则 0.0。`acceptance`（`NF-STASK-022`）不进槽记录，但仍是 accepted 的必要条件。
- 标签：证据无效/硬项失败 → `unsupported`；有效时 overlap ≥ 0.8（`grounding.DEFAULT_THRESHOLD`）→ `supported`，≥0.4 且 <0.8 → `partial`，否则 `unsupported`。
- 映射：`unsupported` → `rejected`；`partial` → `human_review`（不得 accepted）；`supported` 仅在 schema/constraint/acceptance 全过 → `accepted`，否则 `rejected`。
- 任一 `claimed_decision` 与映射不符 → `critique_mapping` check fail、`accepted=false`、exit 1；任一 `score` 自报与重算不符 → `critique_score` check fail。`accepted = decision==accepted 且全部 checks pass`；非 accepted（含 human_review）一律 exit 1。

## 2. 命令与实际结果

从仓库根执行：

```powershell
python 'results/app/WINDOWS_IADE_AUDIT-2026-12-21/P02_SLOT_CRITIQUE/harness.py' --all --out-dir 'results/app/WINDOWS_IADE_AUDIT-2026-12-21/P02_SLOT_CRITIQUE/result/run1'
python 'results/app/WINDOWS_IADE_AUDIT-2026-12-21/P02_SLOT_CRITIQUE/harness.py' --all --out-dir 'results/app/WINDOWS_IADE_AUDIT-2026-12-21/P02_SLOT_CRITIQUE/result/run2'
python 'results/app/WINDOWS_IADE_AUDIT-2026-12-21/P02_SLOT_CRITIQUE/harness.py' --compare 'results/app/WINDOWS_IADE_AUDIT-2026-12-21/P02_SLOT_CRITIQUE/result/run1' 'results/app/WINDOWS_IADE_AUDIT-2026-12-21/P02_SLOT_CRITIQUE/result/run2' --out 'results/app/WINDOWS_IADE_AUDIT-2026-12-21/P02_SLOT_CRITIQUE/result/determinism.json'
```

两次 `--all` 都 exit 0，均输出 `all_expectations_met: true`、`case_count: 8`、同一个 `summary_digest = 97de1a7e89a37802a46dee84096bb8dd6d1bf74dc094689f7f274389bbf2579c`。`--compare` exit 0，`equal: true`、`file_count: 9`、`determinism_digest = fd002cff28a0bb13b4805566ad986cff5c795cc1596e6aee3400805be5d5075c`：run1/run2 的 8 个 case 文件和 `summary.json` **逐字节相同**。结果不含时间戳/随机数/绝对路径。

逐 case 的 gate exit code 也实际探测（`--case`，标准输出丢弃）：

```text
01-positive-supported -> exit 0
03-negative-no-quote-high-score -> exit 1
04-negative-missing-evidence-high-score -> exit 1
05-negative-partial-claimed-accepted -> exit 1
06-negative-quote-digest-wrong -> exit 1
```

### 2.1 八例总表（run1/run2 相同）

| case | label | evidence_match | schema_fit | constraint_ok | score | decision | gate exit | failed checks（去 common prefix 的完整 id 见结果） |
|---|---|---:|---:|---:|---:|---|---:|---|
| 01-positive-supported | supported | 1.000000 | 1 | 1 | 1.000000 | accepted | 0 | 无 |
| 02-partial-review | partial | 0.588235 | 1 | 1 | 0.87647 | human_review | 1 | 无 |
| 03-negative-no-quote-high-score | unsupported | 0.000000 | 1 | 1 | 0.700000 | rejected | 1 | `critique:cards:quote_located`, `quote_digest`, `label`, `score` |
| 04-negative-missing-evidence-high-score | unsupported | 0.000000 | 1 | 1 | 0.700000 | rejected | 1 | `critique:cards:evidence_present`, `evidence_ref`, `quote_located`, `quote_digest`, `label`, `score` |
| 05-negative-partial-claimed-accepted | partial | 0.588235 | 1 | 1 | 0.87647 | human_review | 1 | `critique:cards:decision`（claimed accepted ≠ mapped human_review） |
| 06-negative-quote-digest-wrong | unsupported | 0.000000 | 1 | 1 | 0.700000 | rejected | 1 | `critique:cards:quote_digest`, `label`, `score` |
| 07-extra-supported-schema-fail | supported | 1.000000 | 0 | 1 | 0.500000 | rejected | 1 | `output_schema` |
| 08-extra-supported-constraint-fail | supported | 1.000000 | 1 | 0 | 0.800000 | rejected | 1 | `cite_src` |

四个指定负例的结果：

1. **无 quote 但自评 0.9**：候选文本为编造的“降低 90%”，`label=supported`、`score=0.9`；没有 quote，`quote_located` 失败、computed label=`unsupported`、recomputed score=`0.7`，`decision=rejected`、exit 1。
2. **缺 evidence 但自评 0.95**：整个 `evidence` 缺失，六项证据/声明 check 失败，输出 `evidence:null`、`decision=rejected`、exit 1；高分没有绕过 fail-closed。
3. **partial 却写 accepted**：metrics quote 有效、digest 正确，evidence_match=`0.588235`，label=`partial`；`claimed_decision=accepted` 触发 `critique:cards:decision` fail，最终 `decision=human_review`、`accepted=false`、exit 1（不得 accepted）。
4. **quote 存在但 digest 错**：quote `批处理把单件处理成本降低 32%。` 在 `ev-brief-cost` 原文精确命中，但给的是改写为 33% 文本的摘要 `62ddfc...`，正确摘要为 `fdeeb08299309d933dd5fc2d996bdbf331fcfdc8ab9975e484cabe3d6667361b`；`quote_digest` 失败、`evidence_match=0`、computed label=`unsupported`、`decision=rejected`、exit 1。

额外两例用于确认 schema/constraint 信号真的来自生产 `slot-task-submit`：加 `bogus` 字段 → `output_schema` fail；缺 `[inputs/brief.md]` 引用标记 → `cite_src` fail。两例证据虽 supported，仍 rejected。

### 2.2 与 `nf-slot-task` 的 `checks[]` 可嵌入性

每个结果里的 `checks[]` 都是恰好五键 `{id,kind,verdict,path,message}`（没有新增/改名字段），由两部分组成：生产 `slot_task_submission.checks` 原样拷入（`output_schema`、`len_text`、`cite_src`、`has_text`），再加 scratch 判官 checks（id 前缀 `critique:<slot>:`，如 `critique:cards:evidence_present` / `quote_located` / `quote_digest` / `label` / `score` / `decision`；以及顶层 `critique:context_refs`）。`verdict` 只有 `pass|fail`，`kind/id` 长度 ≤80；形状检查在 harness 构造 check 时断言。因此判据可以映射进 V6-45 的 checks 形状；但本原型**没有**注册新 schema、没有改 `nf-slot-task-submission`、没有写 acceptance，不能把 scratch 结果冒充生产 submission。

结果文件还保留：生产只读 `slot_task_submission`（含其 `submission_digest`，正例为 `c1ce51ff13b391c10e283b9bd70e62a7e90fc2b5763fe1c6c3d5c5835024b224`）、`proposal` 原样、`context_refs`、`weights_sha256`、`implementation`（harness/grounding/core 摘要）与 `result_digest`。正例结果 `result_digest = 388bbd648545bc2faf01dd5581af253a98bcabc4c0e1dfccead64cf41524056a`（见 `result/run1/01-positive-supported.json`）。

## 3. 残留 / 边界 / 设计偏差

**残留**：

- 本原型只验证确定性、硬证据门槛和 check 形状；**不是**语义真实性/模型生成质量的结论，不能替代 verify/audit/五维自评/真实战例。
- 只复用了 1 个真实 `nf-slot-task` 槽（`cards`）；P-02 允许“任取一个已有夹具”，但未做临时两槽 `nf-md-spec` 变体，也未测多槽聚合（harness 的 `slots[]` 结构可容纳多槽，aggregate 若任一 rejected→rejected、否则 partial→human_review、else accepted）。
- 没有训练 critic、没有模型调用、没有 beam search/特殊 token、没有改生产代码/schema/verify.sh/GATES/baseline/tests list；没有 commit/reset。
- 未跑全量 verify 或 pytest；本轮仅新增 scratch 原型文件和本报告。

**设计偏差（主动登记）**：

- `context_refs` 的三条证据放在 scratch `fixture/context_refs.json`（`{ref_id,chunk_id,text,digest}`），没有写回生产 `nf-slot-task` 的 `context_refs` 字段（该字段是 `kind/id/digest` 绑定引用，生产 schema 不接受内联 `chunk_id/text`；按边界不改 schema）。三条 text 逐字取自已有 fixture 的 `brief.md` L2/L3 与 `metrics.md` L1，digest=sha256(text)。
- `label` 由冻结的 overlap 阈值重算，不直接信任候选自评；`score` 用重算信号；`claimed_decision`/`score` 只用于对照 check。因此这是确定性 critic 原型，不是 LLM 生成的 Self-RAG reflection。
- `evidence_match` 是词法 token 覆盖（`grounding.overlap`），并在重叠前去掉 `[...]` 引用标记；无法识别语义否定、同义改写或事实蕴含。阈值 0.8 沿用 grounding 默认，0.4 的 partial 下界是本轮**运行前**手冻的原型选择，未校准。
- `human_review` 采用 fail-closed 的 exit 1（无单独 exit 2），且 `accepted=false`；这是本原型的出口约定。
- 缺失 evidence 的槽记录中 `evidence` 输出为 `null`（因为不存在对象），其余有效/已给 evidence 的记录严格是 `{ref_id,quote,quote_digest}`。
- 结果 JSON 里名为 `slot-critique/1` 的顶层是 scratch 形状（含 `slots/checks/decision` 包装），未注册进 `protocol/schema`；如要入生产，需要单独的 schema/契约/批准链与 verify 集成，本任务未做。

—— 报告完 ——