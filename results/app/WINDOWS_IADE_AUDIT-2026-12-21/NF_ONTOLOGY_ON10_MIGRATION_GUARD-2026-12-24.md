# NF 本体 · ON-10 迁移期防双真源与旧口径冻结守卫（设计 + 只读实现）

> 性质：**迁移守卫设计提案 [P] + 可执行的只读原型**。不是已批准全局 schema、不是新真源、不是迁移完成声明、不是质量/发布通过。标题日期 2026-12-24（与文件名一致）；实际实现与验证：2026-12-25 +08。
> Timeline：`tree=tree-89b8fc11482685fa`；`task=onto-migration-guard`（来自 lead 指派）。仓库：`D:/NinFenz`。
> 快照：HEAD `a4d5fabc0d15ea28444109ba380638ffea2994c8`；工作区已有并行会话改动 `M app/results/GATES.json`、`M app/results/SELF_AUDIT.json`（不是本任务产生或修改）。本任务只新增三个文件，未 commit、未 reset，未改生产 schema / GATES / SELF_AUDIT / baseline / verify.sh / gates.json。
> 上游：精读 ON-09 全文；并以 ON-01 §0–§2、ON-02 §0–§2、ON-03 §0–§2、ON-04 §0–§2、ON-05 §0–§1、ON-06 §0–§2 为边界依据，ON-07/ON-08 为切片实现与验收背景。凡标 [P] 的字段、事件、schema 均尚未获 owner 批准；ON-09 §10 的未决项保持未决。
> 本次落盘：本报告 + `scripts/on10_migration_guard.py` + `app/tests/test_windows_on10_migration_guard.py`。测试只在 pytest `tmp_path` 内创建隔离 store / control log，不写生产文件。

## 0. 一页结论

1. **交付了一个可执行的只读 guard**：`scripts/on10_migration_guard.py` 从迁移控制日志 + 固定的 ON-06 G-06 store 只读地重算/校验状态，输出机器可读的 JSON。它不写控制日志、不写 ledger、不改 GATES/SELF_AUDIT、不产生真实裁决。
2. **新增测试 19 条全通过**（`python -m pytest app/tests/test_windows_on10_migration_guard.py -q` → `19 passed in 2.26s`，本次实测）；与已有 ON-06 测试一起跑 `35 passed in 22.74s`。没有跑 MSBuild（无 C# 改动）。
3. **当前仓库默认运行结果**：`python scripts/on10_migration_guard.py --root D:/NinFenz --json` → exit 0，`guard_ok=true`、`decision="no_canonical_authority"`、`authority="legacy_claim_only"`、`canonical_authority_present=false`、`migration_complete=false`、`violations=[]`、`conflicts=[]`，唯一 finding 是 `NO_CONTROL_RECORD`，冻结 registry 13 条。**`guard_ok=true` 只表示“守卫不变量没有违反”，既不是质量通过，也不是已有 canonical was，更不是迁移完成。**
4. **当前没有任何生产 canonical 权威被启用**：仓内没有放行后的 control log，因此没有 shadow/cutover/retired 切片，没有活动双真源窗口。`.nf-logs/on06-*` 下的隔离原型 store 是 ON-06/07/08 的切片验收材料，不是生产权威；默认 guard 不会拿它当当前真源（除非控制日志显式声明——本任务没有创建这样的控制日志）。
5. **唯一真源切换只由一个开关面表达**：新提案的 append-only 迁移控制日志 `nf-on10-migration-control/1`，它只记录“哪个切片当前由谁决定”，**禁止携带 verdict/state/canonical_state**；gate 状态仍然只能由 evidence ledger 的固定派生函数算出。旧字段仍是只读 claim，**永远不会因为 control 写了 shadow/cutover 就变成 was**。
6. **设计/实现的明确限制**：控制 schema 尚未批准；guard 当前只实现了 ON-06 的 `ldg:on06-g06` store 适配器，其它 ledger 会 `LEDGER_ADAPTER_UNAVAILABLE` fail-closed；无外部锚定/见证；guard 本身不持久化冲突记录（输出 JSON 由调用方/审计保存）；旧 Timeline 对象在仓内不可核，只能标 `coordination_claim` + `subject_relation=unknown`。详见 §8。

## 1. 三个东西不能混：控制开关、证据账本、旧 claim

| 面 | 载体 | 能回答什么 | 不能回答什么 |
|---|---|---|---|
| **迁移控制开关**（本报告新增 [P]） | `nf-on10-migration-control/1` append-only JSONL，由具名 owner 追加事件 | 某 slice 当前是 legacy_claim / shadow / cutover_open / cutover_closed / retired；消费者清单与模式；窗口开闭记录 | 不能给 gate verdict，不能写 PASS/FAIL，不能替代证据/裁决；没有 canonical_state 字段 |
| **证据账本 / canonical was** | 既有 ON-06 slice-local store（`authority.json` + `ledger.jsonl` + content-addressed blobs） | 某 pinned gate definition 对某 typed subject 的审计裁决 outcome，以及固定算法派生的七状态 + basis | 不能由 control log 或旧文件自动生成；未入账/未裁决只能是 UNKNOWN |
| **旧状态 claim** | GATES / SELF_AUDIT / verify / conformance / risk / blueprint / Timeline / audit / registry / baseline / docs / manifests | 某年某日某生产者“当时这么说”的历史声明，只读展示 | 不是 was，不能进 derive，不能作为新资格/豁免；不会自动升级 |

规则：控制开关只管 **authority routing**；evidence ledger 管 **was**；旧 claim 只管 **display**。三者任一混用都按越权/fail-closed 处理。

## 2. 唯一真源切换开关/状态（[P] 提案，guard 已实现校验）

### 2.1 控制日志形状 `nf-on10-migration-control/1`

每行一条 canonical JSON（`nf-canonical/1`：UTF-8、排序键、紧凑、无浮点），append-only，不重写、不重排、不删除；guard 只读。

```json
{
  "schema": "nf-on10-migration-control/1",
  "seq": 1,
  "prev": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
  "at": "2026-12-25T01:00:00Z",
  "by": "named-owner-or-role",
  "slice": "g06-freshness",
  "kind": "slice.declared",
  "body": {},
  "entry_digest": "sha256:<H('nf-on10:control-entry/1', canon(entry without entry_digest))>"
}
```

- 首项 `prev=GENESIS`（`sha256:` + 64 个 0），其后 `prev` 等于前一项 `entry_digest`；`seq` 从 1 连续递增；任何坏行/非 canonical/未知 kind 立即 fail-closed，不截断坏尾继续。
- `H(domain, bytes) = "sha256:" + hex(SHA256(UTF8(domain) || 0x00 || bytes))`，沿用 ON-04 §2.3 / ON-05 §1.1；`entry_digest` 域为 `nf-on10:control-entry/1`。整条日志摘要可另算 `H("nf-on10:control-log/1", canon({schema, entry_digests:…}))`。
- 顶层字段恰为 `schema, seq, prev, at, by, slice, kind, body, entry_digest`。
- **控制日志不是 evidence ledger，不含状态字段**。guard 递归扫描除 `legacy_claims` 与 `raw_value`（后二者是受控旧 claim 载荷）之外的键，发现 `was/state/outcome/verdict/verdicts/canonical_state/eligibility/eligibility_now/gate_passed/release_eligible/passed/failed/status` 等即 `CONTROL_FORBIDDEN_VERDICT_FIELD`（“新写入只能去 ledger”）。

### 2.2 状态机与事件

每个 slice 从 `legacy_claim` 开始；状态推导不落成可变字段（每次由 guard 从控制日志重放）：

| 事件 kind | 允许前一状态 | 作用 | 关键必需内容 |
|---|---|---|---|
| `slice.declared` | 未声明 | 建立 slice 的 legacy claim 清单，进入 `legacy_claim` | `gate_ref{id,version,digest}`、`ledger_id`、`owner`、非空 `legacy_claims`（每条 frozen claim 字段见 §3） |
| `shadow.enabled` | `legacy_claim` | 启用新 ledger 做 **shadow** 派生；旧源仍仅 claim | `ledger_store`、`authority_digest`、`anchor{seq,head_digest,ledger_digest}`（seq≥1）、`owner`、`enablement_ref`、typed `subject` |
| `window.opened` | `shadow` | 第一方用 canonical 做决定，进入 `cutover_open` 并登记窗口 | 唯一 `window_id`、`owner`、`anchor`、`subject`、`consumers[{id,mode}]`、`evidence[{kind,ref}]`；全局不得已有活动窗口；至少一个 consumer 为 `canonical` |
| `consumer.switched` | `cutover_open` | 清单内某 consumer 从 `native_legacy` → `canonical` | `window_id`、`consumer`、`to:"canonical"` |
| `window.closed` | `cutover_open` | 所有消费者已 canonical-only，窗口关闭，进入 `cutover_closed` | `window_id`、`closed_by`、`anchor`、`evidence`（含 test/code_scan/ci 至少一条）、`legacy_dispositions`（全部旧 claim 降到 F1/F2/permanent） |
| `slice.retired` | `cutover_closed` | 旧权威 F2 归档，进入 `retired` | `owner`、`archive_ref`、`anchor`、`legacy_dispositions`（全部 F2 或 permanently_noncanonical） |

```text
legacy_claim  --shadow.enabled-->  shadow  --window.opened-->  cutover_open
                                                               | consumer.switched (仅 native_legacy → canonical)
                                                               v
                                                         window.closed
                                                               |
                                                               v
                                                        cutover_closed --slice.retired--> retired
```

状态语义与决策权：

| 推导状态 | 决策权（本 slice） | 窗口 | 旧 claim 处置 | canonical 状态是否可用于决策 |
|---|---|---|---|---|
| `legacy_claim` | none，旧源只是 claim | 无 | F0_claim（或永久非 canonical） | 否；当前没有 canonical was |
| `shadow` | shadow_only：可算可看，消费者不依赖 | 无 | F0_claim（继续只读并列显示） | 否；只作展示/演练 |
| `cutover_open` | canonical_ledger，canonical 唯一决定依据 | 有，且全局至多一个 | F1/F2（随切换降级） | 是；但 UNKNOWN/CONFLICT/STALE/FAIL 都阻断，无 fallback |
| `cutover_closed` | canonical_ledger | 已关闭 | F1/F2 | 是；历史关闭证据保留 |
| `retired` | canonical_ledger（旧权威 F2 只读归档） | 已关闭 | F2_archived_readonly 或 permanently_noncanonical | 是；不得回退 legacy |

补充：

- **不改写历史**：所有状态变化只能是追加新事件；无 “回切 legacy” 事件；`consumer.switched` 只接受 `to:"canonical"`，出现 `to:"native_legacy"` 记 `CONSUMER_REVERT_FORBIDDEN`（D1）。
- **authority/definition 不得在迁移中偷换**：`shadow.enabled` 钉住 `authority_digest` 与完整 `gate_ref`（含 definition_digest）；后续事件若 authority digest 变化或声明 gate_ref 不同于 store 中的 active definition，记 `AUTHORITY_CHANGED_DURING_MIGRATION` / `GATE_REF_MISMATCH`（D10）；改谓词必须另行发新 gate version + digest，新观察/新裁决，不借窗口生效。
- **窗口前必须 shadow**：直接 `legacy_claim → window.opened`、或未启用 ledger 就 shadow，都 `TRANSITION_INVALID` / `EVENT_FIELD_INVALID`。
- **一个切片一个闭环，一次一片**：全局任何时刻至多一个活动窗口；已有活动窗口时再开第二个 → `MULTIPLE_ACTIVE_WINDOWS`，第二个不生效；未关闭上一片不得关闭完成/开下一片。

### 2.3 当前仓库状态

默认（不传 `--control`）：guard 不假定任何迁移切换已获批准，报告 `legacy_claim_only`；`slices={}`、`active_windows=[]`、`migration_complete=false`。控制日志的采纳本身需要 owner 具名决定（ON-09 §10 的 D-01…D-08 尚未裁决）；报告不替 owner 决定，本次也没有在仓库创建生产控制日志。

## 3. 哪些旧状态字段冻结为只读 claim

下表与 `scripts/on10_migration_guard.py::FROZEN_CLAIM_REGISTRY` 一致，是 ON-09 §4–§5 的可执行投影（**分类显示，不是新真源**）。全部字段固定 `read_only=true`、`producer_reported=true`、`never_was=true`、`canonical_state` 另列（未查到时为 `UNKNOWN`），不得改写为 was。

| # | 旧载体 | 冻结为 claim 的字段 / 指针 | claim_type | 建议 disposition | 为什么不是 was |
|---|---|---|---|---|---|
| 1 | `app/results/GATES.json` | `results[].status`、`dimensions[].status`、`head`、`self_audit`、`open_items` | producer_self_report | F0_claim | 旧 head 上生产者自报；无 definition_digest / evidence_set_digest / adjudicator / 复算；38 PASS 只是 claim |
| 2 | `app/results/SELF_AUDIT.json` | `summary`、`dimensions[].status`、`head`、`open_items` | producer_self_report | F0_claim | covered/open/gap 是自评汇总，不是 gate 裁决 |
| 3 | `app/gates/gates.json`（及 `dimensions.json`） | QA0–QA8 的 40 条 check 定义（含 QA0 `q0-schema-json` 同名两条不同 rule） | definition_candidate | F0_claim | 定义候选不是 canonical Gate；族/蓝本 G-xx 工单不是 gate id |
| 4 | `protocol/verification_report.json` | `summary`、`items[].status`、`declared`、`built_for_date` | producer_self_report | F0_claim | 32 条样本报告不是 57 道全量；无当前 head 绑定 |
| 5 | `protocol/conformance_report.json` | `verdict`、`passed`、`total`、`contracts[].ok` | producer_self_report | F0_claim | 另一 suite 的旧观察；不能与 QA/verify 互换或合并 |
| 6 | `results/app/WINDOWS_IADE_AUDIT-2026-12-21/risk.json` | `items[].status`（fixed / accepted / open）、`head` | governance_disposition | F0_claim | 治理处置：accepted 不是豁免，fixed 不是 PASS |
| 7 | 三份蓝图 + `THREE_BLUEPRINT_CHECKLIST-2026-12-24.md` | `implemented / partial / missing`、G-06 工单、计数 | narrative_snapshot | permanently_noncanonical | 带日期的叙述/核验 claim；永不成为 canonical 对象或 verdict |
| 8 | DSH Timeline `tree-89b8fc11482685fa` / task status | `task.status = done` 等协调词 | coordination_claim | permanently_noncanonical | 仓内无可核 schema/对象导出；`subject_relation` 记 unknown，不编造；done 不改写仓库对象状态 |
| 9 | `audit/`（历史 0.3.6 审计） | report score `100.0`、`partial`、32 条 not-run | producer_self_report | permanently_noncanonical | 旧冻结范围的历史快照；不是当前 IADE 的 was |
| 10 | `desktop/src/core/registry.json`（及 02 登记投影） | modules / mount_points / subscriptions / protocols 的在册、mounted、active 等 | projection | F0_claim | 登记投影；挂载/active 不是 canonical Unit lifecycle 或 PASS |
| 11 | `results/app/WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json` | `metrics.*`、`targets.*`、`head` | projection | F0_claim | 棘轮基线快照；迁移不得改数字/阈值，`--check ok` 不是质量 was |
| 12 | README / app/windows README / VERSION-MATRIX / CHANGELOG / 蓝图内数字 | 计数、版本面、指标 | projection | permanently_noncanonical | 带口径/日期的展示数字；版本多轴不能相加成一个 release 状态 |
| 13 | `RC_MANIFEST-2026-12-07.json` / `RELEASE_GATE-2026-12-07.json` / `RELEASE_ARTIFACTS-2026-12-21.json` | ok / status / artifacts / manifest ids | producer_self_report | F0_claim | 候选清单与旧门观察；没有具名 release owner + policy 就没有 canonical Release |

补充的 claim 字段（控制日志里的 `legacy_claims[]`）：`legacy_id`、`source{path,pointer}`、`raw_value`（原始载荷，可含旧 status 键）、`legacy_head`、`captured_at`、`producer_reported`、`read_only`、`disposition`、`subject_relation`（matches / differs / unknown）、`owner`、可选 `raw_sha256`（实际存储字节 raw SHA-256，不是重排后的 canonical JSON 摘要）。guard 校验：

- `producer_reported` / `read_only` 必须为 true，`claim_type` / `disposition` / `subject_relation` 必须在闭集；`raw_sha256` 若来源存在则必须等于当前实际字节；字节变了只记录 finding `LEGACY_CLAIM_DRIFTED`（旧快照另记，不把 claim 升级，也不回写旧文件）。
- `was` 为真、`canonical_state` 非 `UNKNOWN/NOT_EVALUATED`、或携带 `outcome/verdict/eligibility/eligibility_now/gate_passed/was_state` → `CLAIM_UPGRADED_TO_WAS` 等违规。
- `was` 只能来自被授权 auditor 按 `gate definition digest + typed subject + evidence_set + 独立复算 + outcome` 追加的 `adjudication.recorded`（ON-03 §6 / ON-04 §6 / ON-09 §4.4）；旧报告字段不满足其中任一项。**timeline done / audit partial / GATES status 永远不会自动升格为 was。**
- 另：guard 静态扫描 GATES/SELF_AUDIT/verify/conformance/risk/baseline/registry 这些 JSON，若出现 `was / canonical_state / adjudication_id(s) / was_adjudication_id / canonical_outcome` 键即 `LEGACY_CONTAINS_CANONICAL_FIELD`，防止把 canonical 字段塞进旧载体造第二个真源。

## 4. 双真源窗口 D1–D10：登记与关闭判据

### 4.1 D1–D10 与 guard 检查对应

| 规则 | 设计/执行 | guard 检查（违规码） |
|---|---|---|
| D1 每个消费者只选一个决定源；切到 canonical 后不回切 legacy | 窗口清单逐 consumer 记录 `canonical` 或 `native_legacy`，二者互斥；切换事件只允许 → canonical | 非二值模式 `CONSUMER_MODE_INVALID`；回切 `CONSUMER_REVERT_FORBIDDEN`；窗口外/未声明 consumer 切换 `CONSUMER_NOT_IN_MANIFEST`；关窗时仍未全部 canonical → `WINDOW_CLOSE_CONSUMERS_NOT_CANONICAL` |
| D2 无 fallback：ledger 缺失/校验失败/无裁决/UNKNOWN/CONFLICT/STALE → 阻断或 withheld | canonical 查询失败只返回阻断状态，不读旧 claim；控制事件不允许声明 fallback | consumer 上 `fallback/fallback_to/legacy_fallback/fallback_legacy` 为真 → `FALLBACK_DECLARED`；ledger 无法读取/校验 → `LEDGER_STORE_INVALID`/`LEDGER_INVALID`，slice 不进入更高级状态；UNKNOWN/CONFLICT/STALE 的 canonical 不产生 `canonical_pass` |
| D3 不合并：不得 OR/max/取最新/平均两种模态 | consumer 模式只允许二选一；state 只来自 ledger 派生，不读 legacy 算 state | consumer 上 `merge/combine/vote/legacy_weight/take_latest/source_priority/or` 为真 → `SOURCE_MERGE_DECLARED`；非 canonical/native_legacy 模式非法；legacy 与 canonical 不一致只记 finding，不投票 |
| D4 legacy 显示必须带来源/原值/claim_type/legacy_head/日期/producer_reported/read_only/subject_relation/canonical_state 另列 | 每条 claim 记录字段齐全；输出 `legacy_claims[]` 原值 + 单独 canonical 状态；不出现混合总分 | claim 字段缺失/非法 `CLAIM_FIELD_INVALID`；输出 `legacy_claims[]` 同时含 `raw_value` 与另列 `canonical_state` 不混合 |
| D5 canonical 是已切决定的唯一依据；不一致记 legacy finding，不是 ledger CONFLICT | 输出 finding `LEGACY_CANONICAL_DIVERGENCE`；canonical FAIL/UNKNOWN 时决定 blocked；canonical PASS 仅此谓词 PASS | `_finalize` 记录 divergence finding + 各自值；state 只来自 `derive_payload(store, subject)` |
| D6 每个 canonical 结果必须带 basis（gate_ref、typed subject、ledger_id、prefix seq/digest、evidence_set_digest、adjudication_ids、reason_code） | 输出 `basis` + `view_digest`；缺项 fail-closed | `CANONICAL_BASIS_MISSING`（并检查 eligibility 与 state 一致） |
| D7 subject 按定义重算；旧主体裁决只给 STALE/UNKNOWN，新主体要新 run/新裁决 | guard 可用 `--subject-file` 提供刚捕获的 typed SubjectRef；真实 git root 会只读重捕获 g06 subject；否则无法证明 current → blocked | 输出 `subject_matches_declared=false`、canonical state `STALE`/`UNKNOWN`，slice decision `blocked`；重捕获不可用记 `SUBJECT_RECAPTURE_UNAVAILABLE` |
| D8 窗口有具名开始/结束记录，至多一个活动窗口；上一片未关不开下一片 | 控制日志 `window.opened` / `window.closed` 带 owner/closed_by、anchor、evidence；guard 维护全局活动窗口集合 | `MULTIPLE_ACTIVE_WINDOWS`、`WINDOW_ID_REUSED`、`WINDOW_ID_MISMATCH`、`WINDOW_CLOSE_OWNER_MISSING`、`WINDOW_CLOSE_EVIDENCE_MISSING` |
| D9 窗口期不得新产 decision-grade 的 legacy 状态；旧生成器仅供显示并标 claim | 旧 JSON 扫描 + 新写入控制日志不允许状态字段；旧输出继续只是 claim | `LEGACY_CONTAINS_CANONICAL_FIELD`、`CONTROL_FORBIDDEN_VERDICT_FIELD`、`CLAIM_UPGRADED_TO_WAS` |
| D10 迁移期不改 gate 语义；定义/阈值/口径变更走新 gate version + digest | `shadow.enabled` 钉住 authority_digest + gate_ref；后续事件必须匹配 store 的 active definition；不允许原地换 | `AUTHORITY_CHANGED_DURING_MIGRATION`、`GATE_REF_MISMATCH`、`AUTHORITY_DIGEST_MISMATCH`、`ACTIVE_DEFINITION_AMBIGUOUS` |

### 4.2 窗口登记（opened）判据——guard 强制

1. slice 必须在 `shadow`（之前已 declared 且 shadow.enabled 校验通过）。
2. 全局不得存在另一个活动窗口（D8）；`window_id` 全局唯一。
3. body 必须有 `owner`、`anchor`（seq/head_digest/ledger_digest 必须匹配账本当前前缀的不可变前缀）、`subject`（typed SubjectRef）、非空 `evidence`（每项 `{kind,ref}`）、`consumers` 非空。
4. `consumers` 每个 `{id, mode∈{canonical,native_legacy}}`，id 不重复；至少一个 consumer 是 `canonical`（窗口始于 canonical 第一次被用于决定）。
5. 不得声明 fallback / merge 字段（D2/D3）；`authority_digest` 必须等于 shadow 启用时的值（D10）；ledger store 校验通过，anchor 为账本前缀的不可变前缀。
6. 任一条件不满足：记录 violation，事件不生效（state 不进入 cutover_open，无窗口）。

### 4.3 窗口关闭（closed）判据——guard 强制

1. 当前必须是 `cutover_open`，`window_id` 匹配。
2. 清单上**所有** consumer 已 `canonical`（D1）；否则 `WINDOW_CLOSE_CONSUMERS_NOT_CANONICAL`，窗口不能关。
3. `closed_by` 具名；`evidence` 非空且至少一条 `kind ∈ {test, code_scan, ci}` 证明（D1/D8）。guard 只校验记录齐全，真实代码扫描/测试覆盖仍由 P2 审计执行并在 evidence 引用。
4. `legacy_dispositions` 覆盖本 slice 声明的每个 `legacy_id`，且值 ∈ {`F1_not_decision_input`, `F2_archived_readonly`, `permanently_noncanonical`}；仍为 F0 或缺失 → `WINDOW_CLOSE_LEGACY_DISPOSITION_MISSING`；未知 legacy_id → `LEGACY_DISPOSITION_UNKNOWN`。
5. ledger store 校验 + anchor 前缀校验通过；用窗口登记的 `subject` 重新派生 canonical，state 必须是可裁定的确定状态之一（PASS/FAIL/WARN/ERROR）；UNKNOWN / CONFLICT / STALE → `WINDOW_CLOSE_CANONICAL_NOT_DECIDABLE`，不能关窗。失败（FAIL）是可裁定结果，可以关窗但决定仍 blocked（不造假绿）。
6. 关闭只把窗口标记 closed、slice 置 `cutover_closed`；之后 `slice.retired` 才能把旧权威降为 F2（必须全部 `F2_archived_readonly` 或 `permanently_noncanonical`，否则 `RETIRE_REQUIRES_F2`；未关窗就 retire → `RETIRE_REQUIRES_CLOSED_WINDOW`）。

### 4.4 冲突与 fail-closed 记录

guard 发现任一违规/冲突就 **exit 2**、`guard_ok=false`、顶层 `decision="fail_closed"`；不会从 legacy claim 回退出一条绿路。输出中分别记录：

- `violations[]`：结构/状态机/窗口/claim/新写入越权（例如 `CONTROL_CHAIN_INVALID`、`MULTIPLE_ACTIVE_WINDOWS`、`CLAIM_UPGRADED_TO_WAS`）。
- `conflicts[]`：canonical 派生得到 `CONFLICT`（如证据字节被改 → `EVIDENCE_INTEGRITY_INVALID`、多 active 定义、互相矛盾的裁决等），包含 `reason_code` 与 `view_digest`。
- `legacy_findings[]`：旧 claim 与 canonical 不一致（`LEGACY_CANONICAL_DIVERGENCE`，旧值只读显示，canonical 为准；若 canonical 非 PASS 则 decision=blocked）；旧 claim 字节漂移/来源不可读/无控制日志等，均不会升格为 was。
- guard 只读；这里所谓“记录”是机器可读 JSON 输出（stdout），由 CI / 审计调用方保存为证据。guard 自己不落盘、不写 ledger、不产生 durable “冲突已接受”豁免。

## 5. “新写入只能去 ledger”的可验证规则

1. **gate 状态只能 derive**：guard 的任何 canonical 状态都只来自 `on06_slice.derive_payload(store, subject)`（读 pinned authority/ledger/blobs 后按 ON-04/ON-06 规则重算），不读 GATES/SELF_AUDIT 等旧文件来产生 state。guard 自身不写任何状态。
2. **控制日志只记切换**：禁止 verdict/state 字段（见 §2.1）；事件里没有 `gate.passed` / `state.set` 一类事件；只有 `evidence.recorded / run.closed / adjudication.recorded / release.decided` 留在既有 ON-06 ledger 中。
3. **旧 claim 字段强制只读**：`read_only=true`、`producer_reported=true`、`disposition` 是 F0/F1/F2/permanent 之一；任何 `was` 或 canonical 状态写入即违规。
4. **旧载体不可夹带 canonical 字段**：静态扫描 7 份旧 JSON 的禁止键；guard 不写它们。
5. **迁移期旧生成器可继续跑但只作 display**：guard 不阻止原生 GATES/SELF_AUDIT 生成器继续工作（F0 语义冻结不要求 CI 停摆），但它们的输出一律被归为 claim，不能作为新 slice 的决定输入。对当前仓的 guard 默认运行不读取 `.nf-logs` 原型 store 来冒充生产 canonical。

## 6. 实际可执行检查与验证证据

### 6.1 命令

```powershell
# 当前仓：无 control log → legacy only；guard_ok=true 仅表示没有违反不变量
python scripts/on10_migration_guard.py --root D:/NinFenz --json

# 有迁移控制日志时（P1/P2 实施后才应存在）：只读校验状态机 + 重算 canonical
python scripts/on10_migration_guard.py --root D:/NinFenz --control <control.jsonl> --subject-file <current-SubjectRef.json> --json

# 新测试（本次实测 19 passed）
python -m pytest app/tests/test_windows_on10_migration_guard.py -q

# 与 ON-06 回归一起（本次实测 35 passed in 22.74s）
python -m pytest app/tests/test_windows_on06_slice.py app/tests/test_windows_on10_migration_guard.py -q
```

退出码：`0` = 没有 guard violation 且没有 canonical CONFLICT（**不等于**质量通过/可发布/migration complete；slice 可能仍是 FAIL 或 blocked）；`2` = 有 violation 或 canonical CONFLICT（fail-closed）；`1` = guard 内部异常（也输出 `guard_ok=false`）。输出字段：`schema`, `read_only`, `guard_ok`, `decision`, `authority`, `canonical_authority_present`, `active_windows`, `migration_complete`, `slices`（mode、decision_authority、decision、window、canonical basis/view_digest、legacy_claims 分列）、`frozen_claim_registry`, `legacy_findings`, `violations`, `conflicts`, `control`。

### 6.2 当前仓默认运行（只读实测）

```text
exit=0
guard_ok=True  decision=no_canonical_authority  authority=legacy_claim_only
canonical_authority_present=False  migration_complete=False
violations=[]  conflicts=[]  registry=13
findings=['NO_CONTROL_RECORD']
```

读法：guard 没有发现违规；但 **没有 canonical authority、没有 was、窗口未开、迁移未完成**。旧 GATES/SELF_AUDIT 被并行会话改动不影响本判断（默认不把它当 was）。

### 6.3 测试正反例（19 条，全部在 tmp_path 隔离）

| 类别 | 测试（函数名略去 test_ 前缀） | 断言要点 |
|---|---|---|
| 默认/登记 | `default_no_control_is_legacy_claim_only` | 无 control → legacy_claim_only、无 canonical 权威、migration_complete false、13 条 registry 全 read_only/producer_reported/never_was |
| 旧口径 | `registry_freezes_timeline_done_audit_partial_and_gates_status` | Timeline done = coordination_claim、audit partial = producer_self_report、GATES status = producer_self_report，全部 never_was |
| 正例 | `positive_full_lifecycle_passes_and_is_read_only` | declared→shadow→open→switch→close→retired 全通过；canonical PASS、basis 齐全；guard 前后 tmp 整树哈希相同（不改任何文件） |
| claim 越权 | `claim_upgrade_to_was_is_rejected` | claim 带 `was:true` 或 `canonical_state:"PASS"` → `CLAIM_UPGRADED_TO_WAS`，guard_ok false，decision fail_closed |
| claim 只读 | `claim_requires_read_only_producer_report_and_no_verdict_fields` | read_only false / producer_reported false / verdict 字段 → 对应违规 |
| 旧 JSON | `legacy_json_with_canonical_field_is_detected` | GATES 里出现 `was:true` → `LEGACY_CONTAINS_CANONICAL_FIELD` |
| 状态机 | `window_requires_shadow_and_shadow_requires_ledger` | 未 shadow 就开窗 → `TRANSITION_INVALID`；缺 ledger_store 的 shadow → `EVENT_FIELD_INVALID`，state 不前进 |
| 关窗 | `window_close_requires_all_consumers_canonical` | 还有 native_legacy consumer → `WINDOW_CLOSE_CONSUMERS_NOT_CANONICAL`，窗口仍 open |
| 切换 | `consumer_switch_is_monotonic_and_only_manifest_consumers` | 回切 → `CONSUMER_REVERT_FORBIDDEN`；清单外 consumer → `CONSUMER_NOT_IN_MANIFEST`；ci 仍 canonical |
| D2/D3 | `consumer_fallback_or_merge_declarations_are_rejected` | fallback/merge 声明 → `FALLBACK_DECLARED` / `SOURCE_MERGE_DECLARED`，窗口不开 |
| 关窗证据 | `close_requires_proof_owner_and_legacy_downgrade` | 无 closed_by/证据/F0 残留 → 三个对应违规，仍是 cutover_open |
| D8 | `multiple_active_windows_are_rejected` | 两个 slice 同时开窗 → `MULTIPLE_ACTIVE_WINDOWS`；只有第一个窗口生效 |
| F1/F2 | `retire_requires_closed_window_and_f2` | 未关窗 retire → `RETIRE_REQUIRES_CLOSED_WINDOW`；关窗后 F1 retire → `RETIRE_REQUIRES_F2`，仍 cutover_closed |
| 旧绿不翻盘 | `canonical_fail_blocks_and_legacy_pass_is_finding_not_was` | fail store：canonical FAIL/blocked；legacy PASS 只出现在 divergence finding，decision=blocked，不改成 PASS；迁移可 retired 但质量 blocked |
| D7 | `subject_drift_blocks_with_stale_not_old_pass` | 换 current subject → STALE/stale、blocked，旧 subject 的 PASS 不给当前用 |
| 冲突 | `tampered_evidence_blob_conflict_blocks_without_legacy_fallback` | 篡改 evidence blob → `CONFLICT(EVIDENCE_INTEGRITY_INVALID)`、guard_ok false、exit 类 fail_closed、legacy PASS 不 fallback |
| 日志完整性 | `control_log_tamper_fails_closed` | 改控制日志一字节 → `CONTROL_CHAIN_INVALID`，slices 不信任，fail_closed |
| 新写入限制 | `control_log_cannot_carry_verdict_fields` | window.opened body 带 `state:"PASS"` → `CONTROL_FORBIDDEN_VERDICT_FIELD`，窗口不开 |
| CLI | `cli_exit_codes_and_json` | 子进程默认 exit 0 + JSON；篡改 control → exit 2 + guard_ok false |

另：guard 的 `--subject-file` 缺失时，若 root 是可读 git root，会用 ON-06 `capture_root_inputs` 只读重捕获当前 `g06-freshness-input/1`；捕获失败只给 blocked（`SUBJECT_RECAPTURE_UNAVAILABLE`），不会默认通过。

## 7. 本次做了什么 / 遗留什么 / 设计偏差

### 做了

- 新增 `scripts/on10_migration_guard.py`（57 KB 左右；只读 CLI + 控制日志 hash-chain/state-machine 校验 + claim 冻结校验 + 旧 JSON 越权字段扫描 + ON-06 store 只读载入/校验/派生 + D1–D10 检查 + 冲突/发现汇总）。
- 新增 `app/tests/test_windows_on10_migration_guard.py`（19 条正反例；只写 pytest 临时目录；不写生产）。
- 新增本报告。未修改任何生产 schema / GATES / SELF_AUDIT / gates.json / baseline / verify.sh / thresholds / runner。
- 只读实测：默认 guard（exit 0，legacy_claim_only，无 canonical 权威）、新测试 19 passed（2.26s）、ON-06+ON-10 回归 35 passed（22.74s）。未跑 MSBuild（无 C# 改动）；未跑全量 pytest / verify.sh / run_gates.py。

### 遗留

- **控制日志 schema 未获 owner 批准**：`nf-on10-migration-control/1` 是 ON-10 提案，ON-09 §10 的 ledger 作用域/写入者/auditor/owner/gate 命名/外部锚定/消费者清单等 D-01…D-08 仍待裁；在此之前不能创建生产 control log 或声明任何 slice 已切换。
- **当前只适配 ON-06 G-06 切片 store**（`ldg:on06-g06` / `g06-freshness-input/1` / authority schema 等沿用 ON-06 slice-local 形态）：非该 ledger 的声明会 `LEDGER_ADAPTER_UNAVAILABLE` fail-closed；P3 其它 slice 需要各自的只读适配器/定义摘要验证，guard 未假装通用。
- **未实现真实 P2 消费者切换**：guard 只校验控制清单/模式/D1–D10 结构，不能代替对 CI/脚本/发布路径的代码检索与实际测试；close 的 `evidence` 引用是登记，真实 proof 由 P2 审计补。
- **无外部 anchor/witness**：hash chain 只检测相对已记 anchor 的改/截断；控制日志和 ledger 的整链重写仍不可由本地哈希防住（ON-04 §11.10 未决）。
- **guard 不落盘冲突记录**：只输出 JSON 到 stdout；调用方若需入档/入账，须自行把该输出作为 evidence 保存（不应让 guard 写证据账本）。
- **未改/未检查 DSH Timeline 与旧蓝图文本**：仓内无 Timeline schema/导出；报告与 guard 只将其列为 coordination_claim / permanently_noncanonical，没有编造对象。
- **ON-06 GUI 真窗验收遗留**（ON-08 已列）与本任务无关但仍存在；guard 的 `subject_matches_declared` 依赖 fresh capture 或 `--subject-file`，未实现通用 `git-worktree/1` 捕获。

### 设计偏差 / 解释选择

1. ON-09 只规定迁移规则，没有规定机读控制日志；ON-10 新增 `nf-on10-migration-control/1` 作为**迁移开关记录**（[P]），不是 ON-04 的 evidence ledger，也不改其 schema。它只回答 authority routing，不存 verdict；这样把“唯一真源切换”从 GATES/claim 中拿出去，避免再造第二真源。
2. 关闭判据在 ON-09 §6.4 基础上收紧为可执行规则：关窗要求 canonical state 是可裁定态（UNKNOWN/CONFLICT/STALE 不能关）、至少一条 test/code_scan/ci proof、全部旧 claim 降到 F1/F2/permanent；retire 要求全部 F2/permanent。FAIL 允许关窗/retire 但决定仍 blocked（迁移完成 ≠ 质量通过）。
3. guard 的退出码 0 只代表不变量通过，不代表可发布；顶层 `decision` 单列 `no_canonical_authority / blocked / fail_closed / canonical_pass_only`，防止把 `guard_ok=true` 当成绿灯。
4. 为可执行性，guard 的 claim 分类使用 ON-09 的 producer_self_report / coordination_claim / governance_disposition / narrative_snapshot / projection / definition_candidate 词表；旧审计与 GATES 等都只读显示，`never_was=true` 是分类常量，不是对其历史价值的否认。

## 8. 文件与复跑

- 报告：[NF_ONTOLOGY_ON10_MIGRATION_GUARD-2026-12-24.md](D:/NinFenz/results/app/WINDOWS_IADE_AUDIT-2026-12-21/NF_ONTOLOGY_ON10_MIGRATION_GUARD-2026-12-24.md)
- 只读 guard：[scripts/on10_migration_guard.py](D:/NinFenz/scripts/on10_migration_guard.py)
- 测试：[app/tests/test_windows_on10_migration_guard.py](D:/NinFenz/app/tests/test_windows_on10_migration_guard.py)

本任务结束时 `git status --short` 除并行会话既有 `M app/results/GATES.json` / `M app/results/SELF_AUDIT.json` 外，只多出上述新增未跟踪文件；未 commit / 未 reset。
