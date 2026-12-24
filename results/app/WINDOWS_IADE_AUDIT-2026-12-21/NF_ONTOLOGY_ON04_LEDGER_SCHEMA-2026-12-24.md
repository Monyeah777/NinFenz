# NF 本体 · ON-04 Evidence ledger schema：append-only 与唯一 gate 状态推导（草案）

> 性质：**设计提案，不是已批准 schema、不是新真源、不是实施**。不改生产代码/schema、GATES、baseline、tests list；不 commit、不 reset。本文是唯一落盘件。
> 文件名日期 2026-12-24；实际读取/落盘 2026-12-25 00:20–00:34 +08:00。Timeline：tree=tree-89b8fc11482685fa；task=onto-ledger-schema（来自 lead 指派；仓库内无此 tree/task 的 schema 或对象，只当协作引用）。仓库 D:/NinFenz；快照 HEAD 86d6532f240d0021e1f677f535b9923155b07ed6。工作区已有并行会话改动（GATES/SELF_AUDIT 及大量 Windows XAML 等）；非本任务产生。
> 图例：[E]＝仓内文件/字段/本次只读实测；[P]＝本报告提议（尚未存在，不是已批准 schema）；[?]＝未决，须 owner/作者裁决。除引用既有字段外，所有 schema 名、事件名、字段名、状态词、公式都是提案语义；不代表当前实现。

## 0. 先给结论

1. 本报告提出一份**尚未存在**的账本草案 <code>nf-evidence-ledger/1</code> [P]。它不是现有 <code>nf-ai-ledger/1</code> 的改名：后者只是 AI 运行史料专用的 append-only 链，有可借鉴的 seq/prev/entry_digest 与幂等模式，但没有 ontology 的 gate 裁决、证据撤回、状态推导或权限模型 [E]。
2. **账本只存记录，不存“当前状态”。** 账本事件记录证据字节、run 终态、审计裁决（was）、撤回和发布决定；<code>PASS / FAIL / WARN / ERROR / UNKNOWN / STALE / CONFLICT</code> 是对“账本前缀 + 钉住的 gate 定义 + 查询主体”按固定算法算出的**派生观察**。把状态写成可改写字段或单独事件，会再造一个真源。
3. 审计裁决只记录 <code>outcome ∈ {pass, fail, warn, error}</code>；<code>UNKNOWN</code> 是没有足够可用依据，<code>STALE</code> 是只有旧主体的裁决，<code>CONFLICT</code> 是依据互相冲突或完整性失败。后三者**绝不默认通过**。
4. seq 是唯一逻辑顺序；wall clock、文件名、数组位置（除作为 legacy 定位）、UI 文案、Timeline 都不得决定“最新”。同一条目 <code>(gate定义摘要, subject, evidence_set)</code> 的多个有效裁决必须同结果；不同结果只能 <code>CONFLICT</code>，不能挑“最后一个”。
5. 旧 GATES、旧 SELF_AUDIT、verification report 里的 status/summary 是**生产者自报**的字节，不是 was。旧 timeline/task 文字是协作声明。它们只能只读显示为 legacy claim；不得自动灌入账本成为裁决，也不得修改旧文件。
6. 哈希链本身只提供“相对已知链头未被改动”的证据；“整条重写/截断/分叉”必须靠外部见证或把 checkpoint 钉入不可变位置才能发现 [E 同类边界见 transparency_log.py；P 本报告沿用]。不能把它宣传成不可抵赖。

## 1. 现有可证的相邻实现与缺口 [E]

这些实现证明仓库有“追加/链条/复核”的习惯做法，但都不是本草案要定义的本体账本：

| 载体 | 已有机制（实测） | 可借鉴 | 不能直接当本体账本的原因 |
|---|---|---|---|
| <code>app/core/src/ai_provenance.rs</code> 的 <code>nf-ai-ledger/1</code> | <code>entries[{seq,prev_digest,record_digest,record,entry_digest}]</code>；首项 prev 为 64 个 0；<code>record_digest=sha256(canonical(record 去掉 record_digest/id))</code>；<code>entry_digest=sha256(canonical(entry 去掉 entry_digest))</code>；<code>ledger_digest=sha256(canonical({schema,entries}))</code>；<code>head_digest</code>=末项 entry_digest | seq + prev + 内容摘要 + 逐项复核 + 幂等 receipt | 仅 AI provenance；记录类型固定（subject/provider/usage/…），无 gate 裁决；把 <code>count/head_digest/ledger_digest</code> 与 entries 放同一 JSON 并整件重写；无签名，源码头明说“sha256 链不加签，不防能重算全链并同步改 id/摘要的恶意者”。它也不是 ontology 六类实例。 |
| 同上的 append / verify | append 先校验来源；同来源同内容返回 <code>already=true, added=false</code> 且不增 seq；同来源异内容 <code>NF-AIL-013</code> 拒绝；<code>ai-ledger-verify</code> 复算 record/entry 链、seq、count、head、ledger_digest，返回 ok/issues | 幂等、同 id 异内容拒绝、复核输出 | 幂等键是“source kind+id”，不是通用 intent key；复核只是报告，不是授权/状态程序；文件是原子重写而非物理追加 [E 源码 atomic_write_json + load_ledger_valid]。 |
| <code>desktop/src/core/transparency_log.py</code>、<code>protocol/generated/receipt_chain.json</code> | chain[i]=H(prev，leaf[i])，带域分隔前缀；<code>boundary</code> 明写 append-only 顺序与防删改可证、不可抵赖不提供（需第三方见证/远程日志） | 域分隔、链头比较、诚实边界 | 派生自 66 条 RECEIPTS 的展示链；不承载裁决/主体/证据选择。 |
| <code>desktop/src/core/job_ledger.py</code> 的 <code>nf-job-ledger/1</code> | 同一 chain 里 append created/transition/receipt；event 带 seq/prev/digest；同时在同一对象里维护可变的 jobs 状态与总 digest | prev 链、重放 | 状态与日志在同一可重写对象里；不是 canonical Run；终止后拒绝追加；没有 gate 语义。 |
| <code>app/results/GATES.json</code>、<code>SELF_AUDIT.json</code>、<code>protocol/verification_report.json</code>、<code>protocol/conformance_report.json</code> | 当前 GATES/SELF_AUDIT 的 head 均 <code>a1194815b5fc54be1f2263ff501521cf1396e07b</code>；GATES 9 族/40 条结果=38 PASS+2 FAIL；SELF_AUDIT summary covered=15/open=3；这些文件内 status/summary 是生成器写入的自报值 | 可冻结为 evidence 字节；可被人工审计后作为裁决的输入 | 不是 was；没有 definition_digest、evidence_set_digest、adjudicator、复算程序；GATES 头与本快照 HEAD（86d6532…）不同 → 对当前 HEAD 不构成当前结果。 |
| <code>app/schema</code> 检索 | 文件名含 ledger 的有 <code>nf-ai-ledger*.schema.json</code>、<code>nf-claim-ledger.schema.json</code> 等；未找到 <code>nf-evidence-ledger</code> 文件 | — | 本草案的 schema 名/字段/公式没有任何既有 schema 依据，全部 [P]。 |

其他实测：<code>app/gates/gates.json</code> 9 个 gate 族、40 条 checks，其中 QA0 内 <code>q0-schema-json</code> 出现 2 次且规则不同（<code>glob app/schema/*.schema.json min 13</code> 与 <code>glob app/schema/*.json min 15</code>）。所以 QA 的 check id 不是 stable_name，legacy 显示也不能按 check 名去重。GATES/SELF_AUDIT 的 head 与 ON-01..03 引用的快照不同，说明它们会随并行会话变化；本报告只用 00:29:55 的只读快照。

## 2. 账本模型与入口信封

### 2.1 范围与账本身份

- 一个 **authority domain（权威域）** 对应一条 canonical ledger。首版取单写序列：同一账本内所有竞争同一 <code>(gate, subject, evidence_set)</code> 的裁决必须在同一条账本里，才能有唯一顺序与唯一 candidate 集。多个账本的跨域合并规则未定 [? §10]；首版对跨账本状态只报 <code>UNKNOWN</code>，不拼成一条“事实”。
- <code>ledger_id</code> 是稳定字符串（[P] 形态 <code>ldg:&lt;scope&gt;</code>）；不随内容变。作用域词表/是否只设一条全仓账本由作者裁决 [?]。
- 账本不取代现有文件：可以把它理解为“记录事件的规范序列”，存储可以是不可变分节文件、只追加 JSONL，或由生成器物化的规范序列；不论实现，**已接受条目的规范字节不得改写**。物理存储/持久化策略是 [P] 未定，不是已实现。

### 2.2 条目（entry）信封 [P]

| 字段 | 类型 | 规则 |
|---|---|---|
| <code>schema</code> | string | 常量 <code>"nf-evidence-ledger/1"</code>。 |
| <code>ledger_id</code> | string | 本条所属账本的稳定 id；同账本所有条目一致。 |
| <code>seq</code> | integer | 从 1 开始、逐条 +1、无空洞；是该账本唯一逻辑顺序。 |
| <code>prev</code> | digest | 第一项为 <code>GENESIS</code>（<code>sha256:</code>+64 个 0）；其后等于前一条的 <code>entry_digest</code>。 |
| <code>kind</code> | string | 闭集事件类型，见 §3 [P]；未知 kind → 条目无效，不得忽略后继续。 |
| <code>recorded_at</code> | ISO-8601 字符串 | 入账时间（由 ingress 在追加时写入）；**只作来源信息，不参与排序/选择**。时区规范由实现固定；不得作为“最新”的依据。 |
| <code>writer</code> | object | <code>{role, actor}</code>：role 是 §5 的授权角色，actor 是已认证的调用主体/工具+版本。来自 ingress 上下文，不信任 body 自报的 by。 |
| <code>idempotency_key</code> | string | 本账本内唯一；同一意图重试的幂等键。语义由 kind 定（§3/§8）。 |
| <code>body</code> | object | kind 专属；不另设与 body 重复的“状态”。 |
| <code>entry_digest</code> | digest | 只覆盖该条目的规范内容（不含自己）；公式见 §2.3。 |

### 2.3 规范字节、摘要与公式 [P]

沿用仓库既有 canonical JSON 口径 [E <code>app/docs/CONTRACT.md</code> §2]：UTF-8 无 BOM、键按码点排序、紧凑分隔、无浮点、无 NaN/Infinity、最小转义。记 <code>canon(x)</code> 为上述规范 JSON 的 UTF-8 字节。**新本体字段的摘要统一写成带算法的标签字符串 <code>sha256:&lt;64 位小写 hex&gt;</code>**；不截断。旧字段的裸 64hex 只在适配边界接收并标注，见 ON-05 §5。

定义域分隔哈希：

~~~text
H(domain, bytes) = "sha256:" + lowercase_hex(SHA256( UTF8(domain) || 0x00 || bytes ))
GENESIS          = "sha256:" + 64 个 "0"

entry_digest     = H("nf-evidence-ledger/1:entry", canon(entry 去掉 entry_digest))
prev(seq=1)      = GENESIS
prev(seq>1)      = entry[seq-1].entry_digest

intent_digest    = H("nf-evidence-ledger/1:intent", canon({schema, ledger_id, kind, writer, idempotency_key, body}))
ledger_digest(N) = H("nf-evidence-ledger/1:log", canon({ledger_id, entry_digests:[entry_1.entry_digest ... entry_N.entry_digest]}))
head_digest(N)   = entry_N.entry_digest
checkpoint(N)    = {schema:"nf-evidence-ledger-checkpoint/1", ledger_id, seq:N, head_digest, ledger_digest}
~~~

- 域分隔标签与公式是 [P]，尚未冻结；实施前须用 golden 向量固定。不能把已有 <code>nf-ai-ledger/1</code> 条目直接当 <code>nf-evidence-ledger/1</code> 条目：两者的 schema、字段与摘要公式不同。
- <code>checkpoint</code> 与 <code>count/head_digest/ledger_digest</code> 是前缀的派生承诺，**不是权威字段**；读取时必须从 entries 复算，不能信任缓存值。可把它钉入 git commit/tag、外部签名或见证服务，才使回滚/截断/分叉可被发现。外部锚定机制当前不存在 [P 未定]，本报告不声称已实现。
- 摘要覆盖 <code>recorded_at</code> 与 <code>writer</code>，所以它们属于接受时的记录；但排序只看 seq。若同一 intent 的两次请求 <code>recorded_at</code> 不同，幂等比较用 <code>intent_digest</code>（不含 recorded_at/seq/prev/entry_digest），相同则返回原条目。

### 2.4 append 的前置条件

追加只接受 <code>expected_seq</code>/<code>expected_head</code> 与当前已验证链头一致（或由唯一 sequencer 原子分配）的请求 [P]；若不一致返回 <code>STALE_HEAD</code> 且不写。调用方必须重新读取，不能盲重试。成功 receipt 至少回传：是否新增、<code>seq</code>、<code>entry_digest</code>、<code>head_digest</code>、<code>ledger_digest</code>、重复时的原条目（<code>already=true, added=false</code>）。首次写入失败/崩溃后是否已提交不明时，先读回按 <code>idempotency_key</code>/<code>intent_digest</code> 判断，绝不盲目再加一条。

## 3. 事件 kind（首版提案闭集）[P]

| kind | 语义（账本中的事实/记录） | 唯一写者角色 | <code>idempotency_key</code> |
|---|---|---|---|
| <code>evidence.recorded</code> | 登记一份不可变证据字节及其 about/来源元数据；不含权威 verdict | 产生该证据的 producer/executor/auditor（本人）；由 ingress 记 writer | <code>evidence:&lt;evidence_id&gt;</code>；每个 evidence_id 最多一次登记 |
| <code>run.closed</code> | 追加一次 canonical Run 的终态记录（ON-02 的 attempt；只是执行事实） | 拥有该 attempt 的 executor | <code>run:&lt;run_id&gt;</code>；每个 attempt 最多一次终态 |
| <code>adjudication.recorded</code> | 审计层写入一条 was 裁决（gate 观察；可复算的 outcome） | 被授权审计该 suite 的注册 auditor 角色（可自动化但须具名） | <code>adj:&lt;adjudication_id&gt;</code> |
| <code>adjudication.revoked</code> | 撤回一条之前裁决的有效性；不改旧条；仅从有效集合剔除 | 原裁决的授权审计角色或治理批准人（具体边界 [?]）；需给证据 | <code>revoke:adj:&lt;target_adjudication_id&gt;</code>；每个目标最多一次有效撤回 |
| <code>evidence.withdrawn</code> | 令证据不再可用于当前/未来裁决（字节与登记保留，不删） | 治理/policy owner，不是产生证据者（防止自撤 FAIL） | <code>withdraw:ev:&lt;evidence_id&gt;</code> |
| <code>release.decided</code> | 具名发布责任人的许可决定记录（released 或 withheld），引用政策与同主体的裁决 | 具名人类 release owner（经授权） | <code>release:&lt;release_digest&gt;</code> |
| <code>release.revoked</code> | 追加撤销某个已记录 release 决定；不改旧记录 | 具名 release owner/治理批准人（边界 [?]） | <code>revoke:release:&lt;target_release_digest&gt;</code> |

**不是事件 kind**：<code>gate.passed</code>、<code>state.set</code>、<code>evidence.validated</code>、<code>unit.updated</code>、<code>timeline.done</code>。Gate 定义/生命周期、unit 定义、契约版本由各自定义层原生流程写；账本只引用（可把定义字节另存 evidence）。状态必须由 §6 推导，不能追加一条“现在 PASS”。

### 3.1 <code>evidence.recorded</code> body

~~~json
{
  "evidence_id": "ev:sha256:<raw-bytes-sha256>",
  "bytes_digest": "sha256:<与 evidence_id 同 hex>",
  "byte_length": 348,
  "media_type": "application/json",
  "captured_at": "2026-12-24T16:00:00Z",
  "producer": {"actor": "example-executor", "tool": "example-tool", "version": "1.0"},
  "about": [{"kind": "git-worktree/1", "digest": "sha256:<subject digest>"}],
  "run_id": "run:<executor>:<attempt_id>",
  "native_refs": [{"kind": "path-or-native-schema", "ref": "..."}],
  "relates_to": [{"relation": "supplements|corrects|supersedes", "evidence_id": "ev:sha256:..."}]
}
~~~

- <code>evidence_id</code> 必须是**确切存储字节**的 SHA-256（raw SHA-256，不再包域分隔；见 ON-05 §3.5）。<code>bytes_digest</code> 必须与它一致；缺字节/缺登记 → 不可用。
- <code>about</code> 至少一项，每项是 ON-05 的 typed SubjectRef；若该证据用于裁决，其 <code>about</code> 必须包含裁决的 subject（按完整 kind+digest 比较）。<code>run_id</code> 可选；有 canonical Run 时必须带；没有不得伪造。
- <code>captured_at</code> 是生产者声明的时间，不是入账时间；<code>recorded_at</code>/seq 才是入账事实。<code>relates_to</code> 只表达补充/更正/取代，不修改被指向证据；证据本体没有“passed/valid”状态。
- 证据元数据更正不能改旧条：新证据（新字节 → 新 ev id）引用旧 id；若只是补充同一主题，用新证据 + 新裁决，不动旧登记。

### 3.2 <code>run.closed</code> body

~~~json
{
  "run_id": "run:<executor>:<attempt_id>",
  "run_digest": "sha256:<canonical run record minus run_digest>",
  "executor": {"name": "run-gates", "version": "…", "digest": "sha256:…"},
  "subject": {"kind": "git-worktree/1", "digest": "sha256:…"},
  "plan_digest": "sha256:…",
  "input_digests": ["sha256:…"],
  "started_at": "…", "ended_at": "…",
  "termination": "completed|failed|cancelled|interrupted",
  "exit_code": 0,
  "native_refs": [{"kind": "nf-run/1", "id": "…", "path": "…"}],
  "evidence_refs": ["ev:sha256:…"],
  "retry_of": "run:<executor>:<prior_attempt_id>"
}
~~~

- 一次尝试一个 <code>run_id</code>；attempt_id 每次新生成、不复用（ON-02/05）。<code>nf-run/1.run_id=plan_digest[:16]</code> 只能进 <code>native_refs</code>，不是本 id。
- <code>termination=completed</code> 只表示执行器按自己的流程跑到终点；测试失败（exit≠0）也可以是 completed，<code>verdict=fail</code> 必须由 §3.3 的裁决记录；不是 gate FAIL。<code>termination=failed</code> 是执行器未完成，不等于 verdict fail。二者都不得写 PASS/FAIL 验收。
- 首版账本只接收终态；started 等可变检查点留在原生 <code>nf-run/1</code> 等文件，不是 canonical 记录。没有持久化尝试的 verify/conformance/audit 现在没有 canonical Run，不能补造 [E/ON-02 R6]。

### 3.3 <code>adjudication.recorded</code> body（was 裁决记录）

~~~json
{
  "adjudication_id": "adj:sha256:<hex>",
  "adjudication_digest": "sha256:<同 hex>",
  "gate_ref": {"id": "gate:<suite>:<stable_name>", "version": 1, "digest": "sha256:<definition_digest>"},
  "subject": {"kind": "git-worktree/1", "digest": "sha256:<subject_digest>"},
  "evidence_set": ["ev:sha256:<hex>", "ev:sha256:<hex>"],
  "evidence_set_digest": "sha256:<H over ordered evidence ids>",
  "procedure": {"evaluator": {"name": "…", "version": "…", "digest": "sha256:…"}, "derivation_ref": "…"},
  "outcome": "pass|fail|warn|error",
  "native_verdict": "PASS|FAIL|…（gate 原生词，保留）",
  "adjudicator": {"role": "auditor", "actor": "<具名角色/工具>"},
  "observed_at": "…",
  "supersedes": ["adj:sha256:<prior>"],
  "derivation": {"algorithm": "…", "version": "…", "note": "…"}
}
~~~

- <code>adjudication_id</code> = <code>adj:sha256:&lt;hex&gt;</code>，hex 等于 <code>H("nf-adjudication/1:record", canon(record 去掉 adjudication_id 与 adjudication_digest))</code> 的 hex [P]；<code>adjudication_digest</code> 是同值的带前缀摘要。它是审计层写的 **was** 记录（Evidence 子型）；账本条目的 <code>entry_digest</code> 是它在账本中的信封摘要，二者不是同一个值。
- <code>gate_ref</code> 必须钉 <code>(id, version, definition_digest)</code> 三者；<code>definition_digest</code> 是单条 gate 定义的规范化摘要（ON-02 Q-03；口径未定 [?]），不是 suite 标签也不是文件哈希。
- <code>evidence_set</code> 是有序、去重的 ev id 列表（重复项非法或按规范拒绝，不做隐式去重）；<code>evidence_set_digest = H("nf-evidence-ledger/1:evidence-set", canon(evidence_set))</code> [P]。证据集保持顺序以区分不同策略/推导。
- <code>procedure</code> 必须与 gate 定义内钉住的 evaluator/decision procedure 一致；<code>outcome</code> 是原生 verdict 经定义映射后的决策类；原生词保留在 <code>native_verdict</code>。无映射、程序非确定或 evaluator 不可用 → 该 gate 不可评/该裁决不成立（见 §6）。
- <code>supersedes</code> 只表达历史关系；**它不会自动压制同 κ 的旧相反结果**。若 <code>evidence_set/definition/subject</code> 都没变而 outcome 不同 → CONFLICT；要消除旧结论必须先有合法的 <code>adjudication.revoked</code>（或找到新证据/新定义新 κ）。
- <code>adjudicator</code> 的具名身份/授权不在本记录里“自证”；入账时由 writer 角色与 authority 配置核对，读时也应能复核 [P；角色登记未定]。

### 3.4 撤回事件

<code>adjudication.revoked</code> body：

~~~json
{
  "target_adjudication_id": "adj:sha256:<hex>",
  "target_adjudication_digest": "sha256:<hex>",
  "reason_code": "PROCEDURE_DEFECT|EVIDENCE_INVALID|AUTHORIZATION|OTHER",
  "reason": "…",
  "evidence_refs": ["ev:sha256:…"],
  "revoked_at": "…"
}
~~~

<code>evidence.withdrawn</code> body：

~~~json
{
  "target_evidence_id": "ev:sha256:<hex>",
  "reason_code": "CAPTURE_INVALID|TAMPERED|WRONG_SUBJECT|OTHER",
  "reason": "…",
  "evidence_refs": ["ev:sha256:…"],
  "withdrawn_at": "…"
}
~~~

两者都是追加，不改旧记录。撤回 adjudication：该 id 从有效裁决集合删除；撤回 evidence：该字节仍可读，但不再进入当前 evidence 选择；凡以它为唯一证据的当前裁决失去依据（不自动变 PASS）。撤回不是“改判”：若重新裁决后结论不同，是新 evidence/新裁决；旧记录保留。许可决定见 <code>release.revoked</code>（§3.5）。

### 3.5 release 事件

<code>release.decided</code> body [P，身份细节见 ON-05 §3.6]：

~~~json
{
  "release_id": "release:<scope>:<version>",
  "release_digest": "sha256:<canonical release record minus release_digest>",
  "decision": "released|withheld",
  "scope": "<scope>",
  "version": "<version face value>",
  "subject": {"kind": "…", "digest": "sha256:…"},
  "artifact_set_digest": "sha256:…",
  "policy_ref": {"id": "…", "version": "…", "digest": "sha256:…"},
  "evidence_refs": ["ev:sha256:…"],
  "adjudication_refs": ["adj:sha256:…"],
  "decided_by": "<具名人类>", "decided_at": "…", "reason": "…",
  "supersedes": "sha256:<prior release digest>"
}
~~~

<code>release.revoked</code> 引用 <code>target_release_digest</code> 并给原因/证据；旧 decision 不改。Release 的“当前是否仍 released”是派生（后续 revoked/superseded/stale），不是写回旧记录。账本只承载决定事件；它**不能**把 FAIL 裁成 PASS；豁免若政策允许，应是 release 记录中具名、有证据的规范行为并保留 FAIL 裁决。

## 4. append-only 规则与信任边界

- **A1 单序列、无空洞**：同一 <code>ledger_id</code> 的 <code>seq</code> 必须为 1..N；缺号、重号、乱序 → 账本无效。
- **A2 链接**：<code>prev</code> 逐条等于前条 <code>entry_digest</code>，首条为 GENESIS；任何字段（含 body/writer/recorded_at/idempotency_key）改一字节，entry_digest 与后续 prev 全断。
- **A3 只追加**：接受后不得修改/删除/插入/重排；更正、撤回、补录都是新条目。管理员/工具/发布者也不例外。
- **A4 幂等**：相同 <code>idempotency_key</code> + 相同 <code>intent_digest</code> → 返回原回执（<code>already=true, added=false</code>），不占新 seq；相同 key + 不同 intent → 拒绝并报冲突，不写；绝不做 last-write-wins。
- **A5 前缀有效性**：读取只接受从头连续通过 seq/prev/digest/结构校验的前缀。遇到损坏条目、缺口、未知 kind、非法 body → 该账本 fail-closed；不得忽略坏条后继续推导。torn tail 也不能静默截断：先查明是否已回执；恢复/归档/新 epoch 规则 [?] 另定。
- **A6 校验复算**：读时重算每条 <code>entry_digest</code>、<code>prev</code>、<code>seq</code>、<code>ledger_digest</code>/<code>head</code>；不得只信缓存 count/head。复核报告本身也只是 Evidence，不是豁免。
- **A7 链不是见证**：单链+本地 checkpoint 只能防不知链头的局部改动；能重写整条链/截掉尾部/分叉的人可生成另一条自洽链。防止删除/回滚/分叉需要外部 anchor/witness（例如把 checkpoint 钉进受保护的 git commit、签名日志、第三方见证）[E transparency_log.py 同样边界]。当前无见证机制，列为最高风险之一 [P 未定]。
- **A8 逻辑追加≠物理追加**：本报告规定的是规范条目序列不可变；物理实现可把不可变段/快照物化。如果实现像现有 AI 账本那样原子重写整件 JSON，仍必须保证旧条目规范字节等价且先校验旧前缀；这是实现约束，不是本报告声称已实现。
- **A9 作用域**：不同 <code>ledger_id</code> 的 seq 不可直接比较；跨账本合并、同一 tuple 出现在两账本、账本迁移/轮换规则未定 [?]。首版查询只对一条账本给状态，多账本“最新”无意义。

## 5. writer 权限（who may append）

账本只有**一个机械写者**：ledger ingress/sequencer 在验证链头与授权后分配 seq 并写。语义作者仍是各域角色，ingress 不得替任何角色生成 outcome 或选择“哪个通过”。角色是 [P] 中使用的授权标签；仓库目前没有统一角色注册表/认证机制（现有 consent 的 <code>confirm/reason/by</code> 字段只是请求参数，不是身份证明）[E/ON-02 Q-09]。下表是权限边界提议：

| 角色 | 可提议的 kind | 不能做 |
|---|---|---|
| producer / executor | <code>evidence.recorded</code>（自己产生的字节）、<code>run.closed</code>（自己的 attempt，一次终态） | 写 adjudication、release、决定 PASS/FAIL；不能撤回自己的 FAIL 证据 |
| registered auditor（按 suite 授权） | <code>adjudication.recorded</code>、<code>evidence.recorded</code>（审计产物）、<code>adjudication.revoked</code>（自己/被授权范围；须证据） | 修改 gate 定义、改旧裁决字节、写 run、写 release、凭身份跳过 derivation 指定 outcome |
| governance / policy owner | <code>evidence.withdrawn</code>、政策/生命周期；可按治理流程追加撤回类记录 | 改 evidence 字节、改 was 裁决、替换 gate 定义或替 auditor 产 outcome |
| release owner（具名人类） | <code>release.decided</code>（released/withheld）、<code>release.revoked</code>（按授权） | 改 was、把 FAIL 翻 PASS、写 run/adjudication；不能绕过 policy 豁免规则 |
| ledger ingress/sequencer | 只做：认证/鉴权、链头检查、幂等、哈希、写入、回执 | 不能自裁 outcome、改历史、选“最新”；不能代替 auditor/release owner |
| reader（UI/CLI/MCP/Timeline/报告/派生投影） | 只读；不写账本 | 不能倒灌状态、把展示文案当证据、用 Timeline done 改 eligibility |

- 授权校验必须在 append 时发生；如果读者要独立复核，需要可验证的 authority 快照（谁在何时被授权）——当前没有，须作者定 [?]。
- 未授权条目若被发现，账本不能假装没发生：它仍是已写入字节，读侧应标 <code>CONFLICT/AUTHORIZATION</code> 并阻断当前状态，直到合法的撤回/新账本处理；谁有权撤回它是 [?]。
- 建议（未定）：跨角色必须由不同主体操作；审计自动化可作为 auditor，但不能同时是 executor 自宣（ON-03 M2/M3）。同一部署里如何分离职权、密钥/签名、双人批准，均待作者裁决。

## 6. 从账本推导 gate observation 的 7 个状态

### 6.1 输入与记号

- <code>L</code>：经 §4 校验通过的账本前缀（含 seq 与 entry_digest）。给定查询时，输出必须带 <code>ledger_id, seq, ledger_digest</code> 作为 basis，防止拿旧视图当当前。
- <code>D</code>：钉住的 gate 定义（<code>gate_ref</code> 的 id+version+definition_digest 解引用得到的不可变定义体）。定义体必须含适用的 <code>subject.kind</code>、确定性 decision procedure、evaluator 引用（名/版本/摘要）、原生 verdict → 决策类映射、<b>evidence_policy</b>及选择程序 [P；现状都没有，ON-03 的缺口]。
- <code>S</code>：查询主体的 typed SubjectRef <code>{kind, digest}</code>（ON-05 §2）；当前主体的 digest 在查询时由指定捕获算法重算。主体可能变，定义不会随主体变。
- <code>E</code>：对 <code>(D, S, L)</code> 按 <code>D.evidence_policy</code> 唯一选出的证据集（有序 ev ids + evidence_set_digest）。
- 有效裁决：<code>adjudication.recorded</code> 且未被合法 <code>adjudication.revoked</code>；引用的证据未被 <code>evidence.withdrawn</code>。无效/授权失败/哈希不符不算有效。
- <code>UNKNOWN/STALE/CONFLICT</code> 不是记录中的 outcome；是推导结果。

### 6.2 推导（首版，精确到判定顺序）

~~~text
derive(G, S_now, L, Authority):
 0  if L 不是合法前缀: return CONFLICT(LEDGER_INVALID)
 1  解 G 的 active 定义集 Ds:
       空: return UNKNOWN(NO_ACTIVE_DEFINITION)
       多个且 definition_digest 不同: return CONFLICT(MULTIPLE_ACTIVE_DEFINITIONS)
       多个同 digest 视作一份; 得 D
 2  if S_now.kind != D.applicable_subject.kind: return UNKNOWN(SUBJECT_KIND_MISMATCH)
 3  E := select(D.evidence_policy, D, S_now, L)   // 纯函数，只读已入账证据与钉住定义
       无唯一选择: return CONFLICT(AMBIGUOUS_EVIDENCE_SET) 或 UNKNOWN(NO_EVIDENCE_SET)
 4  C := { a ∈ L.adjudication.recorded :
             a 未被撤回
             ∧ a.gate_ref.id/version/definition_digest = D
             ∧ a.subject.kind+digest = S_now
             ∧ a.evidence_set = E(ordered ids) ∧ a.evidence_set_digest = E.digest }
 5  对 C 的每一条做准入校验：
       证据 id 可解析、字节存在且 raw SHA-256 相符；登记 about 含 S_now；
       evidence_set 无重复/排序与 digest 相符；evaluator/procedure 与 D 相符；
       adjudicator 在 authority 中被授权；outcome 与 D 的 verdict 映射一致；
       若 evaluator 可用，重算 eval(D, S_now, E) 必须等于记录的 outcome。
       若字节缺失/不可读或 evaluator 不可用: return UNKNOWN(EVIDENCE_OR_EVALUATOR_UNAVAILABLE)
       若摘要不符、身份/授权失败、记录结构不合法或重算不等: return CONFLICT(INADMISSIBLE_ADJUDICATION)
 6  if C 非空:
       outcomes := {a.outcome : a ∈ C}
       if |outcomes| > 1: return CONFLICT(CONTRADICTORY_ADJUDICATIONS)
       return map(唯一 outcome): pass→PASS, fail→FAIL, warn→WARN, error→ERROR
 7  // C 为空：区分“曾对旧主体成立”与“根本没有依据”
     if 存在合法（未撤回、可准入）的 adjudication a 满足
            a.gate_ref = D ∧ a.subject != S_now:
          return STALE(SUBJECT_CHANGED, prior_subject_digest=…)
     if 存在同 D、同 S_now、不同 evidence_set 的合法裁决:
          return UNKNOWN(EVIDENCE_SET_CHANGED)
     return UNKNOWN(NO_ADJUDICATION)
~~~

关于 <code>select</code>：它是 gate 定义的必填组成部分，必须对同一 <code>(D,S,L)</code> 返回同一个有序 E。可以把策略写成“本 subject 最近一次完成并通过某前置步骤的 run 产生的 evidence”之类的确定性程序，但**程序本身、版本与引用必须钉在定义内**；没有实现/不可解释的选择器使 gate 不可评 → UNKNOWN。两个互斥 E 都符合而无选择规则 → CONFLICT（ON-03 U2）。

### 6.3 七状态表（输出定义）

| 状态 | 由什么唯一决定 | 能当“满足 required gate”吗 |
|---|---|---|
| PASS | 对当前 D/S 的唯一有效裁决 outcome=pass；证据完整、可复算一致 | 是（仅对 basis 内的 subject/定义/证据集） |
| FAIL | 唯一有效裁决 outcome=fail | 否，阻断 required gate |
| WARN | 唯一有效裁决 outcome=warn | 不是 PASS；是否阻断由 policy/定义明确写，不可沉默放过 |
| ERROR | 唯一有效裁决 outcome=error（evaluator 按定义报错，仍是一个被裁出的结果） | 否 |
| UNKNOWN | 无 active D、无唯一 E、无裁决、证据/评估器不可用、定义不可评；或只有同主体不同 evidence_set 的旧裁决 | 否 |
| STALE | C 为空，但同一 D 上存在对**其他 subject** 的有效裁决；查询当前主体时旧结论不适用 | 否 |
| CONFLICT | 账本无效；多 active 定义互异；E 不唯一；当前 tuple 的裁决互相矛盾；哈希/重算/授权/结构不一致 | 否；必须交 owner 处理 |

输出不是上述 7 个存储字段：每次查询返回 <code>{state, outcome?, gate_ref, subject, ledger_prefix, evidence_set_digest, adjudication_ids[], reason_code, prior_subject?}</code> [P]；<code>outcome</code> 只在 PASS/FAIL/WARN/ERROR 时出现。没有“部分”状态；需要表达本体其他轴请用其各自轴（unit lifecycle、risk status、Timeline done），不要造第 8 个 gate 状态。

### 6.4 对 ON-03 推导的明确收紧/澄清 [P]

ON-03 §6 是基础；为把“唯一”写成可执行判定，本报告收紧以下点，不掩盖差异：

1. **不选“最新有效”了事**：对同一 κ 的全部有效裁决必须同 outcome；否则 CONFLICT。ON-03 的 latest valid 只可用于展示“最新一条记录”，不能用来挑一个结果压过另一个。
2. **重算不等**：ON-03 §6.2 伪码有一句“return recompute”。本报告取 fail-closed：记录 outcome 与复算不等 → 该当前 tuple 为 <b>CONFLICT</b>，不静默采用复算值；修法是新证据/新裁决/撤回后重新裁，绝不改旧条。
3. 多 active 定义且 digest 不同 → <b>CONFLICT</b>（不是随便取一个）；无 active → UNKNOWN。同 digest 重复登记不构成多个定义。
4. 主体没变、只是 evidence_set 变化（补录/撤回/策略选了新 E）→ <b>UNKNOWN</b>，不是 STALE；STALE 只由 subject 不同触发。定义变更而无新裁决 → UNKNOWN（不同谓词，不是旧主体）。
5. 证据缺失/评估器暂不可用 → UNKNOWN；证据存在但哈希不符、账本损坏、裁决结构/授权/recompute 不一致 → CONFLICT。两者都阻断，但原因不同，显示/修复路径不同。
6. 旧主体裁决只有在它本身仍有效、可准入时才产生 STALE；若旧裁决已撤回/证据已撤回且无其他依据 → UNKNOWN。

## 7. “唯一状态”的证明（设计层）

这里证明的是**推导函数的唯一性**，不是“世界上的真值已被证明”。

**命题.** 固定 (i) 一条通过 §4 校验的账本前缀 L；(ii) 一个 authority 快照（gate 定义/生命周期/授权）；(iii) 一个 typed subject S_now；(iv) gate 查询 G。若 §6.2 的步骤 1–3 所需外部输入均已给定且为确定性对象，则 <code>derive</code> 返回恰好一个状态；若其条件不成立，返回 UNKNOWN/STALE/CONFLICT 之一，不会返回两个互相矛盾的肯定状态，也不会默认 PASS。

**证明要点.**

1. **顺序唯一**：合法账本 seq=1..N 且 prev 链与 entry_digest 校验通过；对任意两条记录，seq 给出全序；不存在两个不同的 seq 但同一位置的分支（同一 ledger_id 下形成分叉即破坏 prev/entry_digest，返回 CONFLICT）。时间戳不参与，故时钟偏移不改变结果。
2. **候选集是集合，不是投票**：步骤 4 的 C 由对已固定 D、S、E 的相等谓词刻画，是有限集合；不影响结果的时间/显示字段不进入 predicate。重复的同 outcome 裁决只是同一结论的多份证据，不改变 outcome 集合。
3. **唯一性在入集合前已校验**：D、S、E 都由确定的解析/选择步骤给出；若给出多值（多 active、E 不唯一）或损坏，函数在该步返回 CONFLICT/UNKNOWN，不进入后续“挑一个”。准入校验是确定性的（字节哈希、引用相等、重算），失败的裁决不能被当作有效票。
4. **结果唯一或显式冲突**：C 非空时，若所有有效裁决 outcome 相同，映射后唯一；若不同，步骤 6 返回 CONFLICT。不存在“按 seq 取最后一条”绕过矛盾。C 为空时，步骤 7 的两种条件（存在旧 subject 的有效裁决 / 不存在）互斥，分别得 STALE 或 UNKNOWN；同一 subject 但 E 变只是 UNKNOWN 的一个 reason。
5. **穷尽性**：步骤 0–7 覆盖所有输入情况：合法性、定义存在/多义、subject 类型、E 选择、C 空/非空、准入失败、outcome 同/异。每条路径恰返回一个状态。故 derive 是全函数；它没有 fall-through 到 PASS 的分支。
6. **不变量**：重排 JSON 键（canon 后同字节）、在同一 ledger 中重复相同 intent（幂等不新增）、同一证据集内重复相同 outcome 裁决、显示层改写文字、把旧 GATES 数字重新排版，都不改变 derive 结果。改变 subject 内容、definition_digest 或 evidence_set 会产生不同 basis，因而可以是不同状态——这是预期，不是双写。

**前提与限制（不构成证明的一部分）.**

- 若 evaluator 自身不确定（比如随机/网络阈值），它不满足 D 的“确定性程序”前提；本设计不产生 PASS，应返回 UNKNOWN/CONFLICT 并由 owner 修定义。
- 若 authority 配置本身不唯一或可被无记录篡改，结论的唯一性只相对于该快照；需要把 authority 快照也钉住（digest 引用）。
- 哈希链不防能重写整条链/截断/分叉的操作者；没有外部见证时无法证明“历史没被整体换掉”。§4 A7 已明示。
- 不保证证据内容真实、生产者诚实、gate 判据合理；“唯一”是推导的程序性唯一，不等于客观正确或永远有效。旧主体/新主体不同产生 STALE，是唯一函数对“当前查询”的诚实回答。
- 本报告不包含实现、测试或已固化 schema；以上是对未来实现的规范提案。

## 8. 重复 / 补跑 / 失败 / 撤销 / 证据补录

| 情形 | 账本动作 | 派生结果/说明 |
|---|---|---|
| 同一 append 请求重试（同 key+同 intent） | 不新增 seq，返回原 seq/entry_digest 回执 | 状态不变；<code>already=true, added=false</code>。先读回再决定是否重试。 |
| 同 key 不同内容 / 不同 intent | 拒绝，不写；报冲突 | 不能覆盖旧条目；需诊断调用方/幂等键错误。 |
| 同证据字节再次登记 | 同 evidence_id；幂等返回原登记 | 证据 id 是字节摘要；不需要也不允许第二份“同 id 不同字节”。 |
| 重新跑同计划（补跑/重试） | 新 attempt_id → 新 run_id、新 <code>run.closed</code>；旧 run 保留 | 补跑永远是新 Run；可 <code>retry_of</code> 引用旧 run。若新证据字节不同 E 变，旧裁决不再对当前 E 生效；需新裁决。 |
| 同计划重跑且结果相同、证据集相同 | 新 run 记录；若同 κ 再写裁决，outcome 相同 | 可去重语义上不增结论；状态仍同一个。不同 outcome 同 κ → CONFLICT。 |
| 执行器崩溃/内部失败 | <code>run.closed termination=failed/interrupted</code>（若可写）；无裁决 | 不是 gate FAIL，也绝不等于 PASS；gate 无裁决 → UNKNOWN。无法留下终态记录时只有 native 痕迹/缺口，不造 canonical run。 |
| 测试/检查实际失败 | Run 可以是 completed（exit≠0）；auditor 写 <code>adjudication.recorded outcome=fail</code> | 状态 FAIL。执行失败与判定失败是两轴。 |
| 对同 κ 写第二条同 outcome 裁决 | 作为独立记录追加（不同 adjudicator/时间则是不同 id） | 有效裁决集合 outcome 集合仍单一 → 状态不变；历史里有多条 was。重复记录不是新版本。 |
| 对同 κ 写第二条不同 outcome 裁决 | 追加会被记录；不阻止写入，但读时 CONFLICT | 不得用 <code>supersedes</code> 自动翻盘；必须先合法撤回旧裁决或得到新 κ（新证据/新定义）再裁决。 |
| 撤回一条裁决 | 追加 <code>adjudication.revoked</code> 引原 id/digest+证据 | 旧条保留可查；有效集剔除。若其余同 κ 同 outcome 有效则结果不变；若无 → UNKNOWN（或只有旧 subject 有效时 STALE）。不能回退到已撤回的结论。 |
| 撤回证据 | 追加 <code>evidence.withdrawn</code>；字节不删 | 当前/未来 evidence_policy 不再选它；依赖它的裁决失去有效性依据 → 通常 UNKNOWN（不自动 PASS）。需要新证据/新裁决。 |
| 补录旧证据（captured_at 早于入账） | 追加 <code>evidence.recorded</code>，<code>captured_at</code> 照录声明；<code>recorded_at</code>/seq 是真实入账 | 允许归档补录，但不得伪造 run 或把 captured_at 当排序依据；只有策略选中并重新裁决后才影响状态。若摘要/来源不可信，不可作为准入依据。 |
| 新增补充证据（supplements/corrects） | 新 ev id + <code>relates_to</code>；旧证据原样 | 旧状态不自动变；若定义 policy 选新 E，则旧裁决因 E 不匹配不适用于当前 tuple → UNKNOWN，直到 auditor 新裁决。若 policy 仍处理旧 E，则新证据仅可见、不改当前（由定义决定）。 |
| 撤销 release | 追加 <code>release.revoked</code> 引旧 digest | 旧决定保留历史；当前 release 状态/eligibility 重新派生；gate 状态不因 release 撤回而改变。 |
| 旧 GATES/旧报告被再次复制/展示 | 不写账本（除非按 §9 人工冻结为 evidence） | 重复文案不是重复证据；不能合计成“更多 PASS”或新裁决。 |

**任意“撤销/改判”都必须是指向旧记录的新记录**；旧字节永不修改。唯一性不依赖“删除坏记录”，而依赖有效集/撤回谓词与显式 CONFLICT。

## 9. 旧 GATES / Timeline / task 的重复说明：只读显示

旧载体的原文是生产者自报/协作文本，不是 canonical was。显示必须让读者看见“这是什么模态”，不能把旧数字与新状态合并成一个绿灯。建议视图形状 [P]（不落盘为权威）：

~~~json
{
  "view": "legacy-claim/1",
  "legacy_id": "legacy:gates:results[12]",
  "source": {"path": "app/results/GATES.json", "pointer": "/results/12", "legacy_head": "a1194815…"},
  "raw_claim": {"gate": "QA1", "check": "q1-core-test", "status": "FAIL", "detail": "…"},
  "producer_reported": true,
  "canonical_gate": {"state": "UNKNOWN", "reason": "NO_CANONICAL_ADJUDICATION"},
  "subject_relation": "differs_from_current_head | matches_query | unknown",
  "read_only": true
}
~~~

- **不升格**：GATES/SELF_AUDIT/verification/conformance 中的 status/summary 是字节里的自报值；把它们变成 was 需要授权 auditor 追加 <code>adjudication.recorded</code>（钉 gate version、definition_digest、subject、evidence_set 且可复算）。现状缺这些摘要/持久化 run → 不能自动回溯裁决；只能标 UNKNOWN，等待 owner 决定是否重跑/补定义。旧文件不被修改。
- **不按不稳定名字去重**：GATES 的 <code>q0-schema-json</code> 在定义里出现两次（规则不同），结果中也各自有条目；legacy 显示以“来源文件+JSON 指针/gate 族”定位，保留两条并标注定义差异，不能合成一个 gate 或只显示一条。legacy_id 仅作显示定位，不是 canonical gate id。
- **不合并两轴**：旧 GATES 的 38 PASS/2 FAIL 只在它的旧 head 和 40 条样本范围内可引；SELF_AUDIT 的 covered 15/open 3 是另一个维度/范围，不能相加成总数。Timeline task 的 <code>done</code> 是协调词，不能当 PASS；风险台账 accepted 是治理处置，不是豁免。它们与 canonical gate state 并列显示，绝不互相覆盖。
- **当前/旧关系**：当前快照 GATES.head=SELF_AUDIT.head=a1194815…，而查询时 HEAD=86d6532…（两串不同）；若显示以当前工作树为 subject 的 canonical 状态，旧 legacy 行只能标“对该 subject 不适用/旧快照”，不能把旧 FAIL/PASS 标成当前。正式 STALE 归属仍以是否按 §6 有合法的旧 subject 裁决为准；legacy 行本身不满足裁决条件时，规范状态是 UNKNOWN，而“legacy relation”可另标 differs（显示辅助，不是第 8 个 canonical 状态）。
- **Timeline/task**：仓库内未找到 Timeline 的对象/schema（tree/task 只来自 lead 消息；ON-01 也同结论）。故只显示为 <code>coordination_claim</code>：来源是消息/协调导出、原文、时间、不可核验；不进入 evidence 因果链，不参与 derive，不能作为 release eligibility。若作者以后提供 Timeline 导出，适配器也只能只读标注，不能把 done 赋给 gate。
- 显示层是纯投影：输入摘要变化时重新生成；禁止调用生成器后写回 GATES/报告/Timeline。用户若要点“刷新”，产出的是新读取/新证据，不是改旧数字。

## 10. 最小 JSON 示例（draft-only；占位摘要，不可当真实记录）

以下只展示“一个证据登记 + 一条审计裁决”的最小两 entry 形态。所有 64 位摘要均是占位串（<code>a…</code>/<code>1…</code> 等，长度形态示意），**不是实际哈希**；<code>entry_digest/prev</code> 并未按公式算过，所以不能用于验证测试。正式 schema 须冻结字段/域标签并另给 golden 向量。

~~~json
[
  {
    "schema": "nf-evidence-ledger/1",
    "ledger_id": "ldg:example",
    "seq": 1,
    "prev": "sha256:0000000000000000000000000000000000000000000000000000000000000000",
    "kind": "evidence.recorded",
    "recorded_at": "2026-12-24T16:00:00Z",
    "writer": {"role": "producer", "actor": "example-executor"},
    "idempotency_key": "evidence:ev:sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "body": {
      "evidence_id": "ev:sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "bytes_digest": "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      "byte_length": 128,
      "media_type": "application/json",
      "captured_at": "2026-12-24T15:59:58Z",
      "producer": {"actor": "example-executor", "tool": "example-tool", "version": "1.0"},
      "about": [{"kind": "git-worktree/1", "digest": "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"}],
      "run_id": "run:example:01JEXAMPLEATTEMPT",
      "native_refs": [],
      "relates_to": []
    },
    "entry_digest": "sha256:1111111111111111111111111111111111111111111111111111111111111111"
  },
  {
    "schema": "nf-evidence-ledger/1",
    "ledger_id": "ldg:example",
    "seq": 2,
    "prev": "sha256:1111111111111111111111111111111111111111111111111111111111111111",
    "kind": "adjudication.recorded",
    "recorded_at": "2026-12-24T16:00:05Z",
    "writer": {"role": "auditor", "actor": "example-auditor"},
    "idempotency_key": "adj:sha256:dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
    "body": {
      "adjudication_id": "adj:sha256:dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
      "adjudication_digest": "sha256:dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd",
      "gate_ref": {"id": "gate:example-suite:example-check", "version": 1, "digest": "sha256:cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc"},
      "subject": {"kind": "git-worktree/1", "digest": "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"},
      "evidence_set": ["ev:sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"],
      "evidence_set_digest": "sha256:eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee",
      "procedure": {"evaluator": {"name": "example-gate", "version": "1", "digest": "sha256:ffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffffff"}, "derivation_ref": "example://gate/1"},
      "outcome": "pass",
      "native_verdict": "PASS",
      "adjudicator": {"role": "auditor", "actor": "example-auditor"},
      "observed_at": "2026-12-24T16:00:03Z",
      "supersedes": [],
      "derivation": {"algorithm": "example-decision/1", "version": "1", "note": "illustrative only"}
    },
    "entry_digest": "sha256:2222222222222222222222222222222222222222222222222222222222222222"
  }
]
~~~

读法：对该示例查询“当前 subject = bbbb…、gate=example-check@1”时，若 D 的 evidence_policy 选中 <code>E=[aaaa…]</code>、评估器可复算且结果确为 pass，则 §6 推导为 PASS；否则按缺失/重算不符/无定义返回 UNKNOWN/CONFLICT。不要把示例的 <code>outcome:"pass"</code> 当成“这段文字本身有权威”。

## 11. 待作者裁决（未定；不要替作者选）

1. **账本作用域/数量**：全仓一条还是按 repo/suite 多条？跨账本合并与“同一 tuple 多账本”如何处理？首版我建议每权威域一条、跨账本 UNKNOWN。
2. **schema/字段/域标签冻结**：是否接受 <code>nf-evidence-ledger/1</code> 这个名称、信封字段、H 域分隔公式、<code>sha256:</code> 前缀与统一 canonical JSON？需 golden 向量。
3. **状态推导收紧**：是否接受 §6.4 的 6 条（特别是“全部有效裁决须一致，不取最新”“重算不等的当前 tuple 为 CONFLICT，不采用复算值”）？
4. **writer/角色/认证**：谁可登记 evidence、谁可被授权为 auditor、撤回权限归谁、是否必须人机分离/双签/签名、authority 快照如何钉？仓库现无统一角色层。
5. **gate 定义面**：suite/stable_name 词表（QA0 q0-schema-json 重复必须先改名）、per-gate version、definition_digest 口径、evidence_policy 的可执行形式、lifecycle 与 active 判定、evaluator 分发。无这些定义则无法真正产出 PASS/FAIL。
6. **Run 缺口**：verify/conformance/audit/GATES runner 目前不持久化 canonical attempt；是否要求 canonical Run 才能裁决、如何 mint attempt_id、resume/rollback 是否同 run（ON-02 Q-04 未定）。
7. **证据登记粒度**：evidence id 取 exact bytes（ON-02/本报告）；与 ON-01 的“规范化摘要”候选不同；evidence 的 about/元数据是否与字节一起作为不可变登记，需要 owner 确认（ON-02 Q-05）。证据删除/保留/归档策略未定。
8. **撤回语义**：<code>adjudication.revoked</code>、<code>evidence.withdrawn</code>、<code>release.revoked</code> 的授权边界与是否接受“撤回已用于历史的证据”；撤回是否需要双人/证据门槛。
9. **多账本/迁移**：旧 <code>nf-ai-ledger/1</code> 是否只作相邻先例而不迁移？账本轮换/epoch、旧账本归档、跨账本引用未定。
10. **外部锚定**：checkpoint 放哪里（git commit/tag、签名日志、第三方见证）？无见证时最多防局部篡改，不能宣称防整链重写/截断。
11. **legacy 回溯**：是否允许 auditor 用旧 GATES/SELF_AUDIT/verify 报告补裁决？若允许，谁能把旧报告冻结为 evidence、缺的 definition_digest/evidence_set 如何补？本报告默认不自动升格。
12. **时间语义**：captured_at/recorded_at 的时钟信任、是否需要 TTL/有效期（若有，必须在 gate evidence_policy 内确定并进入定义摘要）未定。

## 12. 本次做了 / 遗留 / 设计偏差（交付三件事）

- **做了**：只读查阅 ON-01/ON-02/ON-03 报告；只读查看 <code>app/docs/CONTRACT.md</code> §2 的 canonical/引用钉、<code>app/schema/nf-ai-ledger*.schema.json</code> 与 <code>app/core/src/ai_provenance.rs</code> 的链条/幂等/复核、<code>desktop/src/core/transparency_log.py</code> 的边界、<code>desktop/src/core/job_ledger.py</code>、<code>app/gates/gates.json</code>、<code>app/results/GATES.json</code>、<code>SELF_AUDIT.json</code>、<code>protocol/RECEIPTS.json</code> 等；按只读快照记录了 HEAD/工作区/计数（§header 与 §1）。唯一落盘为本文件。
- **遗留**：没有实现任何 schema/存储/ledger tool；没有运行 verify.sh、pytest、MSBuild、run_gates、freshness，也没有重算 GATES/SELF_AUDIT/baseline/audit evidence；所有状态/公式均为 [P] 提案。上述 §11 裁决前不应当实施。
- **设计偏差（相对 ON-01/02/03）**：① 采用带域分隔的 <code>sha256:</code> 摘要与 <code>nf-evidence-ledger/1</code> 信封，明确不是现有 <code>nf-ai-ledger/1</code>；② 把“全部有效裁决须同 outcome”作为唯一性条件，明示与 ON-03 的 latest valid 不同；③ 重算不等时返回 CONFLICT 而非采用复算值；④ 把 STALE 限定为 subject 变化，evidence_set/定义变化返回 UNKNOWN；⑤ 旧 GATES/timeline/task 默认只读显示，不能被自动提升为 was。差异均未实施，只影响未来设计选择。

## 13. 来源与限制

- **只读来源 [E]**：ON-01《层—真源—读写边现状图》、ON-02《Canonical 六类对象设计》、ON-03《定义/执行/审计边界》全文；<code>app/docs/CONTRACT.md</code> §2；<code>app/schema/nf-ai-ledger.schema.json</code>、<code>nf-ai-ledger-append.schema.json</code>、<code>nf-ai-ledger-verify.schema.json</code>；<code>app/core/src/ai_provenance.rs</code>（头注与 append/verify 公式附近）；<code>desktop/src/core/transparency_log.py</code>；<code>desktop/src/core/job_ledger.py</code>；<code>app/gates/gates.json</code>；<code>app/results/GATES.json</code>；<code>app/results/SELF_AUDIT.json</code>；<code>protocol/RECEIPTS.json</code>；<code>protocol/contract_lifecycle.json</code>；<code>protocol/production/contract.schema.json</code>。
- **快照**：00:29:55 +08 HEAD <code>86d6532f240d0021e1f677f535b9923155b07ed6</code>；<code>git status --porcelain</code> 已显示 GATES/SELF_AUDIT 修改及大量并行 XAML 等修改（不是本任务产生）；GATES/SELF_AUDIT head 均为 <code>a1194815…</code>。并行会话可能在读时继续改文件；本报告不把旧 HEAD/旧数字当“当前”。
- **未做/限制**：没有检查所有 schema、没有运行任何构建或测试、没有验证 Timeline 原始枚举（仓库无对象）；没有实现；没有 commit/reset；只写本文件。所有新内容均是设计提案，若与未来作者决定冲突以作者决定为准。
