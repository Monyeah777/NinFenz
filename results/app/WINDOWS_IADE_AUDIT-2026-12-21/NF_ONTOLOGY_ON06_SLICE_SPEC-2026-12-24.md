# NF 本体 · ON-06 唯一最小 vertical slice 规格：G-06 freshness 只读链

> 只读审计 + 设计规格；本文件是唯一落盘件。标题日期 2026-12-24；实际只读快照与落盘在 2026-12-25 00:37 之后（+08:00）。Timeline：tree=tree-89b8fc11482685fa；task=onto-slice-spec。仓库：D:/NinFenz。
> 性质：**[S] 是切片内提议，不是已批准全局 schema、不是生产实现、不是当前已有记录**。本文不改生产代码、schema、GATES、SELF_AUDIT、baseline、tests；不 commit、不 reset；不签发真实 Release 决定。
> 图例：[E]＝仓内文件/本次只读实测；[S]＝本规格选定的切片内规则；[?]＝仍需作者/owner 决定，本 slice 不替全局决定。

## 0. 一页结论

**唯一入选：ON-01 推荐的 Windows G-06 freshness 只读链。只造一条授权域、一个 subject 类型、一个 Gate、一个仅用于演练的阻断式 Release 决策面。** 它不是新的质量总门：只执行现有 <code>scripts/windows_gates_freshness.py</code> 的 G-06 判据，验证 GATES/SELF_AUDIT 两份报告与当前 HEAD 的同一性；不验证其他 QA 内容是否足够发布。

链路固定为：

    should 契约谓词 C0（只表达“G-06 必须 PASS，否则不得 released”）
      → Gate D（只定义怎么判）
      → Run R（只记一次实际调用）
      → Evidence E（只冻结本次输入字节和实际输出）
      → 审计裁决 A（只按 D 复算并登记 was）
      → 派生 gate 状态（七状态之一）
      → Release 决定（只对切片演练 scope 记录 withheld/released）

**现状快照给出一次真实的、红的结果。** 2026-12-25 00:37–00:45 +08 左右只读实测：HEAD=<code>c6827fb10514074388f40038d67cf593482d9dd7</code>，GATES.json 与 SELF_AUDIT.json 内的 head 均为 <code>a1194815b5fc54be1f2263ff501521cf1396e07b</code>；执行 <code>python scripts/windows_gates_freshness.py --check --json</code> 得 exit 1、<code>ok=false</code>，issues 只有两条 stale（见 §2）。这是执行器的原生报告，**在尚未追加账本记录时不是 canonical was**：无账本/无裁决时实际 canonical 查询应为 UNKNOWN(NO_ADJUDICATION)，不是 PASS，也不是已登记的 FAIL 或 STALE。

**“只读”指不修改生产输入。** 切片自己的新账本是 append-only 的少量新记录；G-06 检查器、GATES、SELF_AUDIT、gates.json、生产 schema 均只读。验收不得为了做出 PASS 去重跑 <code>run_gates.py</code> 覆盖报告。

**可实施性结论：可以作为有界的切片原型实施，不能在现状零改动直接宣称已经可用。** 现有真实脚本和冲突快照已验证；尚缺的全是切片需自备的小件：冻结 D/策略、一次受控只读捕获、两个执行事实、裁决入口、单一派生读模型、一个 NF Studio 只读呈现和一个独立重放验收器。无需迁移页面、无需修 QA、无需先建全仓大 schema。全局 authority/审计授权、真实产品 Release scope、撤回与外部见证仍不在本 slice，不能把原型说成生产发布门。

## 1. 范围、边界与为什么不再缩小或扩大

### 1.1 选定的一个 slice [S]

| 项 | 唯一选择 | 边界 |
|---|---|---|
| 授权域/账本 | <code>ledger_id = ldg:on06-g06</code>，<code>schema = nf-evidence-ledger/1</code> | 只有这一条逻辑序列；不合并别的账本，不做跨账本“最新” |
| 唯一 should 谓词 | <code>should:on06:g06-required-pass@1</code> | 只要求本 slice 的 G-06；是切片内契约谓词，不冒充已批准 <code>nf-contract/1</code> active 实例 |
| 唯一 Gate | <code>gate:windows-iade:g06-freshness</code>，version=1 | 仅冻结现有 freshness 检查的规则/脚本；不改判据、不借 QA0–QA8 其它 check |
| 唯一被判断主体 | typed SubjectRef <code>g06-freshness-input/1</code> | 只含 HEAD 与实际被脚本读取的三份输入的精确字节；不是全工作树/全产品 |
| 唯一 Release 面 | <code>release:on06-g06-rehearsal:1</code> | 显式的隔离演练 scope，不签发 Windows IADE 真发布，不代表产品已具备发布资格 |
| 账本记录种类 | 仅 <code>evidence.recorded</code>、<code>run.closed</code>、<code>adjudication.recorded</code>、<code>release.decided</code> | 不含 gate.passed/state.set 等；也不实现撤回、证据撤回、release 撤销 |

### 1.2 选择理由 [S]

G-06 已经同时具备四个最少条件：一条真实且会变的主人（HEAD 与报告字节）、一个已有只读执行器、真实红结果、一个发布治理问题。只做 <code>--check</code> 并打印是瞬时 display，不可审计；只把 GATES 的 head 改写为当前 HEAD 会跳过“谁执行、证据是什么、谁裁决”的链；先做七状态通用引擎、所有 QA 或全仓本体迁移则远超验收所需。因此此 slice 是一条可闭合的最低真实链，不是新建全量 ledger 产品。

### 1.3 明确不做

- 不迁移或重写 82 页文档，不把模块、管线、资产批量提升成 canonical unit，不建 registry/contract/gate 全量注册系统。
- 不新增“大而全”本体 schema；不在 <code>app/schema</code>、<code>protocol/</code>、<code>GATES.json</code>、<code>SELF_AUDIT.json</code> 中加状态字段，不改既有 schema、baseline、tests list。
- 不修改 <code>scripts/windows_gates_freshness.py</code> 的判据或补丁 production runner；不改 gate 定义去适配结果；不运行 <code>run_gates.py</code> 刷新旧绿。
- 不执行或替代完整 <code>verify.sh</code>、pytest、MSBuild/UI smoke、其它 QA、legacy audit；不修 QA0/QA1 的失败，不解释旧报告 38 PASS/2 FAIL 的明细。
- G-06 PASS 只表示“对这个输入快照，freshness 谓词成立”。不证明测试充分、报告诚实、产物可分发或产品可发布。不存可复用的总绿灯。
- 不授予生产角色/发布权限；不创建真实 Release；acceptance 里的 PASS 与 withheld 是隔离测试夹具。不做跨账本汇总、TTL、自动过期、哈希链防整体重写的外部见证。这些是遗留项，不是已完成承诺。

## 2. 真实 subject：定义、输入与本次快照

### 2.1 唯一主体类型 <code>g06-freshness-input/1</code> [S]

ON-05 指出通用 <code>git-worktree/1</code> 的捕获口径尚无实现，而且这里工作区本来就有并行会话对 GATES/SELF_AUDIT 的修改。因此 slice 不谎称只用 git HEAD 就覆盖整个脏工作树，也不顺便造通用 worktree 捕获器。只定义一个 slice-local、明确版本的 typed subject，恰好覆盖 G-06 实际读的输入：

    manifest M = {
      schema: "nf-on06-g06-input/1",
      head: {object_format: "sha1", oid: "<git rev-parse HEAD 的完整 40 位小写 OID>"},
      files: [   // 以下三项按 path 升序，不隐式增减
        {path:"app/gates/gates.json",      sha256:"sha256:<该文件原始字节的 SHA-256>"},
        {path:"app/results/GATES.json",    sha256:"sha256:<同上>"},
        {path:"app/results/SELF_AUDIT.json", sha256:"sha256:<同上>"}
      ]
    }

    SubjectRef S = {kind:"g06-freshness-input/1", digest:"sha256:<hex>"}
    hex = lowercase_hex(SHA256(UTF8("nf-subject/1:g06-freshness-input/1") || 0x00 || canon(M)))

<code>canon(M)</code> 沿用 nf-canonical/1：UTF-8 无 BOM、键按码点排序、紧凑分隔、无浮点；文件摘要是原始字节 SHA-256，不重新序列化 JSON。hash 值统一带 <code>sha256:</code> 前缀，全 64 hex，不截断。比较 SubjectRef 必须同时比较 kind+digest；不把 <code>S.digest</code> 当 GATES 的 head，不重新哈希、不等于 ev id。

它只覆盖 G-06 的三份文件和 HEAD；别的 worktree 文件、环境、Python/git 二进制、其它报告不在主体中。脚本/解释器语义属于 Gate 定义 D 的 evaluator pin，时间/尝试 id 属于外围记录，都不塞进 subject。

### 2.2 本次只读观测 [E]

在 2026-12-25 00:37–00:45 +08 左右的本地快照：

| 输入/观测 | 值 |
|---|---|
| HEAD / commit time | <code>c6827fb10514074388f40038d67cf593482d9dd7</code> / 2026-12-25T00:36:58+08:00 |
| git status --short | 仅 <code>M app/results/GATES.json</code>、<code>M app/results/SELF_AUDIT.json</code>（并行会话写入，不是本任务） |
| scripts/windows_gates_freshness.py | 8354 bytes；原始 SHA-256 <code>8138a334300b2e925bead379edd897ec237d715eb2407526982b5373a100dd92</code> |
| app/results/GATES.json | 37761 bytes；原始 SHA-256 <code>3b2eb8b45a2457ab2634da13b1ce42de983965cdcb65db2864be0947da2a1f34</code>；内嵌 head <code>a1194815b5fc54be1f2263ff501521cf1396e07b</code> |
| app/results/SELF_AUDIT.json | 8004 bytes；原始 SHA-256 <code>2b686050ea0a03dcded0bdd59005f49445db3fd291bd5b12ad29c7ae24ca7fb9</code>；内嵌 head 同上 |
| app/gates/gates.json | 14084 bytes；原始 SHA-256 <code>6808ef633e6c9e476bb4b9251abba142244af7bac3ae2d3800a6021a17e439e3</code> |

实际执行（不写文件）：

~~~text
python scripts/windows_gates_freshness.py --check --json
exit 1
ok=false; git_head=c6827fb10514074388f40038d67cf593482d9dd7
gates_head=self_audit_head=a1194815b5fc54be1f2263ff501521cf1396e07b
gates_present==gates_expected (QA0..QA8); gates_missing=[]
issues=[
  "stale GATES.head: a119... != git HEAD c682...",
  "stale SELF_AUDIT.head: a119... != git HEAD c682..."
]
~~~

上面的全值由命令 JSON 给出；issues 是完整的两条。这是本次 did 的原始结果；此时没有由授权审计层追加的 canonical 裁决。命令/HEAD 会随并行写入继续变化，读者必须重新捕获而不是把本表永久当“当前”。

### 2.3 本次真实主体向量 S0 [S/E 混合：规则为 S，值为 E]

按 §2.1 规则，用上表原始摘要与完整 HEAD 生成的 manifest（canonical 键序/紧凑 JSON）是：

~~~json
{"files":[{"path":"app/gates/gates.json","sha256":"sha256:6808ef633e6c9e476bb4b9251abba142244af7bac3ae2d3800a6021a17e439e3"},{"path":"app/results/GATES.json","sha256":"sha256:3b2eb8b45a2457ab2634da13b1ce42de983965cdcb65db2864be0947da2a1f34"},{"path":"app/results/SELF_AUDIT.json","sha256":"sha256:2b686050ea0a03dcded0bdd59005f49445db3fd291bd5b12ad29c7ae24ca7fb9"}],"head":{"object_format":"sha1","oid":"c6827fb10514074388f40038d67cf593482d9dd7"},"schema":"nf-on06-g06-input/1"}
~~~

canonical 字节长 477；按上式域分隔计算：

    S0 = {kind:"g06-freshness-input/1", digest:"sha256:700f20d4e216c74e66d42c6ee10ff76c7fd8a7009242fd8ae5935ba5175e9bc3"}

这是报告内可复算的快照向量，**不是已经写入账本的 SubjectRef，也不是已产出的证据**。之后 HEAD 或三份输入任选一项变一字节，都会得到不同 S；若同一 S 在字节上重现，其身份也应重现（内容寻址，不按时间比较）。

## 3. 定义层 should：唯一 Gate 与阻断谓词

### 3.1 契约谓词 C0（不是已批准全局 Contract）[S]

<code>should:on06:g06-required-pass@1</code> 只陈述：

> 对 kind 为 <code>g06-freshness-input/1</code> 的任一 S，在本 slice 的演练 scope 中，只有当 <code>gate:windows-iade:g06-freshness@1</code> 对 S 的合法 was 裁决为 PASS 时，Release 决定才允许为 released；其余七状态词中的任何非 PASS 结果一律不得 released，本 slice 不设豁免。

它可以物化为很小的定义记录，<code>should_digest = H("nf-on06-should/1", canon(record))</code>。其中只有范围、判据/目标与治理许可，没有 observed/status/verdict。本 slice 不写 <code>protocol/</code> 的 Contract，也不假定 <code>nf-contract/1</code> 的 artifact kind 映射已解；待全局 Contract 规则批准后可把它作为候选内容，不是本次范围。

### 3.2 Gate D：一个真实判据的冻结定义 [S]

稳定身份 <code>gate:windows-iade:g06-freshness</code>，<code>version: 1</code>，<code>suite: windows-iade</code>，<code>stable_name: g06-freshness</code>。这是 slice 内 namespace；不是声称 <code>app/gates/gates.json</code> 已登记它，也不是另造一个更宽松的检查。D 的 body 至少钉住：

- <code>applicable_subject.kind = "g06-freshness-input/1"</code>；不含具体 subject digest，不对任何 S 预置结果。
- <code>rule_ref = scripts/windows_gates_freshness.py:evaluate</code>（现文件行 39–98）及其读取路径/参数；规则是现有检查的**全部条件**，不只比 head：schema、两个 head 与 git HEAD 一致、GATES/SELF_AUDIT 的 self_audit/dimensions/open_items 相等、open_items 有 owner、每族 tally 与 results 相符、registry 的族无缺失；任一 issue → 原生 ok=false。不修改/补写此脚本。
- <code>evaluator = {name:"windows_gates_freshness.py", invocation:["python","scripts/windows_gates_freshness.py","--check","--json"], raw_sha256:"sha256:8138a334300b2e925bead379edd897ec237d715eb2407526982b5373a100dd92"}</code>。原始脚本字节是 evaluator pin；若实现要改一行脚本，必须形成新定义/新审计证据，不得沿用本 D。不得用 <code>--head</code> 覆写或 <code>--self-test</code> 代替实际检查。
- <code>verdict_map [S]</code>：exit 0 且 JSON <code>ok=true/issues=[]</code> → pass；exit 1 且 JSON <code>ok=false</code> → fail；exit 2（执行器声明无法读/解析输入）→ error。JSON 损坏、exit 与 ok 矛盾、其它非协议结果不能由审计员“改判”；没有合法裁决，读取侧按 UNKNOWN/CONFLICT fail-closed。此 slice 的 v1 **没有任何原生词映射到 warn**。
- <code>evidence_policy = g06-case-v1</code>：唯一一份 §4 的 case bundle，且它 about 的 typed S 与查询/裁决 S 完全相等；同一 (D,S) 只能有一个不同 evidence_id 的 case，多于一份是不同的 E → CONFLICT，不取最新。没有 case → 无唯一 E → UNKNOWN。
- 定义摘要 <code>definition_digest = H("nf-gate/1:definition", canon(D_body))</code>，覆盖上述适用主体、全部判据/阈值、evaluator 摘要、映射、evidence_policy；不包括生命周期状态或一次结果。**本报告尚未创建 D_body 的物理定义，所以不伪造它的具体 digest；evaluator 的现有真实 raw hash 已列，D_body 一冻结就必须产出完整 definition_digest。**
- D 只属于定义层，写者是 slice 定义 owner；生命周期仅是 slice-active。这里没有 verdict/observed_at/evidence 结果字段。全局 gate 命名与角色由作者以后再裁决。

### 3.3 授权策略与决定范围 [S]

<code>policy:on06:g06-blocking@1</code> 只把 D 作为唯一必需 Gate；<code>eligible ⇔ state=PASS</code>。FAIL、WARN（本 v1 不可合法产生）、ERROR 阻断；UNKNOWN、STALE、CONFLICT 一律不可放行或记为“待补后自动通过”。没有 risk accepted、Timeline done、旧绿报告、蓝图文案、签名存在或人工口头批准的豁免。只有具名且被 slice authority 列入的 release owner 可以追加演练决定；执行器/审计器只能产出证据和状态，不能自宣 released。

## 4. 记录、执行与审计：可观察的 should / did / was 步骤

### 4.1 产出的 id / version / digest 一览 [S]

| 层/产物 | id、version | digest / 关系 | 写者与模态 |
|---|---|---|---|
| C0 契约谓词 | <code>should:on06:g06-required-pass@1</code> | <code>should_digest=H("nf-on06-should/1",canon(C0))</code> | 定义 owner；只有 should 目标 |
| D Gate 定义 | <code>gate:windows-iade:g06-freshness</code>，version <code>1</code> | 完整 <code>definition_digest</code>；evaluator raw hash 见 §3.2 | suite/切片 owner；只定义谓词 |
| 查询主体 S | typed <code>{kind:"g06-freshness-input/1",digest}</code> | 由 §2 manifest 复算；无 version | 核心在每次查询时只读捕获；不是执行器写的“结果” |
| Run R | <code>run:on06-run:&lt;attempt_id&gt;</code>；<code>attempt_id</code> 每次新生成且不复用 | 无 version；<code>plan_digest=H("nf-on06:g06-plan/1",canon({gate_ref,subject}))</code>；<code>run_digest=H("nf-run/1:record",canon(R 去 run_digest))</code> | executor；只记 did 的执行事实 |
| Evidence E | <code>ev:sha256:&lt;raw hex&gt;</code>；无 version | hex=SHA-256(§4.2 case bundle 的**确切存储字节**)；<code>bytes_digest="sha256:&lt;同 hex&gt;"</code>；不是并再次 H | runner 产生、入账；冻结 did 的原始输入/输出，无通过态 |
| E-set | 有序数组 <code>[ev_case]</code> | <code>evidence_set_digest=H("nf-evidence-ledger/1:evidence-set",canon([ev_case]))</code> | 审计裁决引用；本 slice 的唯一 E |
| 审计裁决 A | <code>adj:sha256:&lt;hex&gt;</code> | <code>adjudication_digest="sha256:&lt;同 hex&gt;"</code>，hex 取 <code>H("nf-adjudication/1:record",canon(A 去两 id 摘要))</code> 的 hex；引用 D 全 digest、S、E+set digest、run_ref、outcome | 被授权审计者；只记 was，不存进 Gate |
| 账本前缀/entries | <code>ledger_id=ldg:on06-g06</code>，schema <code>nf-evidence-ledger/1</code> | 每项 seq/prev/entry_digest、head_digest、ledger_digest 按 ON-04 §2.3；不按记录时间取最新 | ingress 仅机械 append；状态永不作为条目 |
| Release 演练决定 | <code>release:on06-g06-rehearsal:1</code>，scope/version 均属演练 | <code>release_digest=H("nf-release/1:record",canon(record 去 digest))</code>；引用 policy、S、E、A；决定 released 或 withheld | 被授权具名人类 release owner；授权行为，不改 was |
| 派生 state view | 无持久 id；由 ledger 前缀+A+S 现算 | <code>view_digest=H("nf-on06:state-view/1",canon(公共 view))</code> | 所有查询面；display，不得写回 |

本 slice 的 authority 快照把 C0、D 全 digest、policy、具名授权 actor 集钉住，其内容摘要 <code>authority_digest</code> 进入每个 state view；不建全局身份系统，更不把该摘要当证据签名。上述动态 id 的尖括号不是占位可偷懒的常量：run 要真实唯一 attempt，evidence 要实际字节哈希，adj/release 要按公式算出，不得拿 plan 前缀或文件路径代替。

### 4.2 执行 did：只捕获、只运行、只记发生了什么

1. **捕获 S。** 只读读 HEAD 与三份输入原始 bytes，写它们的 SHA-256；任一次捕获中 HEAD/文件变动必须重取，禁止拼接两个时刻。权威实现把一个 S_now 捕获一次后传给全部读面，UI/CLI 不各算各的。可把 manifest bytes 留作 evidence 辅助，但 <code>S.digest</code> 与 ev id 是两种量。
2. **mint attempt。** runner 在开始时新生成 attempt_id，得 R.id；<code>R.subject=S</code>、<code>R.plan_digest</code>、<code>R.executor={name:"on06-runner",version:"1",digest}</code>、inputs、起止时间、native_refs。重试/重跑是新 attempt、新 R；resume/rollback 不实现。
3. **真实执行。** 对这份快照运行现有脚本的 <code>--check --json</code>（不带覆写 head）；runner 必须在调用前后验证实际 HEAD/三文件与 S 完全一致、脚本 raw hash 与 D evaluator pin 一致，否则输出不绑定给 S。离线重放可把捕获 bytes 解密到只读镜像后调用；审计纯函数只对冻结 bytes 计算。不能把 stdout 或 exit 直接写进 Gate/ledger state。
4. **冻结一个 case evidence。** 建议最小 payload <code>schema=nf-on06-g06-case/1</code>，由 runner 生成并冻结为 UTF-8 canonical JSON，无末尾额外换行；它是一个 evidence，不是新通用实体：

       {
         "schema":"nf-on06-g06-case/1",
         "gate_ref":{"id":"...g06-freshness","version":1,"digest":"sha256:<D definition_digest>"},
         "subject":{"kind":"g06-freshness-input/1","digest":"sha256:<S>"},
         "inputs":{
           "head":{"object_format":"sha1","oid":"<完整 HEAD>"},
           "files":[{"path":"...","body_b64":"<该文件原始 bytes 的 base64>"}, ...按 path 升序三项]
         },
         "evaluator":{"raw_sha256":"sha256:8138..."},
         "observed":{"exit_code":1,"stdout_b64":"<原样 stdout bytes 的 base64>","stderr_b64":"<原样 stderr bytes 的 base64>"}
       }

   <code>body_b64/stdout_b64/stderr_b64</code> 只为可逆封装原始字节，按标准 base64；解码后必须逐字节验证 §2 manifest。bundle 不放 attempt_id、时间戳、日志路径或临时目录，故同输入同输出会内容寻址复用；若某次结果/原始输出不同，就是另一 evidence_id → 同一 (D,S) 多个 E，按定义 CONFLICT，而非挑最新。evidence_id 是这份实际 bundle 原始字节的 raw SHA-256，**不预先用输入摘要或打印值推测**。evidence.recorded 的 body 依 ON-04，写该 id/bytes_digest/byte_length/media_type/captured_at/producer/about=[S]/run_id=本次 R/native_refs；如无 canonical Run 不得伪造。
5. **追加 run.closed。** R 写 <code>subject=S</code>、<code>procedure/plan</code> 引用、executor、input digests、真实起止、termination、exit_code、evidence_refs=[ev_case]、run_digest；重跑另 mint。exit 1（ freshness 判据不满足）仍可以是 <code>termination=completed</code> 的一次完成尝试；completed 仅“跑到了定义终点”，**不等于 PASS**。崩溃/被杀未完成则 failed/interrupted/cancelled，不能给通过裁决。入口按 ON-04 校验 expected seq/head、幂等和 writer 权限；返回 seq、entry_digest、head、ledger_digest 回执。

本轮真实快照的 did 预期原料就是 §2.2 的 exit=1/ok=false；目前尚未生成 canonical R 和 ev_case，不能声称已有。

### 4.3 审计 was：只裁决，不再造事实

授权 auditor 读取已校验的 ledger 前缀、authority/D、ev_case、R，按下列顺序登记一条 <code>adjudication.recorded</code>。它不修改旧字节、不刷新 GATES、不自己写 Gate/Release：

1. 解引用 D 与 evaluator，核对版本、完整 definition_digest、脚本 raw hash、输出映射；D 的 evidence_policy 选定唯一 E=[ev_case]。若 E 或 evaluator 正文字节缺失/不可读 → UNKNOWN，不猜。
2. 校验 evidence id=raw SHA-256、byte_length、规范 payload、media type；解码 inputs 再算 S 必须与 evidence.about/裁决 subject/查询 S 的 kind+digest 完全一致；R.subject=S 且 completed、exit 对得上、evidence_refs 含该 ev、run_digest 重算对。任何改字节/改 subject 绑定 → CONFLICT，不采用。
3. 用捕获的 HEAD/三份原始 bytes 独立运行现有 <code>evaluate</code>/同样判定程序（固定脚本 hash），核对原生输出；不是相信 bundle 的 observed 文本。原生 tuple 映射为 §3.2。若记录 outcome 与复算不符、adjudicator 未授权、procedure 不匹配 → 该裁决不可准入，当前 tuple CONFLICT。
4. 写 A：<code>gate_ref</code> 三件套(id,version,digest)、<code>subject=S</code>、<code>evidence_set=[ev_case]</code>、<code>evidence_set_digest</code>、<code>procedure/evaluator digest</code>、<code>outcome ∈ {pass,fail,error}</code>、<code>native_verdict</code>、<code>run_refs</code>、<code>adjudicator</code>、<code>observed_at</code>、<code>derivation</code>；id/digest 按表算。A 是已登记 was；不是新 canonical 类。它不会被写进 GATES 或 D。

对本冻结 S0，授权审计的预期裁定是 <code>outcome=fail</code>、native 为 exit1/ok=false 的两个 stale/freshness issue，随后 canonical state=FAIL。若审计者尚未写这条，不能抢先显示 FAIL；若拿旧 a119 的 GATES/SELF_AUDIT 内部自报蓝绿来写 PASS，则与复算不符，应 CONFLICT。之前对别的 subject 或别的定义的有效记录，不产生对本 S0 的肯定依据。

### 4.4 从 ledger 唯一推导七状态，以及本 slice 的覆盖 [S]

**顺序：账本前缀 L → authority/D → 当前 typed S → 唯一 E → 候选裁决集合 C（不是投票）→ 状态。** 无状态事件；查询也不写回。采用 ON-04 §6.2 的收紧规则，并把无本例的/未实现输入一律 fail-closed：

1. 校验 L 的 seq 1..N、prev、entry_digest、schema、kind、body、writer、ledger/head 摘要；非法/缺条/未知 kind → **CONFLICT(LEDGER_INVALID)**。只接受已校验前缀；不截掉坏尾。
2. 从 authority 取此固定 gate 的 active D：没有 → UNKNOWN(NO_ACTIVE_DEFINITION)；不同 digest 多 active → CONFLICT(MULTIPLE_ACTIVE_DEFINITIONS)。选定的 D 必须重算到 pin；查询 kind 不匹配 → UNKNOWN(SUBJECT_KIND_MISMATCH)。本 slice 只有一个 D v1；若真实定义的 digest 变了，旧裁决不自动适用。
3. 按 evidence_policy 选 E：没有合法 case → UNKNOWN(NO_EVIDENCE_SET)；同一 (D,S) 多个不同 case → CONFLICT(AMBIGUOUS_EVIDENCE_SET)。唯一 E 进入候选；不按 captured_at/recorded_at/seq 任取“最近一份”。
4. 取 C=所有 <code>adjudication.recorded</code> 且未撤回（本 slice 无撤回种类，故无撤回分支），gate_ref 三元组=当前 D、subject 等于 S、evidence_set/摘要等于 E 的记录。若记录只是针对旧 D 版本或无关 subject，不属于当前 C。
5. 对 C 中每条做 §4.3 准入和复算。E 或 evaluator 不可用 → **UNKNOWN**；证据/摘要不一致、gate_ref 同 id/version 但 definition_digest 不符、subject 绑定错、run 缺/不一致、未授权、outcome 与复算不符 → **CONFLICT**。同 tuple 不同 outcome 即使有 supersedes 也 CONFLICT(CONTRADICTORY_ADJUDICATIONS)，不选最后一条；多个核验一致的同 outcome 只算同一结论。
6. C 非空且一致：pass→**PASS**，fail→**FAIL**，error→**ERROR**。ERROR 是执行器明确报错后按定义裁出的 outcome。**WARN 虽在通用七状态词汇中，但 D v1 无原生→warn 映射，合法结果不会产生 WARN；若有人写 outcome=warn 或伪造 native，则映射/复算不符 → CONFLICT，不显示 WARN、更不 PASS。**
7. C 为空：若存在同一 D、可准入且针对**另一个** subject 的有效裁决 → **STALE(SUBJECT_CHANGED, prior_subject=S_old)**；若只有同 D 同 S 不同 E 的合法记录 → UNKNOWN(EVIDENCE_SET_CHANGED)；否则 → UNKNOWN(NO_ADJUDICATION 或 NO_ADJUDICATION_CURRENT_DEFINITION)。STALE 仅由 subject 变触发，定义变化是 UNKNOWN，不是 STALE。

| 七状态 | 本 slice v1 是否可合法产生 | 触发/阻断 |
|---|---|---|
| PASS | 是（夹具/真正 fresh 且一致的输入） | 唯一有效裁决 pass，证据/程序复算一致；只对 basis 内 D+S+前缀有效，才 eligible |
| FAIL | 是；对本次真实 S0 若完成裁决的预期结果 | 唯一有效裁决 fail；阻断；本次 G-06 原生问题正是此 |
| WARN | 否；无定义映射 | 合法记录不可得；伪 warn 属 CONFLICT；策略也永不将其当 PASS |
| ERROR | 是 | evaluator exit 2 等明确按定义报错，由审计裁定 error；阻断 |
| UNKNOWN | 是 | 无 D/E/A、证据或 evaluator 不可用、同主体换 E 等；不可放行 |
| STALE | 是 | 当前 S 无本 tuple 裁决，但同一 D 有对旧主体可准入裁决；不是“旧绿仍然有效” |
| CONFLICT | 是 | 账本/字节/摘要/授权/复算矛盾、多 active、多个 E、相反裁决；必须修因，绝不择一通过 |

注意原生工具自己打印的“stale”字样和 canonical STALE 是两层：实际 HEAD c682 下，报告 head=a119 的**这次 raw 判据**是 exit1/ok=false，若对 S0 正确登记裁决则为 FAIL（因为该谓词确实不成立）；没有旧主体的合格裁决不能自动给 STALE。只有先有对某 S_old 的合法裁决，后来查询另一个 S_new 且 C 空，才是 STALE。无账本时更不能叫 FAIL，应是 UNKNOWN。

**唯一性不是“客观真值已证明”。** 固定 L 前缀、authority 快照、S 后，每一步是确定性函数/有限集合；同 tuple 的所有有效裁决必须同结果，矛盾显式 CONFLICT；不比较墙钟、不取最新、不做“多票”。改 UI 文案/JSON 缩进/重复打印不改变 raw-evidence identity 或状态；改 subject 或 D digest 是新 basis。哈希链不防能整体重写并重算链的本地管理员，需外部见证，本 slice 不声称能防；唯一性只相对于所钉权威快照和完整前缀。

### 4.5 阻断式 Release 决定与派生资格 [S]

- <code>eligibility_now</code> 由 state 派生：PASS→eligible；STALE→stale；UNKNOWN→incomplete/unknown；FAIL/WARN/ERROR→blocked；CONFLICT→blocked 且 integrity failure。**只有 eligible 时具名 release owner 才可追加 <code>decision="released"</code>；其余仅可/必须 withheld；本 slice 永不默认 release。**
- 记录最小字段：<code>release_id="release:on06-g06-rehearsal:1"</code>、scope/version 的演练标识、<code>subject=S</code>、<code>policy_ref</code>(id/version/digest)、<code>evidence_refs=[ev_case]</code>、<code>adjudication_refs=[{id:A.id,digest:A.adjudication_digest}]</code>、<code>decision=withheld|released</code>、<code>decided_by=真实具名授权人</code>、<code>decided_at</code>、<code>reason</code>、<code>release_digest</code>。这是一个 slice-local 演练决定；ON-04 通用 Release 的 artifact_set_digest 对“没有产品产物被发布”的演练不适用/显式 null，并且绝不能被产品发布消费。全局 scope/版本真源仍 [?]。
- 本次真实 S0 若完成审计，预期状态 FAIL → eligibility blocked；正确动作是 withheld（由授权人实际记录；本报告不代签，也不伪造 decided_by/digest）。即使有人越权写 released，读侧以同 subject 的 FAIL 判该决定非法，不把 gate 改 PASS，不显示为已放行。
- Release 是定义层治理/授权，不是 was。Append 一个 release 不改前面的裁决/证据；后续查询由同 ledger 前缀解释，若 policy/版本不认仍 fail-closed。重跑得到新 subject 是新决策，不复用旧资格。

### 4.6 全部消费者只读同一个派生视图

核心查询返回共同 payload：<code>schema=nf-on06-state-view/1</code>、ledger_id、**prefix{seq,head_digest,ledger_digest}**、<code>authority_digest</code>、gate_ref 三元组、subject S、evidence_set(+digest)、有效 run/adjudication ids、state、可选 outcome/native/verdict、reason_code、prior_subject、eligibility_now；用该 payload（去读取时刻/消费者名）的 canonical bytes 计算 <code>view_digest</code>。每个读面包一层 <code>{consumer, read_at, view_digest, view}</code>；CLI/UI/audit 必须比较完整 view_digest，不只比较中文字符串。UI 不自行读 GATES 拼状态、CLI 不重算另一套 freshness、audit 不查另一个“最近”字段；显示层没有写通路。缓存只能带同一 basis+view_digest，basis 一变必须重查。

## 5. 验收命令与预期

> 本节 <code>scripts/on06_slice.py</code>、<code>ui-probe</code> 等是**要求实现者提供的目标验收入口，本任务没有创建它们**；本报告唯一实际运行的是 §2 的现有只读命令。接口命令行名字可由实现调整，但字段、fail-closed 和等价断言不可省。所有验收在隔离临时工作目录/新 slice 账本进行，不改生产文件、不触发真实 Release。

### 5.1 当前可跑的原料复核 [E，非 canonical was]

~~~text
# PowerShell；不改任何生产文件
git rev-parse HEAD
python scripts/windows_gates_freshness.py --check --json
echo "exit=$LASTEXITCODE"
~~~

在 §2 快照 exit=1、ok=false、两条 stale。这个命令只证明 raw did/证据来源，不产出 canonical state。若 HEAD/文件已变，重新捕获并算新 S0；不可期待旧值永久相等。

### 5.2 实施后的同 state 查询与比较 [S，目标命令]

在隔离的临时 store（记录账本 JSONL、content-addressed blobs、冻结 D/authority）中，ingest/accept 驱动程序必须先只读捕获 S0、用现有脚本执行；然后**由另一被授权 auditor 角色**重放并登记 A，不能由 runner 自裁。之后执行：

~~~text
python scripts/on06_slice.py state --store <tmp>/on06 --subject-file <tmp>/S0.json --consumer cli --json > <tmp>/cli.json

python scripts/on06_slice.py audit --store <tmp>/on06 --subject-file <tmp>/S0.json --json > <tmp>/audit.json

python scripts/on06_slice.py ui-probe --store <tmp>/on06 --subject-file <tmp>/S0.json --json > <tmp>/ui.json

python scripts/on06_slice.py compare --cli <tmp>/cli.json --audit <tmp>/audit.json --ui <tmp>/ui.json --expect-state FAIL --expect-eligibility blocked --require-equal-view-digest
~~~

- <code>state --consumer cli</code> 只调用共同 read model，输出带完整 view_digest。
- <code>audit</code> 从原始账本/authority/bytes 独立重放（重算 prefix、所有引用、subject、evaluate、授权、outcome），输出同一 schema 的视图与 view_digest；不可只读 CLI 缓存/最后一条日志。若重算不一致，它必须报 integrity failure，不能挑一个绿。
- <code>ui-probe</code> 必须驱动实际 NF Studio 的只读 G-06 展示控件（或与生产 UI 共用的 view model），记录它实际绑定的 state/view_digest 与可观察标签/可用性；不能用 CLI 输出伪装成 UI、也不能用截图文字代替读同一 view model 的事实。UI 至少显示简体中文“FAIL／阻断”（或对应状态词）及可追溯的账本 seq/视图摘要，不得写“已通过”或“可发布”。实现可用现成 UIA/驱动套件取证，但没有绿色截图本身不算验收。
- <code>compare</code> 断言三者完整 view_digest、state、gate_ref、subject、eligibility 一致；本次真实 S0 的预期 exit 0 的汇总至少包含 <code>state:"FAIL"</code>、<code>eligibility_now:"blocked"</code>、<code>consumers:["cli","ui","audit"]</code>、同一 <code>view_digest:"sha256:<由真实 view 算出>"</code>，并应显示原始 run exit=1。实际 view_digest 由本次记录决定，报告不预造。未登记裁决的冷启动对照必须全是 UNKNOWN(NO_ADJUDICATION)，不是 FAIL。
- 另有一个纯测试入口 <code>python scripts/on06_slice.py acceptance --root D:/NinFenz --workdir &lt;tmp&gt; --json</code> 应在隔离夹具中跑下面矩阵并返回 ok。它不得改生产 GATES/SELF_AUDIT 或写真实 Release。

### 5.3 验收矩阵（至少覆盖）

| 场景 | 预期 canonical state / Release | 关键断言 |
|---|---|---|
| 冷启动，无 entry/adjudication | UNKNOWN(NO_ADJUDICATION)；非 eligible | 没人能拿旧绿或空账本显示 PASS；UI/CLI/audit 同 UNKNOWN |
| 当前 S0：真实只读运行+合法裁决 | FAIL；blocked；授权人可 withheld | 原始 exit1、ok=false；A.outcome=fail；三 consumer view_digest 同；不泄露为产品 Release |
| 假设的全套匹配输入夹具 | PASS；eligible | 只有经授权人另行追加 released 才可有 released；自动化不自行放行；不得把此夹具说成当前仓库绿 |
| 故意把 evaluator 返回 ok=true/issues=[] 的合法夹具 | PASS 只对该夹具 S,D | 改生产叙述/重复打印不改变 state；新 S 无旧裁决则 STALE/UNKNOWN |
| evaluator 明确不可解析输入（exit2 夹具） | ERROR；blocked | 不降格为 PASS；不把评测器运行错误自动当 PASS |
| 任选反例 1/2/3（§6） | 分别 STALE/CONFLICT(或 UNKNOWN)/UNKNOWN；全部非 PASS | 退出码不得为“可放行”，compare 不得把不同 state 当一致 |
| 同一 tuple 两份相反有效裁决/篡改字节 | CONFLICT；blocked | 不按 seq/时间投票；旧记录保留、不可改绿 |

命令不存在的现状不构成本次交付失败：本次任务是规格报告。但未来实现若拿不出上述可重复的比较证据，不得宣称 slice 已实施或通过验收。

## 6. 三个必须失败的反例

### 反例 1：stale subject（旧结论不得冒充当前）

- **夹具：** S_old 有一次可准入的 G-06@1 裁决 outcome=pass（例如旧的真正匹配夹具）。随后提交/三份输入字节变化得到 S_new，不再有针对 S_new 的裁决；当前查询 S_new。
- **结果：** C 为空，但存在同 D 对旧主体 S_old 的有效裁决 → **STALE(SUBJECT_CHANGED)**，view.prior_subject=S_old；eligibility=stale，绝不能 released。旧 PASS 对 S_old 仍为历史事实、字节保留；只因“以前通过”或墙钟未过期就用于 S_new 均非法。若 S_new 后来也完成独立新 run/A，才由它的状态决定，旧条不更新。
- **常见误判：** 直接把 GATES 的旧 a119 显示成当前 c682 的 PASS；或把工具文本 “stale” 当成了已经有 canonical STALE。实际本次 raw 运行是判据失败（若登记应 FAIL）；无账本时 UNKNOWN。三词不可互借。

### 反例 2：gate digest mismatch（定义换了，旧裁决不续命）

- **夹具 A（同版本被换内容）：** 当前 D 声明 id=gate:windows-iade:g06-freshness,version=1,digest=d_real；一条裁决却写同 id/version、digest=d_old≠d_real，或 evidence gate_ref.digest/ evaluator raw hash 与 D 不匹配。→ **CONFLICT（DEFINITION/EVALUATOR DIGEST MISMATCH；INADMISSIBLE_ADJUDICATION）**，不是 PASS、不采用该裁决。
- **夹具 B（合法升版）：** owner 冻结 D@2 新 digest，旧的 D@1 PASS 仍历史有效。对当前 D@2 查询无新裁决 → **UNKNOWN(NO_ADJUDICATION_CURRENT_DEFINITION)**（定义变不是 subject 变，所以不 STALE）；须新证据、新裁决，旧 definition_digest 不得被截断或复用。无论 A/B，release 阻断；不能编辑旧裁决改 digest 或把旧 PASS 当新谓词的结论。只改 D 的文字而不生成新版本/摘要，同样破坏引用完整性。

### 反例 3：missing evidence（缺证据永不默认通过）

- **夹具 A（登记存在、blob 被删/不可读）：** 某裁决声称 outcome=pass、evidence_set=[ev_case]，evidence.recorded 也在，但内容寻址 blob 不可读或 evaluator 正文缺失 → **UNKNOWN(EVIDENCE_OR_EVALUATOR_UNAVAILABLE)**，不得把缺失当空/默认 pass。eligibility incomplete/not eligible，不得 released。
- **夹具 B（字节存在但与声称摘要不符）：** 删除后重写一字节、用旧 ev id 引用；raw SHA-256 不符 → **CONFLICT(EVIDENCE_INTEGRITY_INVALID)** 并保留/报告损坏事实，绝不“修回”原 evidence。夹具 C（根本没有登记/没有裁决）→ UNKNOWN(NO_EVIDENCE_SET/NO_ADJUDICATION)。三种都非 PASS，均不能靠 risk accepted、旧 GATES 的绿、Timeline done 或手工写 expected PASS 越过。
- **正解：** 以同一 D、同一 S 重新合法捕获并留下新字节/新裁决；不能补写从未发生的 Run，也不能把旧报告重排后继续用旧摘要。

## 7. 实施缺口、限制与交付边界

### 7.1 做了什么 [E]

只读 ON-01..05 全文（结论、字段、七状态、typed SubjectRef、缺口语义）；只读 <code>scripts/windows_gates_freshness.py</code>、<code>app/version.properties</code>、<code>protocol/release_policy.json</code>；只读查看当前 git 状态、HEAD、四个输入文件的原始 SHA-256，并运行现有只读 freshness。核对了真实 HEAD 与两份报告 head 的冲突和 exit1；按本文定义算出一次 S0 校验向量。唯一写入为本报告。

### 7.2 遗留（实现前/后）

- 本任务没有实现任何 runner/adapter/ledger ingestor/推导器/query CLI/NF Studio UI/自动化 harness；没有创建 D 的物理 body 或 authority，没有写下任何 R/E/A/Release，更没有 commit/reset。报告中的目标命令与预期输出均标注为 [S]，不是现状。
- 实现所需的最小新增由切片拥有：冻结 D/C0/policy 的 README 文件级定义或记录、只读捕获与 case bundle 适配器、单序列 append/验证能力、独立审计重放、共同 read model、一个只读 UI 控件/探测接口、夹具。需作者指定具名授权 owner/auditor 后才生产使用；本报告不授予权限。
- 全局未决继续未决：全局 gate 命名/生命周期、真实 nf-contract/1 批准、真实 Release scope/版本面、角色认证与职责分离强度、通用 git-worktree 捕获、撤回/撤销、旧报告是否人工回溯裁决、外部 witness、TTL。这里只是对单个 slice 选定局部口径，不把它们冒充已解决。
- 实际快照会移动；任何读者需重新运行 §5.1 及重算 S。完成实现后验收必须真实执行 §5.2/5.3 并保留结果；本报告不能代替那些执行。

### 7.3 与上游的偏差/收敛（明确记下）

1. **Subject 从 ON-01 的“提交快照”口径收紧为 slice-local typed 输入清单。** 它既覆盖真实 dirty 的 GATES/SELF_AUDIT 字节，也不谎称是通用 git-worktree。原因：ON-05 的通用捕获未实现，而只看 HEAD 会漏掉实际判据读取的字节；不把裸 OID 当 digest。
2. **沿用 ON-04 的账本信封/哈希公式/七状态/“全部有效裁决须一致、重算不等为 CONFLICT、STALE 只由主体变化”**，但本 slice 的 v1 只允许四种记录，无撤回事件、无状态字段、无通用库承诺；唯一 evidence 是 case bundle，WARN 无合法映射。目的是最小可验收，不缩减为永真。
3. **Release 是隔离演练、阻断导向。** 不创建会与产品发布混淆的真实 release id/决定；权限层输出 withheld/blocked，未来若扩展真实产品 Release 须另由 owner 接政策与 artifact 集合，不在本 slice 假完成。
4. ON-01 所述“旧结果自动降为过期/需刷新”在本规格精确为：查询时派生 STALE（有旧主体有效裁决时）或 UNKNOWN（无有效依据时），**从不写回旧报告，也从不成为 PASS**。
