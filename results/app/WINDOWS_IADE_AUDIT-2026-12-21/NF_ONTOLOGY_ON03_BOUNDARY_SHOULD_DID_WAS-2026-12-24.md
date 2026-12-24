# NF 本体 · 定义 / 执行 / 审计边界与 should / did / was 语义（ON-03）

> 只读审计 + 设计提案；本报告是唯一落盘件。标题日期 2026-12-24（与文件名一致）；实际读取/落盘：2026-12-25 00:15–00:25 +08:00。Timeline：tree=tree-89b8fc11482685fa；task=onto-boundary（来自 lead 指派；仓库内检索不到该 tree/task，不当作仓库对象或证据）。仓库：D:/NinFenz。
> 快照：HEAD 5452eb5e46cf279f06dc4e53ab48a263456fb9ad；工作区已有并行会话改动 M app/results/GATES.json、M app/results/SELF_AUDIT.json（不是本任务产生）。ON-01 快照 HEAD 78070f4…，ON-02 快照 HEAD a1194815…；本报告不把它们的「当前」当现状，复现的当前值均重新实测。
> 性质：设计提案，不是已批准 schema、不是新真源、不是实施。不改代码 / schema / GATES / baseline / tests list；不 commit、不 reset。

图例：[E]＝仓内文件/字段/本次实测；[P]＝本报告提议（尚未存在，不是已批准 schema）；[?]＝未决，须 owner 裁决。除引用既有字段外，文中字段名、ID 串、状态词都是提案语义，不是对现有 schema 的描述。

## 0. 一页结论

1. 三层是三种**言语位置**，不是三个部门、也不是三种文件格式：定义层只说 should；执行层只说 did；审计层只说 was；展示/派生面只有 display。同一个人或同一个工具可以在不同动作里分别担任两个角色，但产出必须分别是两种记录，不能把两种模态写进同一条断言。
2. should 不只义务，也包括「构成性声明」：什么算 unit、哪一版判据现行、这条 release 获准。did 只记发生过什么（尝试、输入、输出、退出码、字节）。was 只记对某 subject 的**已裁决事实**，必须带谓词定义摘要与证据集合摘要。
3. **PASS / FAIL 只属于 was。** Gate 定义里的 PASS 只是判据的目标或标签（should）；执行器打印的 PASS 只是「它报告了什么」（did 的内容，属于 evidence 字节）；两者都不是 was。was 只能由审计层按「已钉住的谓词定义 + 钉住的证据集合」推导并登记。
4. 六类归属：**unit / contract / gate → 定义层**；**run → 执行层**；**evidence 由产生该事实的层 append-only 写**（三层共用的不可变底质）；**release → 定义层的治理/授权出口**（具名责任人按 policy 作出的许可决定，不是质量结论）。was 裁决不是第七类，是审计层写入的一种 Evidence（沿用 ON-02 §1）。
5. 派生视图（汇总、当前状态、freshness、eligibility、digest/id 计算值、registry 投影）只能由公式重算，不能人工双写。视图与重算不一致时以重算为准；缺输入 → unknown，不是 pass。
6. 冲突裁决不是投票：定义里的「PASS 目标」与审计的 FAIL **不是同一模态**，以证据绑定的 was 为唯一事实裁决；release 权限决定不能改 was。同一（谓词摘要, subject, 证据集合）若得出两个结果，是完整性/程序缺陷 → CONFLICT fail-closed，交 gate owner 发新定义版本，不能挑一个。
7. **最大风险**：现状没有「审计层」这个独立登记角色，也没有 definition_digest / evidence_policy / evidence_set_digest。GATES.json、SELF_AUDIT.json、verification_report.json、conformance_report.json 把执行器自报的 status/summary 直接落盘；在这些字段未经复算裁决前，它们只是 evidence 里的生产者声明。把它们直接当 was 会重演 ON-01 的 done / partial / accepted / ok 互盖。现状 GATES / SELF_AUDIT 的 head 是 a1194815…，当前 HEAD 5452eb5…，freshness 实测 ok=false、exit 1 → 旧绿对当前 subject 只是 STALE，不是 PASS。

**术语溯源。** ON-01 把 was 宽泛指为「已登记的声明/历史状态」，把注册表、风险处置、CHANGELOG 等也标 was；ON-02 引入 observation 作为连接 gate / run / evidence 的断言形状。ON-03 收紧：**was 只指「有 evidence、按已定义谓词裁出的、关于明确 subject 的事实判断」**。在 ON-03 下，ON-01 表里的一些 was 改归：unit / contract / gate 的生命周期与在册＝定义层构成性声明（should）；CHANGELOG / 历史列表＝did 的累积或证据；risk.status＝治理声明/许可，不是 was；gate verdict 才是 was。ON-02 的 observation 由 ON-03 分拆为「生产者自报（evidence 原生字段）」与「审计裁决（was）」。

## 1. 三种模态的定义与判别

| 模态 | 一句话 | 真/有效性怎么判 | 合法载体 | 典型词 |
|---|---|---|---|---|
| **should** | 要求 / 许可 / 构成性声明：什么应当成立、什么算数 | 是否由有权者在权限内按流程声明（效力）；不问已发生 | unit、contract、gate、release、policy | 必须、不得、目标、acceptance、required、active、released、accepted |
| **did** | 发生：某次尝试、某个动作、某些字节确实出现 | 记录是否由该次动作的执行器在当次写下、可追溯 | run 终态、原始 evidence、日志、回执 | started / ended、executor、argv、input_digest、exit_code、stdout、produced ev:… |
| **was** | 已裁决：对 subject S，谓词 P@d 当时成立/不成立 | 由定义锚定的程序对钉住的证据集合复核；可重算且唯一 | 审计裁决记录（Evidence 子型）＋审计账索引 | PASS / FAIL / WARN / ERROR / UNKNOWN / STALE / CONFLICT（经 gate 声明映射） |
| **display** | 展示 / 转发 / 缓存：把别的记录呈现出来 | 不是命题，不产生效力 | UI / CLI / MCP 输出、派生视图、报告摘要 | 「当前 38 PASS」等聚合展示 |

### 1.1 三条硬规则

- **M1** 定义层不得出现关于实际结果的事实性肯定（「本次通过」「已修好」「已发布成功」）；只能写要求、判据、目标与授权。定义层里的 PASS 只能出现在判据词表/目标位（如 acceptance「gate 必须 PASS」），不得出现在结果位（如 observed: PASS）。
- **M2** 执行层不得写验收结论。run 的终态 completed 只表示「这次尝试按执行器流程跑到终点」，不代表 subject 合格；native 状态（job done、local-run accepted、AI partial）原样保留，不翻译成 was。执行器打印/写出的 PASS / FAIL / score 是「它报告了什么」的一部分（evidence 字节），不是裁决。
- **M3** 审计层不得新增或修改被审事实：不得改 evidence 字节、不得改 run、不得改 gate / contract / unit / release；只能在**既有** evidence 上应用**已钉住**的定义谓词写出 was 裁决。审计若需要新测量，必须先作为一次执行留下 run / evidence（走执行层规则），再裁决。

### 1.2 模态判别四问

1. 句子的真假是否取决于「实际发生了什么 / 实际是什么」？否 → should（或 display）。
2. 是否由执行动作当次写下、直接记录输入输出与退出？是 → did。
3. 是否对某 subject 应用了带版本的谓词并给出成立与否？是 → was，且必须有 evidence 集合与定义摘要。
4. 是否只是把已有记录复制 / 汇总 / 转述？是 → display / 派生，不产生新效力。

## 2. should / did / was 的标准写法与禁用写法

| 模态 | 合法写法（示例） | 禁用写法 | 修正 |
|---|---|---|---|
| should | 「契约 nf:windows-freshness@1 C-001：对 artifact digest X，gate windows-qa:q1-core-test@d 的裁决必须为 PASS。」 | 「契约要求 PASS，因此本提交 PASS」；gate 定义里写 status: PASS；unit 文档把 conformance L2 写成「已验收」 | 前半是 should；后半是 was，未裁决前 current=UNKNOWN |
| did | 「run:run-gates:01J… executor run_gates.py@v，subject a119…，inputs digest…，exit 0，产出字节 ev:sha256:…」 | run 记录 accepted:true 当验收；把 nf-local-run.status=accepted 当 canonical Run 终态；用 done 当「合格」；把 verification_report 的存在当「已通过」 | accepted / rejected 是产出校验的 producer claim → 归 evidence 原生字段；was 另裁 |
| was | 「adj:<id>：subject=git tree <digest>；predicate=gate:windows-qa:q1-core-test@<definition_digest12>；evidence_set={ev:…}；procedure=定义内 evaluator+判定映射；outcome=FAIL；adjudicator=审计角色；observed_at …」 | 「审计说 PASS」但无 evidence / 无 gate 版本；「审核人同意放行，所以视为 PASS」；「按新阈值复审旧 FAIL，把旧记录改绿」 | 缺任一绑定 → UNKNOWN；改判只能新增 evidence（新执行）或由定义 owner 发新谓词版本后新裁决；旧记录保留 |

## 3. 六类对象：哪层在什么条件下写

沿用 ON-02 的六类与身份/生命周期；「层」＝谁有写权限。Evidence 是共享底质，按生产者归层；其余五类各归一层。was 裁决不是第七类（ON-02 §1 沿用），它是审计层写的 Evidence 的一种内容形状（adjudication payload）；其索引是派生视图。

### 3.1 unit（定义层）

- **唯一写者**：该 kind 的原生作者面 / 维护者（module＝04 模块文档；pipeline＝03；asset＝05 台账；package＝community protocol.yaml）。治理 / 注册表维护者写 lifecycle 与在册声明。
- **写入条件**：只能写自己 kind 的 native 定义；身份 id 稳定、kind 属闭集；内容变 → 新 content_digest；lifecycle 变更须具名治理决定并留 evidence；不得把 registration / mount / conformance 当 lifecycle；没有 lifecycle 字段的 kind 报 unknown（ON-02 Q-07）。
- **禁止**：执行器 / 验证器 / 审计 / UI / CLI / MCP / Timeline 写；执行结果反写定义（U6）。测量的 digest 是 evidence，不是 unit 定义本身。
- **语义**：active / 已注册是构成性声明（规范效力），不是 was PASS；conformance L0–L3 是信任档，不是验收。

### 3.2 contract（定义层）

- **唯一写者**：issuer 写 draft；治理批准人按 contract_lifecycle 改生命周期。
- **写入条件**：有 artifact.digest、constraints、acceptance；canonical 引用（evidence / acceptance / gate_refs）须带 digest；每条约束须有 gate 实现（C6）；active 需具名批准；任何条款 / artifact 变化 → 新 version + record_digest，旧版保留；draft 不得引用/消费；deprecated 只允许既有引用；retired 不得引用。
- **禁止**：执行器 / 验证器 / 审计写；运行器不能因 evidence 数组存在就当通过；审计不能用 acceptance 目标替代 was；machine_contract 不是 Contract；不得在 acceptance 里放 observed 结果。
- **语义**：「acceptance 必须 PASS」是目标（should）；实际是否满足由 was 裁决。Q-01（draft 的 acceptance 必填 vs acceptance_required:false）未决不影响本边界，但落地前须 owner 选边。

### 3.3 gate（定义层）

- **唯一写者**：suite owner（verify.sh / gates.json / assertions.json / audit rules 各 suite）。
- **写入条件**：定义须含 suite+stable_name 唯一、applicable_subject 类型、规则/阈值、evaluator 引用（工具+版本/摘要）、verdict 词表及到决策类（pass/fail/inconclusive）的映射、**evidence_policy**（哪些 evidence 对某 subject 生效、取哪次尝试）、可由定义的规范化摘要；改任一语义 → 新 definition_digest / 版本，旧定义保留；无 lifecycle 字段的 suite 报 unknown。
- **禁止**：gate 定义内出现结果字段（status / verdict / observed_at / evidence）；runner 改定义；把 QA0 族 / 工单 G-01 / 人工闸 step 当 Gate；同名复用不同语义（[E] gates.json 实测 q0-schema-json 在一个 QA0 族内出现 2 次、规则不同）。
- **条件注**：definition_digest 与 stable_name 口径未定（ON-02 Q-03）→ 现在只能给形态，不能伪造 id [P]。Gate 是「谓词 + 决策程序」，不只是阈值；显式 evidence_policy 与确定性 decision_procedure 是 ON-03 新增的必填要求 [P]。

### 3.4 run（执行层）

- **唯一写者**：拥有该次尝试的 executor（一次）。人类不能编辑终态；可另写 evidence 说明。
- **写入条件**：开始时 mint attempt_id（每次新、不复用）；钉 executor {名, 版本, digest}、subject_digest、plan_digest 或 definition_ref、input_digests；终态 completed / failed / cancelled / interrupted 追加一次后不可变；检查点（nf-run/1 的 stopped / awaiting_gate / completed、steps pending/done）是可写的 native 运行态，不是 canonical Run；重试 / 重跑=新 run（resume 规则待 owner，ON-02 Q-04）。
- **禁止**：写 passed / accepted / rejected / valid 类验收结论；审计 / 治理 / Release 写 Run；用报告反推或补写一次没发生过的尝试（ON-02 R6 沿用）。
- **条件注**：verify / conformance / audit 当前只有报告 / stdout、不持久化尝试 → 不能声称有 canonical Run；可以写 was，但 run_ref 只能标 unknown / 报告字节。

### 3.5 evidence（按生产者归层；三层都可写自己的事实）

- **写者**：实际做那个动作的层/生产者 append-only 写一次。执行层写 run 产物、日志、回执、stdout；定义层写治理行为本身的记录（批准、发布决定、变更记录，作为决定的 evidence）；审计层写裁决记录、复核日志。谁也不能替别的层写它的事实。
- **写入条件**：id＝SHA-256（确切存储字节）；写时冻结；about[] / subject_digest 至少一个；producer、captured_at；若用于判定，还须 run_id、gate_refs（gate id@definition_digest）；native_refs 保留原生 id。相同字节去重不重写；改写＝新 id 并指向旧 id（supersedes / retraction）。
- **禁止**：任何层修改 / 删除 evidence；签名 / 验签只证完整性；producer 写入的 validation / signature / status 是自报，不是 was；audit 不得「清洗」日志；UI / CLI / MCP / Timeline 不写。
- **条件注**：审计裁决记录必须是 Evidence 子型（ON-02 沿用：observation 不是第七类），但其权威不来自「文件里有 PASS」，而来自审计角色 + 可复算的 derivation（见 §6）。

### 3.6 release（定义层的治理 / 授权出口）

- **唯一写者**：具名发布责任人（人类维护者），依 release_policy 追加；自动化只能产 evidence / eligibility，不能自宣 released。
- **写入条件**：钉 scope、版本面（可多 face）、commit / subject_digest、artifact_set_digest、policy_ref（id+digest）、evidence_refs（同 subject 的 was 裁决）；决定 released / withheld / revoked 为追加记录；改任一 → 新 digest / 新记录；supersedes 链；stale 是查询派生不是状态。
- **放行条件**：对 policy 要求的每个 gate，当前 subject 都有有效 was 裁决且不是 FAIL / 非 pass 的 WARN / ERROR / UNKNOWN / CONFLICT / STALE（除非 policy 有明示、预定义、带证据的豁免规则）。policy 未规定豁免时，风险 accepted、Timeline done、旧 audit 100、旧绿 GATES 都不能使 released 合法。
- **禁止**：audit / execution 写 Release；release 记录里断言质量 PASS；用 release 覆盖 was FAIL；存 eligible / ok 布尔当权威。
- **归属说明 [P]**：ON-02 未把 Release 归层；ON-03 归定义层（授权是规范行为，不是事实裁决）。released 不表示「通过」，只表示「按政策获准放行」。

### 3.7 was 裁决记录（不是第七类；审计层写）

- **唯一写者**：审计层（被授权 / 登记的审计角色，可人工或自动化，须具名可追）。
- **写入条件**：引用已登记的 gate@definition_digest（active、未 retired）、subject_digest、证据集合（有序 ev ids + evidence_set_digest）、程序 / evaluator 摘要、observed_at、adjudicator；按 §6 复算得到 recorded outcome；若需新测量，先作为执行留 run / evidence。
- **禁止**：新增事实、改 evidence、重写旧裁决（只能追加 supersedes / 新裁决并说明旧裁决为何不适用）；把未知当 pass；用「审核人决定」代替规则。

## 4. 读 / 写 / 引用权限表

记法：**W**＝创建 / 追加（唯一写入位）；**A**＝只能追加自己产生的事实性记录（append-only evidence）；**R**＝只读；**Ref**＝可带 {id, version/digest} 引用（引用不授予写权）；**T**＝只能经计算 / 生成器重算（不可人工改）；**—**＝不允许。

| 对象 / 记录 | 定义层 | 执行层 | 审计层 | 展示 / 入口（UI/CLI/MCP/Timeline） |
|---|---|---|---|---|
| unit | W（kind owner）+ 治理 lifecycle | R + Ref | R + Ref | R / 展示 |
| contract | W（issuer / 治理） | R（仅 active；deprecated existing-only）+ Ref | R + Ref | R |
| gate | W（suite owner） | R + Ref（evaluator 按定义执行） | R + Ref（裁决必须 pin definition_digest） | R |
| run | R + Ref | W（executor，终态一次） | R + Ref | R |
| evidence（原始） | A（自己治理行为的记录） | A（执行产物 / 日志 / 回执） | A（审计测量 / 复核证据） | R |
| was 裁决 | R（不能改；只能改谓词发新版） | R | W（仅追加；须可复算） | R（引用须带 adj id） |
| release | W（具名发布责任人） | R | R | R |
| policy / release_policy | W（policy owner） | R + Ref | R + Ref | R |
| risk ledger / accepted | W（治理 owner） | R | R + Ref（处置声明，不作 was） | R |
| 派生视图 | T（生成器） | T | T | T / R |

规则：

- **单写者**：每个对象只有一个写位（W），其余最多 Ref / R。写位按对象归层，不按部门 / 工具。
- **跨层只能引用**：引用必须带 {id, version?, digest}；缺 digest / unknown → fail-closed（对齐 app/docs/CONTRACT.md §2「引用钉：{id, version, digest} 三元组；digest 缺一不可；unknown 引用 fail-closed」[E]）。
- 读取不等于可修改；显示面只读。UI 的写操作只能经对应层的 op，并且写的是该层自己的对象。
- 审计对定义只有「读 + 引用」：可以指出谓词缺陷（写审计 evidence / finding），无权改 gate；定义 owner 发新版本后，审计用新版本对新 tuple 裁决。
- 执行对定义：只能读 active / effective 的定义，不得消费 draft / retired；不得改判据适应结果。
- Release 对 was：只读；放行需 policy 与 was 一致；不能写 / 改 was。

## 5. 派生视图：只能重算，绝不人工双写

**定义**：派生视图＝对钉住的权威输入的纯函数。可以缓存，但必须带 generator + 输入 digest；它没有模态、没有效力，不能作为 evidence 的来源（除非冻结为新的 evidence 字节，并且只证明「当时某生成器输出了这些字节」）。

| 视图 | 权威输入 | 推导 | 禁止 |
|---|---|---|---|
| id / digest 值（unit.content_digest、contract.record_digest、gate.definition_digest、run.run_digest、evidence_id、artifact_set_digest、release_digest、evidence_set_digest） | 对应记录字节 / 规范化记录 | sha256 | 人工改；同 id 换内容；把手算值当字段维护 |
| registry.json / 02 登记 / capability-* / event_registry / mcp_package 等投影 | 原生 unit 定义 + 登记源 | 生成器 | 当 canonical Unit；手改投影反推源；双写两处 |
| 当前 gate 状态（per subject×gate） | was 裁决记录 + 当前 subject digest + active gate 定义 | §6 选择规则 | 把 GATES.json status 当 was 权威；手改「当前状态」 |
| GATES 汇总（38 PASS / 2 FAIL 等）、SELF_AUDIT summary（covered 15 / open 3）、verification_report.summary（28/2/2）、conformance passed/total/verdict | 条目级记录 / producer 自报 | 聚合；范围固定（report_items=32 ≠ expected_checks=57） | 把汇总当另一个 gate 的 was；人工改汇总；跨范围比较 |
| freshness / stale | 记录的 subject_digest 与查询时 subject digest | 不等 → STALE | 存一个永久 stale 状态；以旧绿盖新 HEAD |
| release eligibility_now（eligible / blocked / incomplete / stale / unknown） | policy + 同 subject 的 was + artifact digests | ON-02 L3 | 存成 release 字段或 ok=true；用 exempt 直接改 was |
| superseded | 后续记录的 supersedes | 反向引用 | 人工把旧记录删 / 改状态 |
| risk「fixed」是否成立 | risk 声明 + 审计 was | 只查询 | 把 fixed 声明当 was PASS；把 accepted 当 was |
| Timeline done | 协作记录 | — | 当验收；进入 release eligibility |
| 任何「总健康 / 总分 / 全绿」 | 各 suite 范围内的 was | 只能分项、带范围 | 单一无范围总分 |

**硬规则（双写禁止）**：同一事实只有一个权威输入；上述视图若被写入文件，只能由生成器产出并带输入摘要；出现不一致时以重算为准（重新生成并留新 evidence），不得在视图中手改数字。**手改视图＝伪造 was，即便原记录没变。**

## 6. 状态谓词：从 evidence 唯一推导

### 6.1 绑定元组

一条 canonical was 裁决关于：

~~~
κ = ( gate_id@definition_digest , subject_digest , evidence_set_digest )
     + procedure (evaluator digest，属 gate 定义) + adjudicated_at
~~~

- gate_id@definition_digest：谓词语义（规则 + 阈值 + evaluator + verdict 映射 + evidence_policy）的唯一锚。
- subject_digest：被判断的代码 / 产物 / 输入快照（算法由 suite 定义，如 git tree / artifact set / 含工作树；ON-02 Q-10 未决）。
- evidence_set：有序 ev id 列表；evidence_set_digest = sha256(canonical(ids))；每个 id 已含字节摘要。
- procedure：evaluator 工具名 + 版本 / 摘要，包含在 gate 定义内或单独 digest 并 pin。

### 6.2 推导函数

~~~
eval(P, S, E) -> outcome ∈ {pass, fail, warn, error}    # P 定义内声明的确定性程序

status(P, S) =
  D  = active definition of P (by suite + stable_name)    # 无 active / 多 active → UNKNOWN
  E  = select(D.evidence_policy, D, S)                     # 唯一选择；无 → UNKNOWN
  a  = latest valid adjudication for (D.definition_digest, S, E)   # 无 → UNKNOWN
  if evidence bytes missing / digest mismatch → UNKNOWN
  if recompute(D, S, E) != a.outcome → CONFLICT (a 无效)
  return recompute(D, S, E)
~~~

**唯一性条件**：

- U1 gate 定义必须确定：同 (P, S, E) → 同 outcome；不确定的 gate 无效 → UNKNOWN / CONFLICT，owner 必须修定义。
- U2 evidence_policy 必须确定：同已登记 evidence 库 + S → 同 E；若两个互斥证据集合都适用而 policy 不选择 → CONFLICT。
- U3 裁决排序是全域的：按 append 序号（不是 wall clock；并列 → CONFLICT）。latest valid 是确定的。
- U4 无自由裁量输入：adjudicator 身份不影响 outcome，只影响是否被授权 / 是否可采纳。
- U5 任何缺失 / 损坏输入 → UNKNOWN（fail-closed），绝不默认 pass。
- U6 current 总在查询时对查询 subject 计算；历史 was 不可变、带时间索引。

### 6.3 状态表

| 状态 | 条件 | 可否当满足 |
|---|---|---|
| PASS | valid 裁决 outcome=pass；subject 当前；evidence 完整且复算一致 | 是 |
| FAIL | valid 裁决 outcome=fail | 否；阻断 required gate |
| WARN | valid 裁决 outcome=warn | 不是 PASS；由 policy 定是否阻断 |
| ERROR | evaluator 出错 / 无法完成 | 否 |
| UNKNOWN | 无 active 定义 / 无证据 / 证据缺失或摘要不符 / 无裁决 / 未复算 | 否 |
| STALE | 已有裁决的 subject_digest ≠ 查询的当前 subject | 否；只对旧 subject 有效 |
| CONFLICT | 同 κ 复算不一致、多份有效证据 / 定义互相矛盾、procedure 非确定 | 否；升级给 gate owner 修定义；不得投票 |

注：canonical 状态类由 gate 声明的映射从原生 verdict 得出；原生词表保留（ON-02 G3）。PASS 只在复核成立时给；FAIL 也是合法的 was（不是「没看到 pass」）；缺证据是 UNKNOWN，不是 FAIL（policy 可另行把缺证据定为阻断）。

### 6.4 实例（只用实测，不重跑）

- **q1-core-test** [E 快照 a119…]：gates.json QA1 定义 kind=cmd、argv=[cargo, test]；GATES.results 条目 status=FAIL、detail「exit=101（期望 0）」、evidence.summary passed=19 / failed=0。在模型里：raw did 同时有 exit=101 与 19/0；gate 定义的决策程序是 exit!=0 → fail；审计复算应得 FAIL。只看 summary 19/0 说 PASS 不是 was，因为它忽略了定义程序；要改判必须新执行、新 subject 的证据。
- **freshness** [E 实测]：git HEAD 5452eb5…，GATES.head=SELF_AUDIT.head=a1194815…，windows_gates_freshness.py --check --json → ok=false，issues=[stale GATES.head, stale SELF_AUDIT.head]，exit 1。在模型里：GATES / SELF_AUDIT 是 subject a119… 的 evidence / 自报；对查询 subject 5452… 的结果是 STALE，不是「当前 38 PASS / 2 FAIL」；不能当当前 was。
- **报告 scope** [E]：verification_report summary 28 pass / 2 fail / 2 warn，report_items=32，expected_checks=57，built_for_date=2026-12-15；conformance 26/27、verdict non-conformant（root ec8da8…）。32 条抽样不是 57 条全量；两个 suite 不可互换；汇总只是派生。
- **risk** [E]：head 2fb5814…，36 items＝19 fixed / 14 accepted / 3 open。accepted 是治理许可（should 性质），fixed 是待 evidence 支持的声明；都不能改 was 或自动豁免 gate fail。

## 7. 冲突：谁最终裁决、证据怎么绑

### 7.1 先分类

| 情形 | 是否冲突 | 处理 |
|---|---|---|
| 定义要求 PASS vs 审计 was FAIL | 不是冲突（should vs was） | 以 was 为事实；定义不构成反证；release 按 policy 阻断（除非政策豁免）；定义 owner 改的只能是未来谓词 / 目标 |
| 定义文本里写「当前 PASS」 | 越界，不是有效 was | 忽略其结果效力；作为文档缺陷让 owner 修正（新版本）；was 仍以审计为准 |
| 同 κ 两个 was 结果不同 | 真冲突（完整性 / 程序缺陷） | CONFLICT fail-closed；不得择一；升级 gate owner；修程序后新版本新裁决；旧记录保留并标注 conflict |
| 不同 subject / 不同 definition_digest / 不同证据集合的两个 PASS / FAIL | 不是冲突（不同 tuple） | 各自对自身 tuple 有效；当前查询按 §6 选择与 freshness；不比较、不平均 |
| 证据与裁决不一致（复算 != recorded） | 裁决无效 | 以复算为准；无效裁决仍作为 evidence 留存但 current 不采用；若复算本身无法完成 → UNKNOWN |
| 审计 PASS vs 风险 accepted / Timeline done / 旧 audit 100 / UI「已完成」 | 不是冲突 | 这些不是 was；不具事实效力；release 仍看 was |

### 7.2 最终裁决权（分问题）

| 问题 | 最终依据 / 谁 | 不能由谁 |
|---|---|---|
| S 是否满足 P@d？ | 唯一＝按 d 的确定性程序对钉住 evidence 的复算结果（审计层登记）；无人工自由裁量 | 定义层（只能定谓词 / 目标）、执行层、发布责任人、UI、Timeline、风险 accepted 都不能 |
| 现在还能否放行？ | 发布责任人依 policy 对当前 subject 的 was 作出 release 决定（定义层治理） | 审计 / 执行不能写 release；policy owner 定规则；任何决定不能改 was |
| 哪个谓词现行？ | suite owner 的定义 lifecycle / 版本（定义层） | 审计、执行不能改定义（只能报告缺陷） |
| 这条证据可用吗？ | 按 d 的 evidence_policy + 完整性校验（机械判定）；不满足者不进 E | 不能靠「负责人说可以」；接纳 / 拒绝本身要留审计记录并引规则 |
| 哪个裁决是当前？ | §6 选择规则（最新有效、subject 匹配、未 superseded） | 人不能挑一个自己喜欢的；同 κ 冲突 → CONFLICT |

### 7.3 证据绑定清单（裁决记录必须齐）

- predicate：gate_id + suite + stable_name + definition_digest（另存 suite_version 如 v2.35）
- subject：subject_kind + digest 算法 + subject_digest（查询时点 / 时间）
- evidence_set：有序 ev:sha256 ids + evidence_set_digest；每个 ev 的字节可读且摘要相符
- run_refs：产生证据的 run_id(s)（能取到就必带；取不到标 unknown，不伪造）
- procedure：evaluator {name, version, digest} 或 gate 定义内 digest
- outcome：gate 原生 verdict + 映射到决策类
- adjudicator：被授权的审计角色 / 工具（具名）
- adjudicated_at：ISO-8601
- derivation：定位怎么复算（命令 / 算法引用）；可选 supersedes
- **缺任何一项 → UNKNOWN / 裁决无效，不是 pass。**

**Evidence 与 subject 的绑定规则**：

1. 每条 evidence.about[] / subject_digest 必须含裁决的 subject_digest；不含则不能用于该裁决。
2. 引用用内容寻址 ev id（字节摘要）；不得用路径、文件名、summary 文本、head 字段等弱标识替代。
3. evidence 与 run 绑定：run.subject_digest 与 evidence.about 一致；run 的 input_digests / executor 版本在裁决可追溯。
4. 时间：记录 observed_at / captured_at；current 由查询时 subject 决定，时间不替代 subject 匹配。
5. 旧证据不改不删；改判只能靠新 evidence（新执行）或新定义版本的新裁决；旧裁决保留历史。
6. 引用钉：跨对象一律 {id, version?, digest}；协议原文「digest 缺一不可；unknown 引用 fail-closed」（app/docs/CONTRACT.md §2）[E]。现状 nf-contract 的 evidence / acceptance ref digest 可选是弱项（ON-02 Q-01）；ON-03 坚持带 digest。

### 7.4 判例：定义 says PASS vs 审计 says FAIL

- 设定：contract C 的 acceptance 行写「gate g 必须 PASS」；gate g@d 的 procedure 对 subject S 的 evidence E 给出 FAIL；审计裁决 A 记录 FAIL。
- 裁决：acceptance 是 should 目标，不是 did 也不是 was；唯一事实是 A：S fails g@d。最终事实裁决权＝证据绑定的复算 FAIL。定义层无权说「合同写了 PASS 所以通过」。
- Release：按 policy 被阻断（required gate fail）。只有 policy 明示且具名的豁免可以作为规范行为记录（released with exemption、理由 + 证据），FAIL 仍保留。
- 若 owner 认为阈值错了：发 g@d2 新定义版本 → 新 tuple 新裁决；C 若也要改 acceptance → 新 contract version；旧 FAIL 不消失。
- 若审计 A 的 recorded outcome 与复算不一致 → A 无效，以复算为准；若复算不可能（证据缺失、程序歧义）→ UNKNOWN，阻断，不是「定义说了 PASS」。

## 8. 违反边界的反例（红队）

| # | 越界行为 | 错在哪 | 正确边界 |
|---|---|---|---|
| 1 | gate 定义里加 status: PASS 或「本 gate 当前通过」 | 定义层宣告 was；判据与结果混写 | 定义只留谓词 / 阈值 / 映射；结果另裁 |
| 2 | 测试脚本 / runner 直接写 passed:true 到 canonical 状态 | 执行层自裁 was | run 只记 exit / argv / stdout；PASS 由 gate 定义程序对 evidence 复算，由审计登记 |
| 3 | nf-local-run.status=accepted 当 run 终态或 PASS | 原生验收词混入 did | accepted / rejected 仅 native 字段 / 证据；canonical Run 终态只 completed / failed / …；是否合格由 was |
| 4 | 审计员手工把 GATES.json 的 FAIL 改为 PASS（或改 summary） | 手改派生视图 / 伪造 was | 重跑产生新 evidence 与新 subject；禁止编辑旧报告 / 汇总 |
| 5 | FAIL 后改 gate 阈值仍沿用旧 definition_digest | 改定义冒充同一谓词 | 新 definition_digest / 新版本；旧 FAIL 保留；新裁决引用新 id |
| 6 | issuer 把 observed PASS 写进 contract acceptance | should 里夹带 was | 只写目标 / 判据；实测结论回审计 |
| 7 | required gate FAIL 时标 released，理由是「风险已 accepted」 | 授权越权；accepted 是治理许可且非 policy 豁免 | 阻断；如 policy 有明示豁免，须具名记录豁免，was FAIL 不改 |
| 8 | 把 run completed 当「验收通过」用于 release | did 当 was | completed 仅「流程跑到终点」；须独立 was 裁决 |
| 9 | 审计把 verify.sh stdout 有 PASS 写 was 但不 pin gate 版本 / 证据集合 | 无绑定裁决，无效 | UNKNOWN；补齐绑定或重跑 |
| 10 | 用旧 GATES（a119…）对当前 HEAD 5452… 断言 PASS | subject 不匹配 | STALE；必须对当前 subject 复跑 / 复裁 |
| 11 | 审计从一份报告反推或补写从未持久化的 canonical Run | 审计伪造 did | ON-02 R6；无 run 就标 unknown，不造 |
| 12 | UI / Timeline 把 done 显示为「已验收通过」，或把 UI 文案写回 GATES | display 越权 | 只展示并引用 was 与 subject |
| 13 | 手改 registry.json 当新 unit，或改 unit 定义去迁就投影 | 手改派生投影 | 源与投影分离，只能重生成；投影不是 canonical unit |
| 14 | 用 machine_contract.conformance=L2 或「已挂载」当验收 PASS | 声明-可证等级 / 注册关系当 was | 只作 U3 / U4 关系；验收另裁 |
| 15 | 编辑 evidence 重排 JSON 后引用旧 ev id | 字节变、id 变 | 新 id 新 evidence、旧 id 保留；引用必须内容寻址 |
| 16 | 用风险 fixed 声明覆盖仍 FAIL 的 gate | fixed 是治理声明，不是 was | 只有 audit 的新裁决可改变状态 |

## 9. 对 ON-02 的沿用与修订（逐条）

### 9.1 沿用（不变）

- R1 身份/内容/状态分开；R2 digest 引用 + fail-closed；R3 各轴不合并；R4 只有 Release 回答放行且只对精确 subject；R5 Gate 定义无结果 / Evidence 无通过态 / Run 无验收判定；R6 单写者；R7 observation 信封（作为裁决记录的基础）。
- 六类及 purpose；unit kinds 与 native 权威、U1–U6；contract＝仅 nf-contract/1、生命周期表与 C1–C7；gate G1–G7；run 生命周期与 R1–R6；evidence E1–E7（字节级内容寻址）；release L1–L8 与 eligibility 词表。
- observation 不是第七类 canonical 对象；落盘＝Evidence，索引＝投影。
- Q-01..Q-10 仍未决 / 保留（contract draft 冲突、gate 命名与 digest、run attempt、evidence subject 粒度、release scope、生命周期缺口、同名不同物、权限、freshness）。

### 9.2 修订 / 收紧

| # | ON-02 的结论 | ON-03 修订 | 理由 / 影响 |
|---|---|---|---|
| 1 | §1 R7 与 §3/5：gate runner 产出的 verdict 是 observation，可作 was 依据 | 拆成两层：执行器写的 verdict 只是 evidence 的 producer self-report（did 内容）；权威 was 只由审计层按 pin 住定义复算后登记 | 否则执行层自判 PASS＝运动员兼裁判；现状 GATES / verify 报告是自报 |
| 2 | §1 R7 信封没有 definition_digest / evidence_policy / evidence_set_digest / procedure | 新增必填：definition_digest、evidence_policy 选择、evidence_set_digest、procedure / evaluator digest、adjudicator、可复算 derivation、supersedes | 「从 evidence 唯一推导」需要这些 pin；现状缺 → 只能 UNKNOWN |
| 3 | §5 gate 字段 verdict_vocabulary + rule_ref + evaluator_ref | 增 evidence_policy、确定性 decision_procedure、native→决策类映射；无则 gate 非可评 | current status 的唯一性取决于定义完整 |
| 4 | §8 Release 由具名发布责任人 + 政策持有，未归层 | 明确归定义层（治理 / 授权出口），是许可行为不是 was；released 不蕴含 PASS；须由同 subject 的 was 支撑；豁免是政策行为不是翻 verdict | 避免 release 被读成质量结论、覆盖 gate fail |
| 5 | §10：verification_report / GATES / SELF_AUDIT 等是 observation reports、可作 Evidence | 明确：作为字节是 evidence（did 记录），其中 status / summary 是自报字段；升级为 was 必须补 §6 裁决记录 | 现状把自报状态写进报告；直接当 was 会复制旧绿 |
| 6 | §1 R7 的 observation 可由生产者任意产 | authoritative was 单写者＝审计层；执行器 / 定义层不能写 was；审计测量须先走执行留证 | 单写者落到 was |
| 7 | §8 L3 eligibility_now 派生 | 沿用，并补：Release 记录不得存 eligible / ok；freshness / STALE 只派生；派生视图清单与「绝不人工双写」规则 | 防双写 |
| 8 | §1 R2 digest 引用；CONTRACT §2 说 digest 缺一不可 | 明确所有跨对象引用（尤其 contract evidence / acceptance / gate_refs 与 was evidence_set）必须带 digest；缺 digest 的现状是待修缺口 | 现有 contract schema ref digest 可选 → Q-01 未决 |
| 9 | observation 可作 was 的书写，未区分 author | 定义 was 的状态类与冲突规则（UNKNOWN / STALE / CONFLICT fail-closed），同 κ 冲突不得投票 | 给出唯一裁决程序 |
| 10 | §3/§4 module / contract lifecycle 是对象 status | 明确它们是定义层的构成性 / 治理声明（规范效力），不是 was PASS | 避免「active 即通过」 |
| 11 | §8 L2「自动化 / gate 只能产 evidence 与 eligibility」 | 沿用并加：自动化审计角色可以被授权产 was，但必须可追、可复算，且不等于 release；人工不得凭身份直接产 was 而不走 derivation | 自动化审计可行但受约束 |

### 9.3 术语差异（ON-01 → ON-03）

- ON-01 的 was＝已登记声明 / 历史状态（宽）；ON-03 的 was＝证据裁决事实（窄）。registry 在册、risk accepted / fixed、CHANGELOG 历史、Release released 在 ON-03 分别是定义层构成性声明、治理声明 / 许可、did 历史 / 证据、授权决定，不是 was。
- ON-02 的 observation＝was 的载体形状；ON-03 将其拆为「自报」与「裁决」，并保留 envelope 作为裁决记录的形状。

## 10. 开放问题（交 owner；不替 owner 决定）

1. **审计角色登记与授权**：哪个角色 / 工具对哪个 suite 有 was 写权？自动化裁决是否允许同工具自跑自裁？如何登记 auditor id 与权限（ON-02 Q-09 未决）？
2. **definition_digest 规范化与 gate 唯一名**（ON-02 Q-03）：QA q0-schema-json 重复 [E]；definition_digest 覆盖哪些字段（规则 + evaluator + 阈值 + verdict 映射 + evidence_policy）。
3. **evidence_policy 的形态与语义**：每个 gate 必须声明「哪些 evidence 对某 subject 生效 / 取哪次尝试 / 有效期」；这是 ON-03 新增的 Gate 必填项，现状不存在。
4. **subject_digest 粒度**（ON-02 Q-10 / Q-05）：commit / tree / 工作树含未提交改动 / artifact set；commit 不足钉当前工作树。
5. **旧报告的迁移 / 身份**：现有 GATES / SELF_AUDIT / verify / conformance 报告里的 status / summary 应标 producer-reported 还是回溯补裁决？回溯裁决要引 gate 定义摘要与证据集合，且不能改原字节。
6. **canonical Run 缺口**（ON-02 Q-04 / R6）：verify / conformance / audit 无持久化尝试 → was 可写但 run_ref 只能 unknown；是否要求 run_ref 才是完整 was 由 owner 定。
7. **Contract Q-01 / Q-02**：schema required acceptance vs lifecycle acceptance_required:false；ref digest 可选；状态迁移是否 bump version。
8. **Release scope / version / 权限**（ON-02 Q-06）：scope 词表、豁免规则、发布责任人指定。
9. **ON-01 的宽 was 用词**是否在本体落地后更正，避免读者把 registry / risk 当 was。

## 11. 快照、实测与限制

- **快照**：00:14:56 +08 HEAD 5452eb5…；git status 仅 M app/results/GATES.json、M app/results/SELF_AUDIT.json。00:16 运行 freshness。
- **实测**：gates.json 9 族 40 checks，q0-schema-json 出现 2 次（id 重复，规则不同），check 对象无 status 字段；GATES.json head a1194815…，results 40＝38 PASS / 2 FAIL（QA0 q0-encoding、QA1 q1-core-test）；SELF_AUDIT head a1194815…，summary covered 15 / dimensions 18 / open 3 / p0 2 / p1 3；python scripts/windows_gates_freshness.py --check --json → ok=false，git_head 5452eb5…，gates_head=self_audit_head=a1194815…，issues 两条 stale，exit 1；verification_report summary 28 pass / 2 fail / 2 warn，declared report_items 32、expected_checks 57、verify_version v2.35、built_for_date 2026-12-15；conformance verdict non-conformant、26/27、root ec8da8f5…；contract_lifecycle draft acceptance_required=false（vs production contract schema required 含 acceptance — ON-02 Q-01）；risk.json head 2fb5814…，36＝19 fixed / 14 accepted / 3 open；QA1 q1-core-test gates.json argv [cargo, test]，GATES 条目 exit=101（期望 0）、summary passed 19 / failed 0。
- **读来源**：ON-01 / ON-02 全文；app/gates/gates.json；app/results/GATES.json；app/results/SELF_AUDIT.json；protocol/verification_report.json；protocol/conformance_report.json；protocol/contract_lifecycle.json；protocol/production/contract.schema.json（required）；app/docs/CONTRACT.md（第 58 行）；desktop/src/core/module_lifecycle.py（状态与缺省）；risk.json；windows_gates_freshness.py 实测。
- **未做**：未跑 verify.sh / pytest / cargo / MSBuild / run_gates；未重新生成 GATES / SELF_AUDIT / baseline / audit evidence；未逐个检查 schema；未实现任何 schema / 存储 / 工具；不改代码 / schema / GATES / baseline / tests list；不 commit、不 reset。唯一落盘＝本文件。
- **限制**：没有现成 canonical 实例；所有字段名 / shape 是提案 [P]；Timeline 的 tree / task 仅来自 lead 消息，仓库不可核验；HEAD / 工作区在并行会话中可能继续变化 → 本文实测是 00:14–00:16 快照。
- **设计偏差**：相比 ON-02，把 verdict 的制作权从「gate runner observation」改归「审计层裁决」；把 Release 归定义层治理；新增 gate 必填 evidence_policy / decision_procedure；把 ON-01 的宽 was 收窄。均未实施。
