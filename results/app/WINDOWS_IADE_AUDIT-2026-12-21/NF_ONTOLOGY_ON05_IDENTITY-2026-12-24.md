# NF 本体 · ON-05 跨层身份引用：id / version / digest 同一真源（草案）

> 性质：**设计提案，不是已批准 schema、不是实施、不是新真源**。不改生产代码/schema、GATES、baseline、tests list；不 commit、不 reset。本文是唯一落盘件。
> 文件名日期 2026-12-24；实际读取/落盘 2026-12-25 00:20–00:34 +08:00。Timeline：tree=tree-89b8fc11482685fa；task=onto-ledger-identity（来自 lead 指派；仓库内无此 tree/task 对象）。仓库 D:/NinFenz；快照 HEAD 86d6532f240d0021e1f677f535b9923155b07ed6；工作区已有并行会话改动（GATES/SELF_AUDIT 及大量 XAML 等），非本任务产生。
> 图例：[E]＝仓内文件/字段/本次只读实测；[P]＝本报告提议（尚未存在）；[?]＝未决，须作者裁决。除引用既有字段外，文中 id、字段、公式、kind 都是提案语义。

## 0. 一页结论

1. 跨层不能靠“同一个对象名”或“同一个版本号”相互认同。必须分清四件事：**逻辑身份 id**、**版本/修订 version**、**本记录的规范摘要 record_digest**、**它所指向/判断的主体的摘要 subject_digest**。身份稳定，内容由摘要钉住，状态由观察派生（ON-02 R1–R7、ON-03）。
2. 本报告把 ON-02 的裸 <code>subject_digest</code> 收紧为 **typed SubjectRef <code>{kind, digest}</code>**：先声明粒度，再比较 digest。没有 kind 的 digest 不能跨层比较；<code>git-commit</code>（干净提交）与 <code>git-worktree</code>（工作树实际字节）不是同一个主体 [P]。
3. 跨层传播的是**同一个 SubjectRef 的完整 kind+digest**：contract 的 artifact subject → gate 定义的 applicable subject 类型 → run.subject → evidence.about[] → adjudication.subject → release.subject。每一层的 record_digest 各不相同，不能拿来当 subject；层间不得二次哈希、不得截断前缀、不得换 kind 重算后冒充相同。
4. 引用一律钉 <code>{id, version（该 class 需要时）, digest}</code>，digest 为完整 <code>sha256:&lt;64 小写 hex&gt;</code>；不隐式取最新，不接受只给 id 的跨层引用。未知 id/版本/摘要不符 → fail-closed，不猜测。ON-02 的 <code>@definition_digest12</code>、<code>@commit12</code> 截断方案在本报告被修订（§9）。
5. 同 id 异内容、同 id/version 异 digest、重试、跨版本：见 §8。总原则是 **same identity + same digest → 幂等；same id/version + different digest → CONFLICT 拒绝覆盖；新内容 → 新记录/新版本，旧记录仍可寻址；重跑/重试是新 attempt**。
6. subject 改变（或无法按定义重算当前 subject）只产生**查询时的派生 freshness**：gate 观察按 ON-04 得 STALE/UNKNOWN（STALE 仅当有同一 D 对旧 subject 的有效裁决）；release/contract/unit 的 pin 关系显示「旧摘要不是当前」，但旧记录永不改、历史仍可查。subject 改回原摘要、且定义/证据集不变时，旧观察可重新适用（有 TTL 等策略则另行定义）。
7. 仍未有 canonical 实例；所有公式/字段为 [P]。需作者裁决的最大项：subject 粒度与捕获算法（尤其工作树/未提交改动）、gate version/definition_digest、Contract 的 artifact 类型映射、release 的 scope/version/决定权限、writer/authority。

## 1. 共用记法与统一引用形状

### 1.1 规范字节与摘要 [P]

沿用 <code>app/docs/CONTRACT.md</code> §2 的 <code>nf-canonical/1</code> [E]：UTF-8 无 BOM、无浮点、键按码点排序、紧凑分隔、最小转义。记 <code>canon(x)</code> 为规范 JSON 字节；<code>H(domain, bytes) = "sha256:" + hex(SHA256(UTF8(domain) || 0x00 || bytes))</code>（与 ON-04 §2.3 相同）。**存储的事实字节**（如 evidence 原始字节）的摘要是 raw SHA-256，不加 domain；用于标识“内容对象”的记录/主体摘要按各自 domain 计算。新字段摘要统一带算法前缀 <code>sha256:&lt;64 小写 hex&gt;</code>；旧字段的裸 64hex 及 git OID 是 legacy 表示，只在适配边界处理（§5）。

### 1.2 四类摘要不可混用 [P]

| 名字 | 回答什么 | 例子（全为 [P] 形态） |
|---|---|---|
| <code>id</code> | 这是哪一个逻辑对象/哪一次发生 | <code>unit:module:M00</code>、<code>contract:nf:…</code>、<code>gate:verify:check01</code>、<code>run:run-gates:&lt;attempt&gt;</code>、<code>ev:sha256:&lt;hex&gt;</code>、<code>release:windows:0.4.0-preview.2</code> |
| <code>version</code> | 原生/治理的版本或修订；不是所有 class 都有 | contract 整数；gate 修订整数（[P]）；release 的 scope 版本值；unit 可选 native_version；run/evidence 无 version |
| <code>record_digest</code>/<code>content_digest</code>/<code>definition_digest</code>/<code>run_digest</code>/<code>release_digest</code> | 被引用对象自身内容快照的摘要 | 各自公式见 §3；共同点：钉住“这份记录/定义/内容”，不是它所说的主体 |
| <code>subject_digest</code>（在 SubjectRef 内） | 被观察/被约束/被判断的**主体**的摘要 | <code>{kind:"git-worktree/1", digest:"sha256:…"}</code>；contract 的 artifact、run 的在跑对象、evidence 的 about、adjudication 的 subject、release 的 subject |

- 对可版本化的对象，跨层引用形状 [P]：<code>ObjectRef = {id, version, digest}</code>（digest 是对象自己的 record/definition digest）。对无 version 语义的 run/evidence，引用为 <code>{id, digest}</code>；unit 无原生版本时也以 <code>{id, digest}</code>，不得编造 version。digest 必填、完整、与 id 前缀所指 class 匹配。
- **不用同一字段承载两种摘要**：<code>definition_digest</code> 不能当 subject_digest；<code>evidence_id</code>/<code>artifact_set_digest</code> 也不能任意当 subject_digest。公共 JSON 里凡是判断主体，必须是带 kind 的 SubjectRef。

### 1.3 SubjectRef [P]

~~~json
{"kind": "git-worktree/1", "digest": "sha256:<64 hex>"}
~~~

- <code>kind</code> 是封闭词表 + 版本号，定义摘要算法及其捕获口径（§2）；<code>digest</code> 是在该 kind 下算出的摘要。两者成对比较；<code>SubjectRef</code> 相等 ⇔ kind 和 digest 都逐字节相等。<code>record/1</code> 还需 <code>record_class</code>（unit/contract/gate/run/release）作为 kind 的一部分条件。
- 在账本/报告中若需要单字段，可把整个 ref 记作 <code>subject</code>；若只写文本 <code>subject_digest=sha256:…</code>，旁边必须有 <code>subject_kind</code>，且显示层不得把它与其它 kind 合并。ON-04 的 <code>adjudication.subject</code>、<code>run.subject</code>、<code>evidence.about[]</code> 都使用 SubjectRef。

## 2. subject_digest 的粒度定义（本报告的核心修订）

### 2.1 首版候选 kind 词表 [P]

| kind | 覆盖什么 | manifest / digest 规则 | 什么时候变 |
|---|---|---|---|
| <code>file/1</code> | 单个文件的精确字节 | digest = <code>H("nf-subject/1:file/1", raw_file_bytes)</code>（这是 subject 摘要，不等同于 ev 的 raw SHA-256） | 任一字节变；不随路径变（路径在引用处） |
| <code>tree/1</code> | 一组以路径命名的文件快照 | manifest=canonical([{path, sha256, size}])，按 path 升序；sha256=文件原始字节 SHA-256 的小写 hex（或 <code>sha256:</code> 前缀，须冻结一种）；digest=H("nf-subject/1:tree/1", manifest) | 任一成员字节/路径/大小变，增删文件 |
| <code>artifact-set/1</code> | 一组以 artifact 名称命名的发布物/产物 | manifest=canonical([{name, digest, size?, media_type?}])，按 name 升序；digest=H("nf-subject/1:artifact-set/1", manifest) | 任一 artifact 字节/名称/集合变 |
| <code>git-commit/1</code> | 一个 git 提交的对象内容（干净提交树） | manifest=canonical({repo_id, object_format, commit:完整 40/64 小写 OID})；digest=H("nf-subject/1:git-commit/1", manifest) | commit OID、repo_id/object_format 变；**不覆盖工作区未提交改动** |
| <code>git-worktree/1</code> | 提交 + 工作区实际字节的捕获（本地 gate/未提交工作） | manifest=canonical({repo_id, base_commit, object_format, tree:{kind:"tree/1",digest:…}, capture:"nf-worktree-capture/1"})；其中 tree 覆盖按 capture 口径纳入的所有文件（含未提交/未跟踪） | 任一被纳入文件字节/路径、base commit、capture 口径变（口径变应升 kind/新 capture 版本） |
| <code>record/1</code> + <code>record_class</code> | 一个已定义的规范记录本身（unit/contract/gate/run/release） | digest 直接等于该记录的 content/record/definition/run/release digest；不再次哈希 | 该记录内容变（新摘要/新版本） |
| <code>bundle/1</code> | 多个 SubjectRef 的组合（如 commit + artifact-set） | manifest=canonical({members:[SubjectRef…]})，按 (kind, record_class?, digest) 排序并去重；digest=H("nf-subject/1:bundle/1", manifest) | 任一成员或成员集合变 |

- 这些 kind 名/公式是 [P] 提案，尚无实现。新增 kind、升级捕获算法必须显式升版本号；不同版本 kind 不可比较、不可自动换算。
- <code>tree/1</code> 的条目摘要是否要与现有 CONTRACT 的 <code>{path,sha256,size}</code> 完全一致、是否带 <code>sha256:</code> 前缀，要与现有 <code>nf-canonical/1</code> 树摘要对齐后再冻结 [?]；本报告不声称现在能算。
- <code>git-commit/1</code> 的 <code>repo_id</code> 如何规范（remote URL/本地仓库名）未定 [?]；若纳入 repo_id，同一 commit 在不同 repo 会产生不同 subject digest（通常更安全，但需 owner 确认）。
- <code>git-worktree/1</code> 的 <code>nf-worktree-capture/1</code> 目前<b>不存在</b>；需 owner 定义纳入范围（tracked 实际字节？untracked 是否含？忽略规则、子模块、symlink、换行/编码、构建产物排除）和算法 [P/?]。没有该捕获算法，不能靠 git HEAD 声称覆盖了脏工作树。

### 2.2 粒度规则（不是“一个 sha256 走天下”）

1. gate 定义必须声明 <code>applicable_subject.kind</code>（以及可选范围约束，如 path 前缀/排除项）。查询时只接受该 kind 的 SubjectRef；kind 不同 → UNKNOWN，不做隐式换算。
2. **默认建议 [P]**：本地 pre-commit/未提交工作区的 gate 用 <code>git-worktree/1</code>；对已提交 commit 的历史审计可用 <code>git-commit/1</code>，但必须明说它不覆盖工作树；release 若同时要求 commit 与可分发产物，用 <code>bundle/1</code> 把 git-commit 与 artifact-set 组合为同一个 subject（或由 policy 定义另一个原子 subject；不要用两个互不关联的摘要来冒充同一个）。最终默认由作者裁决 [?]。
3. 旧 GATES 的 <code>head</code> 是 git commit OID（40 hex）[E]，不是 SubjectRef。适配时只能构造 <code>git-commit/1</code> 的 manifest 再算 subject digest；不能把它直接当 <code>sha256:…</code>，更不能当成 <code>git-worktree/1</code>。旧 GATES 还对当前脏工作区没有任何可证明覆盖 → 对当前工作树查询不能据此说通过。
4. evidence 的 <code>about[]</code> 可以有多个 SubjectRef；用于某条裁决时至少一个与裁决的 subject 完全相等（ON-03 §7.3）。不要用 evidence_id 代替 subject_digest。
5. Contract 的 <code>artifact.kind</code>（既有 <code>doc|data|code|package</code>）到 SubjectRef.kind 的映射未定 [?]；在映射冻结前，现有 nf-contract 记录不能自动加入新账本的主体链（保持 UNKNOWN）。若把 artifact 理解为文件/树/产物集，必须由 policy 明示映射，不能凭 kind 名猜。

## 3. 六类对象的 id / version / digest

以下除特别标注 E 外都是 [P]；没有一条现状记录已满足完整 canonical 实例。

### 3.1 unit

- **id**：<code>unit:&lt;kind&gt;:&lt;native_id&gt;</code>，kind 首版闭集 <code>{module, pipeline, asset, package}</code>；native_id 原样保留，不用路径/显示名/层位。ID 稳定、不复用。
- **version**：仅 <code>native_version</code>（原生确有才写：asset/package 等）；module 无独立版本（<code>machine_contract.schema="1"</code> 不是 unit 版本）[E/ON-02]。没有就是不写，不编造。
- **digest**：<code>content_digest = H("nf-unit/1:content", S_unit_bytes)</code>；<code>S_unit_bytes</code> 是该 kind 的权威原生快照字节，由具名、版本化的抽取口径选样。候选 [P]：module=04 模块文档全文 bytes；asset=05 台账中条目对应的 canonical JSON；package=community/*/protocol.yaml bytes；pipeline=03 文件 bytes。抽取口径未定 [?]；<b>不要</b>把 HTML/投影摘要冒充原生快照。
- **subject**：unit 是定义/生产单元，不是被 gate 判断的主体（若某 gate 确实判断 unit 记录本身，用 <code>record/1 record_class=unit</code> 的 SubjectRef）。unit 的 <code>content_digest</code> 与其它层的 <code>subject_digest</code> 不互换。
- **引用**：<code>{id, digest}</code>（有 native_version 则带）。lifecycle/registration/mount/conformance 是不同轴，不进 id/digest 字段（ON-02 U3/U4）。

### 3.2 contract

- **id**：<code>contract:&lt;nf-id&gt;</code>（nf-id 沿用现有 <code>nf:…</code> 命名空间）；若显示为 <code>contract:&lt;nf-id&gt;@&lt;version&gt;</code>，<code>@</code> 只是人读缩写，存储引用必须拆成 id/version/digest 三字段。
- **version**：既有整数（≥1）[E <code>protocol/production/contract.schema.json</code>]；新版本递增。是否状态迁移也 bump version 仍未决（ON-02 Q-02）。
- **record_digest**：<code>H("nf-contract/1:record", canon(contract JSON 去掉派生摘要字段))</code> [P]；现有 schema 没有 <code>record_digest</code> 字段，若未来落 schema 属新版本；当前只有夹具实例，无真实生产实例 [E/ON-02]。
- **subject**：既有 <code>artifact</code> 指向被约束对象；其 <code>artifact.digest</code> 要规范化成 policy 规定的 SubjectRef（kind+digest），<code>artifact.kind</code> 映射见 §2.2 第 5 条 [?]。约束/acceptance/evidence 的 ref 建议全部带 digest（现状 schema 的 ref 只 required id，digest 可选 → 缺口 [E]）；缺 digest 的旧引用 fail-closed。
- **引用**：<code>{id, version, digest=record_digest}</code>；跨版本不隐式升级。

### 3.3 gate

- **id**：<code>gate:&lt;suite&gt;:&lt;stable_name&gt;</code>。suite 与 stable_name 必须由 suite owner 给唯一命名；现有 QA0 的 <code>q0-schema-json</code> 重复两次，所以在 owner 改名/加区分符之前不能生成两个 canonical gate id [E/ON-02 Q-03]。
- **version**：本报告提议每个 stable id 用单调递增整数修订（由 suite owner 发布定义时给）[P]；现状没有 per-gate version，只有 suite 标签（verify v2.35、windows-qa gates 文件等）[E]。是否用整数/字符串/定义摘要当版本由 owner 定 [?]。
- **definition_digest**：<code>H("nf-gate/1:definition", canon(definition_body))</code>；definition_body 必须覆盖规则/阈值、适用 subject.kind、evaluator（名/版本/摘要）、verdict 原词→pass/fail/warn/error 映射、evidence_policy/选择程序 [P/ON-03]；是否包括标题/owner 等元数据由 owner 统一口径 [?]。lifecycle（active/deprecated/retired）与注册表位置不是语义定义，不进 definition_digest（否则状态变化会冒新定义）。
- **subject**：gate 是定义，没有单一 subject_digest；它有 <code>applicable_subject.kind</code>（及范围约束）。只有对具体主体裁决时才产生 observation 的 subject。
- **修订**：ON-02 的 <code>gate:&lt;suite&gt;:&lt;name&gt;@&lt;definition_digest12&gt;</code> 把摘要截断并混入 id；本报告改为稳定 id + version + 完整 definition_digest 三分离（§9）。

### 3.4 run

- **id**：<code>run:&lt;executor&gt;:&lt;attempt_id&gt;</code>；executor 是登记的稳定短名（词表未定 [?]）；attempt_id 每次尝试新生成、在同一 executor 内不复用。现有 <code>nf-run/1.run_id=plan_digest[:16]</code> 对同计划重跑会撞，不是 canonical attempt id [E/ON-02]；现有 job/ai-run/local-run 的原生 id 只进 native_refs。
- **version**：无 version；run 是一次发生，不是版本化定义。重试/补跑 = 新 run_id，可带 <code>retry_of</code>。resume 同 attempt 或新 attempt 仍未决（ON-02 Q-04）[?]。
- **run_digest**：<code>H("nf-run/1:record", canon(run_record 去掉 run_digest))</code> [P]；run_record 字段见 ON-02 §6/ON-04 §3.2。终态只写一次。
- **subject**：<code>subject = SubjectRef</code>，必须与它产出的 evidence 的 about、给它的裁决的 subject 同一 kind+digest；另带 <code>plan_digest</code>、<code>input_digests[]</code>、executor {name,version,digest}。native 检查点状态不能当 canonical 终态。
- **引用**：<code>{id, digest=run_digest}</code>；无 version。不能用报告反推一个从未持久化的 run。

### 3.5 evidence

- **id**：<code>ev:sha256:&lt;64 hex&gt;</code>，hex = 用户保存的**确切字节**的 raw SHA-256；<code>bytes_digest = "sha256:&lt;同一 hex&gt;"</code>。身份 = 字节摘要（ON-02 Q-05 的取法；与 ON-01 的规范化摘要候选不同，须 owner 确认）。
- **version**：无。改一字节即新 id；不存在 ev 的“新版本”。重新缩进/重排 JSON 的副本是另一条 evidence（新 id）。
- **about**：<code>about[]</code> 至少一个 SubjectRef；用于裁决时须含裁决 subject。证据元数据/登记见 ON-04 §3.1；注册信息也是不可变记录，无 passed/valid 状态。
- **引用**：<code>{id, digest=bytes_digest}</code> 或 ledger 中 <code>ev:…</code> 简写；原生 <code>r_*</code>/<code>brc_*</code> 等只进 native_refs，不拼成全局 id。

### 3.6 release

- **id**：本报告修订为 <code>release:&lt;scope&gt;:&lt;version&gt;</code>（稳定逻辑身份；scope 词表/版本面未定 [?]）。<b>不把 commit 或截断摘要嵌入 id</b>；commit、subject、artifactId 放在记录体与引用中。若作者希望“同一版本的不同 commit 是不同 release”，可另行规定 id 后缀，但必须用完整不可截断标识且不得与这里混淆 [?]。
- **version**：scope 自己的版本面值（字符串）；不把 pyproject 1.0.5、app/version.properties 0.4.0-preview.2、MCP 1.0.5 等不同轴捏成一个。scope/version 值由 policy 定义；现有 release_policy 缺 scope [E/ON-02 Q-06]。
- **release_digest**：<code>H("nf-release/1:record", canon(release record 去掉 release_digest))</code> [P]；一次决定一条记录。生命周期/决定追加：released/withheld → revoked/superseded（新记录），旧记录不改；stale 是派生 freshness。
- **subject**：<code>SubjectRef</code>，必须与被引用的 gate 裁决 subject 相同；若需同时封存 commit 与 artifact，用 <code>bundle/1</code>（或 policy 规定的同一原子 SubjectRef），不要放两个各自为政的 digest。另带 <code>artifact_set_digest</code>、<code>policy_ref{id,version,digest}</code>、evidence/裁决引用、具名 decided_by/decided_at/reason。若 subject 是 artifact-set/bundle，<code>artifact_set_digest</code> 必须可由记录复算并与 subject 成员一致 [? 具体拼法]。
- **引用**：<code>{id, version, digest=release_digest}</code>；引用一次具体决定记录，不只给 release_id。

## 4. 引用完整性（referential integrity）

1. **每条跨对象引用都钉** <code>{id, version(如该 class 有), digest}</code>；id 前缀必须与期望 class 相符。缺 version（该有）或 digest → 解析失败；不使用路径/显示名/摘要前缀/裸文件名替代。
2. **解析到唯一记录**：每个 (class,id,version) 至多一条有效记录；同键多 digest → CONFLICT；同 id 的多版本各自可寻址，但引用必须指明 version。unit 以 id+content_digest 定位快照。
3. **可解析范围与生命周期**：被引用的 contract/gate/version 必须存在；引用 draft/retired 或不存在版本按各自生命周期 fail-closed（contract lifecycle 既有规则 [E]；gate 提议 active 才可用于新裁决 [?]）。历史观察可保留对旧定义的引用，但“当前状态”按 ON-04 §6 解析 active D。
4. **层内约束 [P]**：
   - contract：artifact 的 subject ref 必须可解析成 typed SubjectRef；constraints/acceptance/evidence 的引用带 digest，且 evidence refs 可解析；draft 不得被引用/消费（Q-01 的 acceptance 冲突仍 [?]）。
   - gate：evaluator 引用带版本/摘要；evidence_policy 只能选存在且 about 含 S 的 evidence；definition 不含结果字段。
   - run：subject、plan_digest、input_digests、executor 摘要齐全；终态引用 evidence_refs 必须存在；缺 subject_digest 的 run 不得支撑任何裁决（ON-02 R3）。
   - evidence：被引用 ev id 的字节必须存在且 raw SHA-256 相符；登记 about 非空；缺字节=不可用（不是通过）。
   - adjudication：gate_ref 三件套、subject、evidence_set/evidence_set_digest、procedure/evaluator、outcome、adjudicator 齐全；证据 about 含 subject；见 ON-04 §6.2。
   - release：policy_ref、subject、artifact_set_digest、同 subject 的 evidence/裁决引用、decided_by/at/reason 齐全；required gate 的无效/FAIL/UNKNOWN/STALE 阻断，除非 policy 明示豁免且留证据（ON-02 L5/ON-03）。
   - unit：authority_ref 可定位；content_digest 可由原生快照复算；不做把 registry 投影当 canonical unit 的反向引用。
5. **图结构**：<code>supersedes</code>、<code>retry_of</code>、<code>revokes</code> 等关系必须无自环、无环（DAG）；同一条记录可有多个前驱，但不得靠后追加来重写。悬空引用是错误，不自动修复；可用于显示“unresolved”并把当前状态置非通过，但不得删掉引用或默默换成本地最新。
6. **统一失败语义**：未知/缺失/不可解析对象 → 相应观察 UNKNOWN；摘要不符/同键异内容/结构非法/重算不一致 → CONFLICT/integrity failure（ON-04 §6）。不同层引用的 subject 不一致 → 该层观察/发布资格无效（不是“各信各的”）。

## 5. 解析、规范化（normalization）与兼容旧字段

### 5.1 解析顺序（只认精确 pin）

~~~text
resolve(ObjectRef r):
  1 校验 r 形状；由 id 前缀确定 class，与期望 class 相符，否则 invalid
  2 class 决定 version 是否必填；缺/多/格式不合法 → invalid
  3 在权威源/账本中按 (class,id,version) 找记录
       0 条 → unresolved；>1 条且 digest 不同 → CONFLICT
  4 计算/取得该记录规范摘要，必须等于 r.digest；不等 → CONFLICT
  5 校验 class 生命周期/权限（是否可用于该用途）
  6 返回记录；任何一步失败不得 fallback 到 latest/别名/本地副本
~~~

- <code>latest</code> 只能出现在明确的“查询/展示”API，不能写进持久引用；查询返回解析到的具体 version+digest，状态/资格必须用这个 pin 计算。跨版本引用只能由明确的关系（supersedes 等）导航，不能自动升级。
- 版本比较只做 owner 定义的语义（如整数大小）；没有全局 semver。缺失 version 不补“当前”。

### 5.2 规范化规则 [P]

- **摘要**：规范输出统一 <code>sha256:&lt;64 小写 hex&gt;</code>；不接受截断（如 12 hex）或省略算法标签。证据 id 是 <code>ev:sha256:&lt;raw hex&gt;</code>。旧字段裸 64hex（CONTRACT §2 现有 digest 形状）只在适配边界接收：先核对长度/hex，再规范为带前缀；不得把裸 git OID 当摘要。字段原文保留在 legacy/raw 副本，不覆盖。
- **ID**：逐字节、区分大小写，不做 Unicode 归一化/大小写折叠/去空白；前后空白/全角别名/路径风格 id 一律拒绝（由 owner 的别名表处理），不从显示名生成。路径只用 POSIX 相对路径；不进入 id 的稳定部分。
- **version**：contract/gate 的整数按十进制规范形式（无前导零/空白）；release/unit 的字符串按原生值原样保留；缺失/空串不补。不同版本轴不比较、不合并。
- **subject**：比较前必须确认 kind（含 record_class）相同；kind 不同绝不比较 digest。record/1 的 digest 是相应对象记录摘要；不得把 <code>subject.digest</code> 先剥掉 kind 再和另一个 kind 比。
- **JSON**：record/definition 摘要用 nf-canonical/1 的规范字节；evidence 字节摘要用原始存储字节，不做 JSON 重排。浮点被禁，金额/版本等用整数或字符串；规范化必须是幂等纯函数。数字字符串与数字不互换。
- **legacy 适配**：旧 GATES head → <code>git-commit/1</code> 的 SubjectRef（仅当已知 repo_id/object_format/commit；用版本化的 adapter 并记录 raw 值）；旧裸 digest → 带前缀 only after 校验；旧 nf-contract ref 的 digest 可选 → 缺则 unresolved/fail-closed；旧 <code>machine_contract.conformance</code>/lifecycle 不由 adapter 猜成 canonical 状态。适配器不能重写原文件。

## 6. subject 改变 → STALE（派生，不是写回）

记 <code>subject_matches(pin, current)</code> ⇔ pin.kind==current.kind ∧ pin.record_class(如适用)==current.record_class ∧ pin.digest==current.digest。current 必须在查询时按 pin 的 kind 用同一捕获口径重算；不能先取“最新”再比。

| 变化 | 旧记录 | 对当前查询的结果（ON-04 规则） |
|---|---|---|
| subject 字节/文件集变，current.digest≠pin.digest；存在同一 D 对旧 subject 的有效裁决，当前 subject 无有效裁决 | 不改；仍对旧 subject 有效 | gate = **STALE**（带旧/新 subject 与 evidence_policy 说明）；release eligibility = stale；旧 PASS 不能当前使用 |
| subject 变且对当前 subject 已有有效裁决 | 旧记录保留 | 返回当前 subject 的 PASS/FAIL/WARN/ERROR；旧 subject 的是历史 |
| subject 变回原摘要，D/证据集不变 | 旧记录不改 | 旧裁决可重新适用（若门策略没有 TTL/时间条件）；不是新写入，不是“改状态” |
| subject 没变，只有 evidence_set 变（补录/撤回/策略选择） | 旧裁决 κ 不同 | 当前 tuple 无有效裁决 → **UNKNOWN**（reason EVIDENCE_SET_CHANGED），不是 STALE |
| 只有 gate 定义/definition_digest/版本变化 | 旧 D 的裁决保留 | 新 D 无当前裁决 → **UNKNOWN**；不拿旧定义 PASS 给新谓词；若旧定义退役，按 active 规则可能 UNKNOWN |
| 只有时间/显示/JSON键序/重复同 outcome 裁决变化 | 不改 | 状态不变（TTL 若由 policy 定义则另算并须进入定义摘要） |
| 工作区有未提交改动但只 pin 了 git-commit/1 | 记录未改 | 该 subject 不代表脏工作树：若查询要求覆盖工作区，必须用 git-worktree/1；不能把 commit 的 PASS 用于工作树；这是主体覆盖不足，应 UNKNOWN/不适用，而不是静默 STALE 到新摘要 |
| unit content_digest 变/contract artifact digest 变 | 旧版本/快照保留 | 旧 pin 仍历史可查；用它做的当前判断显示 subject mismatch/stale 关系，必须新引用/新裁决；不删除旧版 |
| release.subject 变（新 commit/artifact） | 旧 release 决定不改 | 旧 release 对旧 subject 有效；对当前 subject 的 eligibility 派生为 stale/需新决定。旧 release 不自动算“当前已放行” |

- **STALE 是观察/资格查询的结果，不是存储的状态字段**。历史查询可以指定旧 subject 的 pin 与账本前缀，返回当时的裁决；报告必须同时说明 pin 与查询时点。不要把旧 subject 的 PASS 显示为“当前 PASS”。
- **dirty worktree 的默认建议**：本地 gate 使用 <code>git-worktree/1</code>；仅当声明只审 commit 对象时用 <code>git-commit/1</code>；release 用覆盖 commit+artifact 的 <code>bundle/1</code>/policy 指定的原子 subject。该选择仍 [?]。
- TTL/有效期不是默认；若某个 gate 需要时间条件，必须由 evidence_policy/定义明确并进入 definition_digest；否则仅内容摘要相等即可重新适用。墙钟不用于隐式过期。

## 7. 跨层同一个 digest 的传播

~~~text
Contract（定义层）: subject_ref = S  // artifact/tree/artifact-set/bundle
        │ 同一个 SubjectRef（kind+digest），不是重新哈希
        ▼
Gate（定义层）: applicable_subject.kind = S.kind      // 定义本身没有固定 subject_digest
        │ 对 S 查询
        ▼
Run（执行层）: run.subject = S；input digests 独立记录
        │ 产出
        ▼
Evidence（不可变字节）: about[] 包含 S
        │ 审计层按 D+E 复算
        ▼
Adjudication（was，账本事件）: gate_ref=D、subject=S、evidence_set=E
        │ 发布责任人只读引用
        ▼
Release（治理决定）: subject = S；引用同 S 的裁决/证据
~~~

- **唯一跨层同名量是 SubjectRef**。同一份被测物在 contract artifact、run.subject、evidence.about、adjudication.subject、release.subject 中必须是**逐字段相同**的 <code>{kind, digest}</code>；不能为每层换算法、截断、加盐、二次哈希。想表达“同一份内容在不同粒度下”是不同 subject，必须显式引用/映射，不能冒充相等。
- **不是同一个 digest 的东西**：gate 的 <code>definition_digest</code>（谓词定义）、contract 的 <code>record_digest</code>、run 的 <code>run_digest</code>、release 的 <code>release_digest</code>、<code>artifact_set_digest</code> 都是各自对象的摘要；<code>evidence_id</code> 是字节摘要。它们可以出现在同一条记录里，但不得填进 <code>subject.digest</code>（除非对象本身作为 <code>record/1</code> 主体并遵守其定义）。
- **传播校验**：写 run/evidence/adjudication/release 时都要检查 subject 与所引对象/上层 pin 相同；读时重算 current subject 并比较 pin（§6）。evidence 可 about 多个主体，但裁决只能选其中与它 subject 相同的那个（subject 是裁决字段，不靠“多数 about”）。
- **artifact_set_digest**：若 release 的 subject.kind 是 artifact-set/1，应按 §2 的公式等于同一集合的 SubjectRef.digest；若是 bundle/1，artifact-set 为其成员之一，release 记录的 <code>artifact_set_digest</code> 必须与该成员一致。若实现选择不同的集合算法，须在 policy 中定义并升 kind，不得混用。具体拼法/是否强制相等需 owner 定 [?]。
- **示例**（占位）：S=<code>{kind:"git-worktree/1", digest:"sha256:bbbb…"}</code>；contract 约束 S，run.subject=S，evidence.about=[S]，adjudication.subject=S，release.subject=S。gate 的 definition_digest 是另一个值；release_digest 也是另一个值。若某层写 kind:"git-commit/1"（即使 commit 相同），与 S 不是同一个 subject，不能互证。

## 8. 同 id 异内容 / 跨版本 / 幂等重复

| class | 相同身份+相同 digest | 同 id/version 异 digest | 新版本/新内容 | 备注 |
|---|---|---|---|---|
| unit | 同一快照，幂等 | unit 无版本；同 id 同 native_version 异 content_digest → CONFLICT（若声明了该版本） | 内容变 → 新 content_digest，历史可追溯；可保留多个内容摘要 | 不能原地覆盖；哪一摘要是“当前”由原生定义/注册决定，不由“最新”猜 |
| contract | 同 id+version+record_digest → 幂等返回 | CONFLICT/拒绝，不能覆盖（形如既有 NF-PCK-004 的 same id+version diff digest 规则 [E] 的精神） | 新版本 = 新记录；旧版保留；生命周期/引用规则逐版适用 | 状态迁移是否 bump version 未决；ref digest 必须带 |
| gate | 同 id+version+definition_digest → 幂等 | CONFLICT，拒绝把同版本换定义 | 改语义 → 新 version + 新 definition_digest；旧观察仍指向旧 D | stable_name 不得复用不同语义；定义摘要不能截断 |
| run | 同 run_id+run_digest+同主体 → 幂等（最终写入一次） | CONFLICT，拒绝把同 attempt 改成不同终态 | 重跑/失败重试 = 新 attempt_id、新 run_id；可 retry_of | 同计划多次 execute 不是同一 run；native 检查点不能当终态 |
| evidence | 字节确定 → 同 id 必然同字节；重复登记不新增证据 | 若同 id 下字节摘要不符 → 完整性错误/CONFLICT（哈希碰撞或错配，不可能合法） | 任一字节变 = 新 id；无 version；保留旧 id | evidence_id 就是 raw bytes 摘要；不能重新缩进后沿用旧 id |
| release | 同 release_id+release_digest → 幂等 | 同 release_id 不同 digest：若是同一决定的重试却 digest 不同 → CONFLICT；若是由 revoked/superseded 明确链接的新决定 → 合法新记录场景（待裁决 [?]） | 新 scope/version → 新 id；同 id 的撤回/替代 → 追加新记录并保留旧记录 | 不得把同 release_id 的两条无关 released 记录用“取最新”解决；应按决定链/策略判定或 CONFLICT |

- **跨版本引用**：永远显式 pin <code>version+digest</code>；解析器不得自动替换成最新版（§5）。旧版本被 deprecated/retired 后仍可作为历史记录解析/展示，但“能否用于新裁决/新引用”按该 class 生命周期与 policy 判断；不能因为旧版曾 PASS 就给新版 PASS。
- **幂等贯穿三层**：账本 append 层用 <code>idempotency_key + intent_digest</code>（ON-04 §4）；对象层用 id/digest 去重；读取/显示层不因为重复展示而增加证据/票数。同 key 异 intent、同 id 异内容一律拒绝或标 CONFLICT，绝不 last-write-wins；先写者不“赢”，而是冲突被显式暴露。
- **supersedes 的边界**：新版本（不同 version/digest）通过 supersedes 指向旧版本是历史关系，不代表旧版本被篡改；同 id/version 的异内容不是“supersedes”，而是内容冲突。审计裁决的 supersedes 不自动压制同 κ 旧相反结果（ON-04 §3.3/§6.4）。
- **Rerun 与 digest**：同一计划重跑必须新 run_id；若生成相同证据字节则 ev id 相同（允许复用），若同一 gate+subject+evidence_set 重裁出不同 outcome → CONFLICT；要改变结论须有新证据/新定义/新 κ，或先合法撤回旧裁决。

## 9. 对 ON-02 候选的修订与保留

| 项 | ON-02 候选 | 本报告修订/澄清 | 理由 |
|---|---|---|---|
| subject_digest | 多数处是单个 <code>sha256:&lt;hex&gt;</code>，粒度未定（Q-05/Q-10） | 改为 typed <code>SubjectRef{kind,digest}</code> + §2 的粒度/捕获规则；无 kind 不比较 | 防止 commit/工作树/artifact set/记录摘要混比；支持稳定 STALE 判定 |
| gate id | <code>gate:&lt;suite&gt;:&lt;name&gt;@&lt;definition_digest12&gt;</code> | 稳定 <code>gate:&lt;suite&gt;:&lt;name&gt;</code> + <code>version</code> + 完整 <code>definition_digest</code> | 身份不随内容变；避免 12 hex 截断碰撞；旧观察仍可 pin 旧 digest |
| release id | <code>release:&lt;scope&gt;:&lt;version&gt;@&lt;commit12&gt;</code> | <code>release:&lt;scope&gt;:&lt;version&gt;</code> + 记录体 subject/commit + 完整 release_digest；commit 不嵌 id、不截断 | 身份/内容分离；commit 属于 subject 不是身份；scope/version 待 owner 定 |
| 摘要格式 | 多数 <code>sha256:&lt;hex&gt;</code>，CONTRACT 旧字段裸 hex | 新字段统一 <code>sha256:&lt;64 小写&gt;</code>；legacy 裸 hex/git OID 经适配；禁止截断 | 跨层字节唯一、避免前导/大小写/截断歧义 |
| 记录摘要 vs 主体摘要 | 概念上已分开，但字段易混 | 每个 class 明确 <code>record_*</code> 与 <code>subject</code>；跨层只共享 SubjectRef（§1.2/§7） | 防把 definition/run/release 摘要当 subject |
| 引用三元组 | <code>{id,version,digest}</code>，部分对象无 version | 按 class 明确：contract/gate/release 带 version；run/evidence 为 id+digest；unit 可选原生 version；digest 必须完整 | 同一形状不能强迫所有 class 编造 version |
| Evidence identity | <code>ev:sha256:&lt;确切字节&gt;</code>、无 version | 保留；补 bytes_digest 与 subject about typed ref；明确与 ON-01 规范化摘要候选不同 | 只需 owner 确认，不建议改回规范化 id |
| 保留不变的候选 | contract=(id,version)+artifact digest+lifecycle；run attempt 新 id；release digest 追加；六类及 observation 非第七类；gate 定义不含结果；evidence 无状态 | 本报告全部沿用，只收紧引用/摘要/粒度 | 与 ON-03 边界一致 |

- 仍需保留的旧缺口：Contract Q-01（draft acceptance 必填与 lifecycle 冲突）、Q-02（状态迁移 bump）、Gate Q-03（命名/definition_digest）、Run Q-04（attempt/resume）、Evidence Q-05（bytes vs canonical）、Release Q-06（scope/version/权限）、Q-07（生命周期缺口）、Q-08（同名异义/地址 crosswalk）、Q-09（权限）、Q-10（freshness）。

## 10. 待作者裁决（未定事项）

1. **Subject 粒度/捕获**：首版接受哪些 kind（§2.1）？<code>git-worktree/1</code> 的 capture 规则（tracked/untracked/忽略/子模块/symlink/encoding）与 repo_id 口径？默认本地 gate 用 worktree、release 用 bundle 是否接受？
2. **摘要格式**：是否采纳 <code>sha256:&lt;64&gt;</code> 统一前缀与 <code>H(domain,bytes)</code>？tree digest 是否复用现有 CONTRACT 口径？旧裸 hex 的适配/兼容窗口？
3. **Gate 命名/版本**：QA <code>q0-schema-json</code> 重复如何改名？gate version 用整数还是别的？definition_digest 覆盖哪些字段、evidence_policy 的可执行语义？gate lifecycle/active 谁定？
4. **Contract artifact 映射**：既有 <code>artifact.kind=doc|data|code|package</code> 如何映射到 SubjectRef.kind（file/tree/artifact-set/bundle）？现有 ref digest 可选何时收紧？artifact.digest 是否改为 typed subject 字段？
5. **Run**：executor 短名/attempt_id mint；resume/rollback 是否同 attempt；verify/conformance/audit 没有 canonical run 时是否允许无 run_ref 的裁决（ON-03 Q-06）。
6. **Release**：scope/version face 词表；release_id 是否接受不含 commit（本报告建议）；谁有资格 decided/revoked；policy 豁免规则；<code>artifact_set_digest</code> 与 subject 的强制关系。
7. **身份冲突处理**：same id/version diff digest 是一律拒绝还是保留为 finding？unit 同 id 多 content_digest 的“当前”由谁选？release 同 id 多决定如何选当前（建议只认追加链、否则 CONFLICT）？
8. **权限/认证**：writer/auditor/release owner 的登记、认证、双签/签名、authority 快照如何实现？当前仓库无统一角色层。
9. **多账本/锚定/迁移**：作用域与合并；<code>nf-ai-ledger/1</code> 等旧账本是否不迁移只作先例；外部 witness/checkpoint 放哪；旧 GATES/timeline/task 是否允许人工回溯裁决（本报告默认不自动）。
10. **时间**：captured_at/recorded_at 的信任、TTL/有效期是否进入某些 gate 的 evidence_policy；当前设计默认内容 pin 相等即可，不按时间自动过期。
11. **legacy 兼容**：旧 <code>GATES.head</code>、<code>nf-contract</code> ref、<code>nf-object-address</code>/<code>nf://</code> 等地址系统的 crosswalk；旧 native id（r_/brc_/j_ 等）只能做 native_refs，如何映射到 canonical id。

## 11. 本次做了 / 遗留 / 设计偏差

- **做了**：只读阅读 ON-01/ON-02/ON-03；只读查看 CONTRACT §2 的 nf-canonical/1 与引用钉、<code>protocol/production/contract.schema.json</code> 的 required/ref 结构、<code>app/gates/gates.json</code> 的重复 check、<code>GATES.json</code>/<code>SELF_AUDIT.json</code>、<code>protocol/RECEIPTS.json</code>、<code>desktop/src/core/module_lifecycle.py</code> 相关结论（沿用 ON-02/03 的实测）；核对当前 HEAD/工作区状态和 <code>app/schema</code> 无 <code>nf-evidence-ledger</code>。唯一落盘为本文件。
- **遗留**：未实现任何 schema/存储/resolver/CLI；未修改代码、GATES、baseline、tests；未运行 verify/pytest/MSBuild/gates/freshness；未 commit/reset。所有 id/字段/公式均为 [P] 提案，作者裁决前不得实施。
- **设计偏差（相对 ON-02）**：① 用 typed SubjectRef 取代裸 subject_digest；② gate id 去掉 <code>@definition_digest12</code> 截断、加显式 version；③ release id 去掉 <code>@commit12</code>，commit 归 subject、decision 由 release_digest 钉；④ 明确 record digest 与 subject digest 不可互换、跨层只传播同一 SubjectRef；⑤ 统一 <code>sha256:</code> 标签并禁止截断。均未实施，仅为设计选择。

## 12. 来源、快照与限制

- **来源 [E]**：ON-01/ON-02/ON-03 报告；<code>app/docs/CONTRACT.md</code> §2（规范 JSON/引用钉）；<code>protocol/production/contract.schema.json</code>（required 含 acceptance、ref 只 required id、version 整数）；<code>protocol/contract_lifecycle.json</code>；<code>app/gates/gates.json</code>（QA0 的 q0-schema-json 重复）；<code>app/results/GATES.json</code>/<code>SELF_AUDIT.json</code>（head a1194815…、GATES 9 族 40 结果 38 PASS/2 FAIL、SELF_AUDIT summary covered 15/open 3）；<code>app/schema/nf-ai-ledger*.schema.json</code> 与 <code>app/core/src/ai_provenance.rs</code>（仅作证据/账本邻例，不是本报告六类身份）；<code>desktop/src/core/transparency_log.py</code>（链的边界）；<code>protocol/RECEIPTS.json</code>（66 条 entries）。
- **快照**：2026-12-25 00:29:55 +08，HEAD <code>86d6532f240d0021e1f677f535b9923155b07ed6</code>；工作区已有并行修改（GATES/SELF_AUDIT 及大量 XAML 等），非本任务。GATES/SELF_AUDIT 的 head 与本快照 HEAD 不同（a1194815… vs 86d6532…），读旧报告时不得当当前。Timeline tree/task 只来自 lead 消息，仓库内未检索到对象/schema。
- **未做/限制**：没有逐个复跑 schema/测试/门禁；没有全局证明所有同名异义；所有新字段/公式是 [P，未冻结]；没有生产实现；没有验证器。若作者裁决与本文不同，以作者裁决为准。
