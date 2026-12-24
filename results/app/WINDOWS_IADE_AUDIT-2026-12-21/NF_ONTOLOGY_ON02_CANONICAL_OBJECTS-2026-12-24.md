# NF 本体 · Canonical 六类对象设计（ON-02）

> 只读审计 + 本报告唯一落盘件。标题日期：2026-12-24（与文件名一致）；实际读取/快照：2026-12-25 00:03–00:14 +08:00。Timeline：`tree=tree-89b8fc11482685fa`；task=`onto-objects`（来自 lead 指派；本会话在仓库内检索不到该 tree/task，不当作仓库对象或证据）。
> 仓库：`D:/NinFenz`。快照：HEAD `a1194815b5fc54be1f2263ff501521cf1396e07b`；工作区已有并行会话改动 `M app/results/GATES.json`、`M app/results/SELF_AUDIT.json`，以及未跟踪 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/P02_SLOT_CRITIQUE/`（均非本任务产生）。ON-01 的快照是 HEAD `78070f4…`；本报告不复用其「当前」判断，引用其结论时均注明 ON-01。
> 性质：**设计提案，不是已批准 schema、不是新真源、不是实施**。不改代码/schema/GATES/baseline/tests；不 commit、不 reset。唯一落盘为本文件。

## 0. 读法与一页结论

图例：`[E]`＝仓内文件/字段实证（给路径）；`[P]`＝本报告提议（尚未存在，不是已批准 schema）；`[?]`＝未决，须 owner 裁决。除 §4 直接引用 `nf-contract/1` 既有字段外，文中状态词、字段名、ID 串都是**提案语义**，不是对现有 schema 的描述。

1. 六类对象回答六个不同问题：**unit** 什么是可寻址的生产单元；**contract** 对哪个 artifact digest 约束什么、如何验收；**gate** 可复用的判定定义是什么；**run** 哪一次尝试对哪个 subject 执行了什么；**evidence** 当时留下的不可变字节是什么；**release** 在哪个 scope/版本上封存了哪些产物与证据、谁做了放行决定。一样东西只应有一个主类身份。
2. 现状没有一条记录可直接当 canonical 实例：`nf-contract/1` 是唯一已有自洽 schema 的类，但 `protocol/` 内未检索到真实 `nf-contract/1` 实例（命中只在 `desktop/tests/fixtures/production/…` 夹具、报告提及与 `role_coordinates.json`）[E]。其余类的「定义」散落在多种载体里，缺统一身份/版本/生命周期。
3. **判定结果不是第七类对象。** Gate 只表示判定定义；「某 Gate 在某 subject 上的 verdict」是一条 **observation（观察）**：`gate@version × subject_digest × run × evidence × observed_at × producer`。它落盘就是 Evidence 的字节，检索索引是投影；不另立对象类。
4. **可变状态不是对象身份**：`nf-run/1` 的 `run.json` 是可回滚检查点；`run_id=plan_digest[:16]` 对同计划重跑不唯一。它是 Run 的原生运行态，不是 canonical Run。
5. **「不是 canonical 对象」是正常结论**：计划、订单、配方、收据（是 Evidence 的内容形状）、报告、风险项、政策、投影、版本面、Timeline task 都保留各自的本地权威；只有需要跨源比较时才引用六类之一。
6. 最大设计风险：六类都靠 `subject_digest + 版本化谓词 + 尝试 + 原始证据` 才能说话，而这些**现状都不齐**（尤其 Gate 无 definition digest / 无稳定唯一名、Run 无 attempt id、Release 无记录）。任一处拿旧词或旧数字冒充 canonical 状态，都会重演 ON-01 记录的「done vs partial vs accepted vs ok」冲突。

## 1. 设计规则（先定边界，再谈类）

- **R1 身份、内容、状态分开。** 身份不随内容变；内容快照用 digest 钉住；状态不是一个可到处复用的词。`object_id` 稳定，`digest` 指内容，版本只在原生确有版本语义时存在。
- **R2 引用要带摘要。** 跨对象引用必须带 digest（有 version 的再带 version）；未知 id、缺 digest、陌生版本 → `unknown` / fail-closed，不得当通过（对齐 `app/docs/CONTRACT.md` §2「引用钉：`{id, version, digest}` 三元组；digest 缺一不可；unknown 引用 fail-closed」）。
- **R3 状态各轴不得合并。** ①声明生命周期（Contract status、module 状态位）；②执行/进度事实（Run、step、job）；③判定观察（GATES/verify/audit 的 pass/fail）；④治理处置（risk 的 fixed/accepted/open、批准、Release 决定）；⑤协调（Timeline done）。每轴有自己的 owner 与证据；禁止一个词跨轴覆盖。
- **R4 只有 Release 能回答「现在能不能放行」，且只对精确 subject 回答。** 结论由 policy + 同 subject_digest 的证据/观察派生，并保留决定人/时间；不存在可长期持有的 `ok=true` 布尔。
- **R5 Gate 定义无结果；Evidence 无通过态；Run 无验收判定。** 把观察塞回定义或事实，就是伪状态。
- **R6 单写者、其余只读。** 每个对象只有一个权威 native 源/写者；UI、CLI、MCP、Timeline、派生报告只读/转发，不创制或覆盖域事实。
- **R7 观察信封 [P]。** 任何「X 在 subject S 上通过/失败/部分」的声明至少带：

      observation = {
        gate: <gate_id>@<gate_version>,      # 判定定义 [Gate]
        subject_digest: <sha256 或等价内容钉>, # 被判断的代码/产物/输入快照
        run_id: <run:<executor>:<attempt_id>>, # 哪一次尝试
        evidence: [<ev:sha256:...>],         # 原始记录（至少一条）
        verdict: <该 gate 的原生词>,           # 不统一成一个 bool
        observed_at: <ISO-8601>,
        producer: <谁/哪个工具>
      }

  缺任一项，或 subject_digest 已不是当前 subject 时，只能说 `unknown` / `stale`，不能复用旧结论。observation 不是第七类 canonical 对象：它是把四类连起来的断言形状；若落盘，其字节是 Evidence；若做索引，是投影。

## 2. 六类总表（细节见 §3–§8）

| 类 | purpose（一句话） | 权威 owner / 真源 [E] | canonical ID 候选 [P] | 版本 / 摘要 [P] | 生命周期 [P] | 写 / 只读 |
|---|---|---|---|---|---|---|
| **unit** | 稳定可寻址的生产单元（定义面） | kind 的原生作者面：04 模块文档+02 注册；03 管线；资产台账/asset_keys；protocol.yaml | `unit:<kind>:<native_id>`，kind∈{module,pipeline,asset,package} 起 | `content_digest`；可选 `native_version` | `active → deprecated → retired`；**现状只有 module 有此状态位**，其余记 `unknown` | 只有 kind owner/原生流程写；其余只读 |
| **contract** | 对不可变 artifact digest 的约束+验收声明 | 契约 issuer/owner + 治理批准人（`nf-contract/1` 自描述）；现无实例 | `contract:<nf:…>@<version>` | 整数 `version` + 记录 sha256；`artifact.digest` 钉 subject | 已有 `draft→active→deprecated→retired`（`contract_lifecycle.json`） | owner 写 draft；治理只改生命周期；运行器只读 |
| **gate** | 可复用的判定定义（谓词） | suite owner：verify.sh / app/gates / assertions.json / audit rules 等 | `gate:<suite>:<stable_name>@<definition_digest12>` | `definition_digest`（现不存在）+ `suite_version`（如 verify v2.35） | 提议 `active→deprecated→retired`；现状无字段 | 只有 suite owner 改定义；runner 只消费并在观察里引用 |
| **run** | 一次执行尝试（occurrence） | 执行器 owner（core ops / job / AI run / local run / 未来 verify runner） | `run:<executor>:<attempt_id>`，attempt_id 每次新 | `run_digest` = sha256(canonical 记录)；绑 subject/plan/inputs | 提议 `started→completed / failed / cancelled / interrupted`；终态写入后不可变 | 只有该执行器写一次终态；其余只读 |
| **evidence** | 不可变、可内容寻址的原始记录 | 记录的生产者；字节以存储件为准 | `ev:sha256:<64hex>`（对实际存储字节） | 身份＝摘要；无 version | 无状态机：写入即冻结；无「通过/有效」态 | 生产者 append-only 写一次；任何人只读；验签是新证据 |
| **release** | 选定并封存 artifact+证据的具名决定 | 发布责任人 + `release_policy.json` 的政策；现无记录 | `release:<scope>:<version>@<commit12>` + `release_digest` | `artifact_set_digest` + `release_digest`；commit/版本面 | 提议：`released`/`withheld` → `revoked`/`superseded`（追加新记录）；`stale` 是派生的 freshness，不是状态 | 具名发布人追加决定；gate/CI 只产证据；其它只读 |


## 3. unit —— 稳定可寻址的生产单元

**Purpose [P].** 给「可被引用/约束/装配/发布的内容单元」一个稳定身份：属于哪个 kind、原生 ID 是什么、原生真源在哪、按哪个内容摘要理解。Unit 是定义面，不是运行、不是判定、不是验收。

**权威 owner / 真源 [E].** 不新立总真源；按 kind 指向现有真源：

| kind | 原生真源（权威） | 既有 ID 形状（样例） |
|---|---|---|
| module | `04_模块库/*/*.md` 的 `machine_contract`（01 §1.1）；在册/挂载看 `02_联动注册表`（`desktop/src/core/registry.json` 自述是投影） | `M00`、`通用:M10`、`事件:M22`、`M50`、`M80` |
| pipeline | `03_管线库/*.md` 的 Pipeline YAML（01 §2） | `P00` / `P01` / `P90`、社区包管线 |
| asset | `05_资产库/provenance.json.assets[]` + `protocol/asset_keys.json` 键词表 + 包内 `nf-asset` 头 | `STYLE_DNA`、`TECH_RULES`、`CONCEPT_GRAPH` … |
| package | `community/*/protocol.yaml` 的 `package.id`（01 §6.1） | 包 id（= 包目录名） |

**ID 方案 [P].** `unit:<kind>:<native_id>`。`<kind>` 是首版闭集 `{module, pipeline, asset, package}`，新增 kind 须显式改本体；`<native_id>` 原样保留（可含 `:`，如 `unit:module:通用:M10`）。不用路径、显示名、层位 `Pxx`（与管线 id 同形）或 conformance 等级当身份/区分符。`unit:module:M00`、`unit:pipeline:P01`、`unit:asset:STYLE_DNA` 是**形态示例**，不是新注册项。资产条目（如 `CONCEPT_GRAPH` 内的 `D14-01`）是 key 之下的子地址，首版不单列为 canonical unit [? §11 Q-08]。

**version / digest [P].** `content_digest = sha256(权威原生快照的实际字节)`；可选 `native_version`（仅原生已有：asset 的 `version`、package 的 semver；module 没有独立模块版本，`machine_contract.schema="1"` 是投影 schema 版本，不能当 unit 版本）。身份不随 digest 变；内容变 → 新 digest，旧 digest 仍可追溯。`machine_contract.conformance` 的 L0–L3 是「声明 ≤ 可证级别」的信任档（01 §1.2）[E]，不是版本，也不是生命周期或判定。

**生命周期.** module：文件元信息行的 `状态: active|deprecated|retired`（缺省 active；deprecated/retired 不得被引用）[E `desktop/src/core/module_lifecycle.py`、check24]。其余 kind：pipeline/package 未见生命周期字段；asset 台账 `assets[].status` 见过 `active`，但未见状态迁移规则 [E]。提议 [P] 统一用 `active → deprecated → retired`，但对没有该字段的 kind **`lifecycle` 只能报 `unknown`，不得默认 active**；由各 kind owner 决定是否补齐。见 §11 Q-07。

**不变量 [P].**
- U1 id 一经登记不改；文件移动/改名不改 id；kind 是 id 的一部分；id 不复用。
- U2 内容变 → 新 `content_digest`；不得用同一摘要表示两份内容；旧摘要保留可读。
- U3 `registration`（是否在册）、`mount`（层上 active/available）、`lifecycle`、`conformance Lx`、`observed run/gate` 是**五种不同关系**，不合并成一个 status。已注册 ≠ 已通过；已挂载 ≠ 有效；active ≠ 当前判定通过。
- U4 conformance L2 = 在册 + 被管线引用（01 §1.2）[E]，只是可证等级，不可写成「验收通过」。
- U5 引用 Unit 必带 digest（有版本同时带）；unknown / digest 不符 fail-closed。
- U6 运行态记录禁止反写 Unit 定义；deprecated/retired 由 owner/治理改，不由执行器自动改。

**谁能写 / 谁只读.** 只有该 kind 的原生作者面/维护者按各自变更流程写定义；`registry.json` 等投影由维护者/生成器出，不因投影存在就成为 canonical Unit。执行器、验证器、review 工具、UI、CLI、MCP、Timeline 只读；在册/挂载改动只由注册表维护者写。

**必填链接 [P].** `authority_ref`（原生真源相对路径 + 定位，如 `04_模块库/通用类/M10_节拍推进.md#machine_contract`）；kind；`content_digest`。可选：`native_version`、`registration_ref`（02/registry 条目）、`contract_refs`（约束此 unit 的 Contract id+version+digest）。在册/挂载/conformance 作为查询时派生关系，不进 Unit 本体。

**最小字段 [P]（语义形状，不是 JSON Schema，未落盘）。**

    unit_id: unit:<kind>:<native_id>
    kind: module | pipeline | asset | package
    native_id: <原样 native id>
    authority_ref: <原生真源路径 + 定位>
    content_digest: sha256:<64hex>
    native_version: <可选；原生确有才写>
    lifecycle: active | deprecated | retired | unknown

## 4. contract —— 对 artifact digest 的约束与验收声明

**Purpose.** `nf-contract/1` 的既有描述是「生产/治理双平面的唯一共享边界对象：以 artifact digest + constraints + acceptance 声明双方可校验的约束」[E `protocol/production/contract.schema.json`]。Canonical Contract 就取它：约束/验收是声明（should），不是某次验证结论。

**权威 owner.** 契约的署名 issuer（`id` 的 `nf:` 命名空间拥有者）+ 治理批准人；当前没有 issuer 注册表，`protocol/` 内也没有真实 `nf-contract/1` 实例 [E 检索见 §12]。谁有权把状态置 active 须由 owner 明确 [? §11 Q-09]。

**ID 方案 [P].** 取现有 `(id, version)`：`contract:<nf-id>@<version>`，如 `contract:nf:windows-freshness@1`（**示例，不是已存在契约**）。`id` 形如 `^nf:[^\s]+$`，`version` 为 ≥1 整数 [E]。身份＝id 族 + 版本；记录另计 `record_digest = sha256(canonical(契约 JSON))`。

**version / digest.** 版本是整数；`artifact.digest`（64hex）钉住被约束对象，`artifact.kind ∈ doc|data|code|package`，`artifact.path` 可选 [E]。内容/状态一旦改变应是新版本新记录 [P]（现有 `contract_lifecycle.json` 未规定状态迁移必须 bump，见 §11 Q-02）。

**生命周期 [E].** 直接取 `protocol/contract_lifecycle.json`：

| status | 可消费 | 可被新引用 | 证据/验收义务 | 含义 |
|---|---|---|---|---|
| draft | 否 | 否（references_allowed=false） | evidence_min 0；acceptance_required=false | 未生效草案，不得被外部引用/消费 |
| active | 是 | 是 | evidence ≥1（引用可解析）+ acceptance ≥1 + 每条约束可核 | 生效契约，可被引用与消费 |
| deprecated | 否 | 仅 existing-only | evidence ≥1、acceptance ≥1；保留历史可核 | 既有引用可读，不得新增引用 |
| retired | 否 | 否 | evidence ≥1、acceptance ≥1；证据保留、不得静默删除 | 不得被引用/消费，证据留审计 |

**不变量 [P，除非标注 E].**
- C1 顶层 `additionalProperties:false`；`constraints` ≥1，约束 id 形如 `C-001`，severity 仅 MUST/SHOULD/MAY，rule 非空；`artifact.digest`/ref digest 为 64 位小写 hex（E）。
- C2 状态义务按上表强制：draft 不得被引用；deprecated 不得新增引用；retired 不得再引用；证据必须保留（E，`contract_lifecycle.json`）。
- C3 状态是**声明生命周期**，不是验证结论；`evidence` 数组存在 ≠ 当前通过。要再说「现在通过」，必须有针对同一 artifact digest 的新 observation（§1 R7）。
- C4 `evidence`/`acceptance` 是引用钉，不是内嵌证据本体；解引用要校验 digest。现有 schema 的 ref 里 `digest` 可选 [E]——提议 canonical 引用必须带 digest（对齐 CONTRACT §2），见 Q-02。
- C5 不可原地改条款/artifact/acceptance；改任一 = 新版本/新摘要。状态迁移同样追加新版本、旧版保留 [P]（待确认 Q-02）。
- C6 每条约束的可核方法应由 Gate 实现并在合同（或索引）中指向 gate id+version；不被任何 gate 实现的约束不能算「可核」[P]。
- C7 不得把 `machine_contract.conformance=L1/L2` 当 `status=active`；也不要把 `nf-contract` 与域级 `*_contracts.json` 混同。

**谁能写 / 谁只读.** 作者写 draft；治理/批准人只按状态机改生命周期；运行器、验证器、UI/CLI/MCP/Timeline 全部只读；未知 status/version 读失败即拒绝（fail-closed）。状态变更应留批准者的具名记录（Evidence），而不是运行器改字段 [P]。

**必填链接.** `artifact{digest,kind,(path?)}`；`constraints[]`；`acceptance[]`；按状态要求 `evidence[]`。建议新增（[P]，现 schema 无）：`gate_refs[]`（约束如何被判定）、`owner`（署名责任人）、`supersedes`（上一版本 digest）。

**最小字段（E = 现 schema 必填/可选；P = 提议）。**

    schema: "nf-contract/1"                       # [E]
    id: "nf:..."                                  # [E] ^nf:[^s]+$
    version: <integer >=1>                        # [E]
    artifact: {kind, digest:<64hex>, path?}       # [E]
    constraints: [{id:"C-001", rule, severity?}]  # [E] minItems 1
    acceptance: [{id, digest?}]                   # [E] minItems 1（所有状态都必填，见 Q-01）
    evidence: [{id, digest?}]                     # [E] 可选；active/deprecated/retired 按生命周期须 ≥1
    status: draft|active|deprecated|retired       # [E]
    record_digest: sha256(canonical(record))      # [P] 计算值，不是现有字段


## 5. gate —— 可复用的判定定义

**Purpose [P].** 可复用的判定定义（谓词）：判定对象是哪类 subject（什么 digest 范围）、依据什么规则/阈值、由哪个 evaluator 执行、verdict 用哪套原生词。**Gate 是定义，不含任何一次结论。**

**权威 owner.** suite owner（定义所在载体的维护者）。现有定义载体分属不同 suite，没有统一 gate 注册表：

| suite（候选 [P]） | 现有定义载体 [E] | stable_name 现状 [E] |
|---|---|---|
| verify | `verify.sh` 的 `checkNN`；`protocol/verification_report.json.declared.verify_version` = v2.35、`expected_checks` = 57 | check 号是现行寻址（01 用 `nf explain <N>`）；suite 版本是整体 v2.35，无 per-check 版本 |
| windows-qa | `app/gates/gates.json`（schema `nf-app-gates/1`；9 个族 `gates[]`，共 40 条 `checks`） | check id **不唯一**：`q0-schema-json` 在 QA0 内出现 2 次（rules 不同）；不能直接当 stable_name |
| assertion | `protocol/assertions.json`（assertions 79 条，当前快照） | `assertions[].id` 可作候选 |
| audit | `audit/rules.json`（ON-01 记 166 条，scope 是冻结的 0.3.6） | 规则 id；属历史审计，不是当前 IADE 的 gate 集 |
| conformance | `protocol/conformance_report.json` 是结果；独立定义面本报告未核实 [?] | 不能把报告的 27/27 或 verdict 当定义 |

这些 suite 只是候选，不是 owner 已确认的枚举。**不是 Gate** 的近邻：QA0–QA8 是族；`verify_version` 是 suite 版本标签；v3 蓝图工单 G-01 是工单；`graph/2` 的 gate node、`plan/2` 的 gate step 与 `Sxx/gate.json {confirmed:true, by:"human"}` 是人工闸步骤/确认记录（见 §10）；`nf-human-gate/1` 报告是观察。它们都不能当本类 Gate。

**ID 方案 [P].** `gate:<suite>:<stable_name>@<definition_digest12>`。`suite` 与 `stable_name` 必须由 suite owner 给出唯一命名；`definition_digest` 是**单条定义的规范化摘要**（规则 + 判定 + 阈值 + 适用主体 + evaluator 引用），不是整个文件哈希——否则无关 check 改动会换掉全部 id。规范化口径与窗口内重复 check 的命名待 owner 定 [? Q-03]。历史结果必须 pin 当时的 definition_digest；定义改动 = 新 digest，stable_name 不得复用于不同语义。

**version / digest.** 现状没有 per-gate 版本；`verify.sh` 的 v2.35 只是 suite 级版本。**在 definition_digest 口径定下前，不应伪造 `gate:…@…` 串**；本报告只给出形态。`suite_version` 另存为粗粒度标签。

**生命周期 [P].** 提议 `active → deprecated → retired`（deprecated 后不得用于新判定，已有观察保留；retired 不得新引用）。**现状无任何 gate 生命周期字段**（E：定义载体中没有）；暂不设 draft（没有 gate 起草/审批流程）。Gate 定义不在时，历史观察可读但当前结论 `unknown`。

**不变量 [P].**
- G1 Gate 只有定义：无 `status/verdict/observed_at/evidence` 等结果字段；一次结果永远挂在 observation 上（§1 R7），不写回 Gate。
- G2 `stable_name + definition_digest` 唯一；改定义 = 新摘要；旧摘要保留，供旧观察解引用。
- G3 每条 observation 必须带恰好一个 gate_id@version；verdict 用该 gate 的原生词表（pass/fail/warn/error、passed/failed、ok/issue… 不强行归一成一个 bool）。
- G4 gate 必须声明适用 subject 类型（如 repo commit/snapshot、artifact digest、set of files）；对不上 subject 的观察无效。
- G5 suite 级聚合（例如「verify 全绿」「GATES 38 PASS/2 FAIL」）是**派生视图**，不反向作为任何 gate 的定义或状态。
- G6 缺 evidence、未知 gate/version、语料或工具版本不符 → `unknown`，不是 pass。
- G7 不同 suite 的专名不得互借（verify check ≠ QA check ≠ assertion id ≠ audit rule）；跨 suite 的同一语义若要对齐，由 owner 显式映射。

**谁能写 / 谁只读.** 只有 suite owner/维护者按各自治理流程改定义（verify.sh、`app/gates/gates.json`、assertions 等）；gate runner 只实例化执行并写 observation/Evidence，不改定义；UI/CLI/MCP/Timeline 只读。

**必填链接 [P].** `evaluator_ref`（执行它的脚本/命令/测试 + 版本或内容摘要）、`rule_ref`（规则原文或摘录位置 + 定义摘要）、`applicable_subject`（subject kind）。可选：`suite_version`、`contract_constraint_refs`（实现的是哪条 C-xxx）、`supersedes`。

**最小字段 [P].**

    gate_id: gate:<suite>:<stable_name>@<definition_digest12>
    suite: <suite vocabulary>              # 候选：verify / windows-qa / assertion / audit …
    stable_name: <suite 内唯一>
    title / purpose: <text>
    applicable_subject: {kind: <repo-snapshot|artifact|...>}  # kind 词表待定
    rule_ref: {source_path, selector, definition_digest}
    evaluator_ref: {tool, version, entry}
    verdict_vocabulary: [pass, fail, warn, error]   # 原生词；不同 suite 可不同
    suite_version: <e.g. verify v2.35>     # 粗粒度标签
    lifecycle: active | deprecated | retired    # [P] 现在不存在
    supersedes: <prior definition_digest>?  # [P]

    # 不含：status / verdict / observed_at / evidence

## 6. run —— 一次执行尝试

**Purpose [P].** 回答「哪个执行器、对哪个 subject/计划/输入、在哪次尝试里、以什么执行事实结束」。Run 是发生的执行事实，不是质量结论。

**权威 owner.** 产生它的 executor：它写自己的终态记录。现有生产者 [E]：`app/core/src/ops/run.rs`（`nf-run/1`）、`nf-job/1`、`nf-ai-run/1`、`nf-local-run/1`。没有跨 executor 的 canonical run 存储；本设计不要求先建总存储。

**ID 方案 [P].** `run:<executor>:<attempt_id>`。`executor` 取登记的稳定短名（词表未定 [?]）；`attempt_id` 必须**每次尝试新生成、在该 executor 内永不复用**（候选：ULID/UUID/128-bit 随机；不规定实现）。绝不拿 `plan_digest[:16]`、`run_dir`、step id、job id 当 canonical attempt id；原生 ID 放 `native_refs`。`nf-run/1.run_id = plan_digest[:16]` [E `app/docs/CONTRACT.md` §5.13、`app/schema/nf-run-state.schema.json`] → 同 plan 重跑会撞 id，不能当尝试身份。

**version / digest.** `run_digest = sha256(canonical(终态记录去掉 run_digest))` [P]；必须钉 `subject_digest`、`plan_digest`（或 definition_ref）、`input_digests[]`、executor 的工具版本。Run 是 occurrence，重试是新 run。

**生命周期 [P].**

    started → completed | failed | cancelled | interrupted

- `started`：尝试已存在但未终局；这期间只有执行器 working state / checkpoint（native，不是 canonical 记录）。
- `completed`：执行器按自己的流程跑到终点并产出它该产出的东西（含判定；`verify.sh` exit code=1 的校验失败仍是 completed 的尝试，verdict=fail 属于观察）。
- `failed`：执行器未能按定义完成本次尝试（内部错误/崩溃且留下终态记录）。
- `cancelled`：被显式取消。
- `interrupted`：进程丢失/中断且无正常终态。
- `awaiting_gate` / `stopped` / `completed`（`nf-run/1`）是**检查点**状态（enum 就是这三个）[E]：未终局的尝试，不是 canonical 终态词；`rollback` 改检查点也不改已写终态记录。step 的 `pending|done` 是步骤进度，不是 Run 状态。
- `nf-job.state` `queued|running|paused|failed|done`、`nf-ai-run.status` `queued|running|partial|done|failed|cancelled`、`nf-local-run.status` `accepted|rejected|failed` 都是 native 词 [E 各 schema enum]；只作 `native_status` 保留，不做同义替换。`nf-local-run` 的 `accepted/rejected` 是产出校验判断，属 observation/evidence，不是 canonical Run 结局。
- [?] resume 同一尝试还是新 attempt、rollback 后重算是否新 attempt：本报告提议「resume 续同一 attempt；回滚/重新发起 = 新 attempt」，待 owner 确认（Q-04）。

**不变量 [P].**
- R1 一次尝试一个 ID；一 ID 只属于一个 executor + subject + plan。重试/重跑是新 Run，可用 `retry_of` 链到前一次。
- R2 Run 只承载执行事实，不承载验收：无 `passed/accepted/rejected/valid` 这类 canonical 结局；不把 `done/completed/accepted` 混成一个词。
- R3 subject/plan/inputs 必须 digest 钉住；缺 subject_digest 的 Run 不能成为任何判定的依据。
- R4 终态记录追加写一次后不可变；checkpoint 文件可重写（回滚）但不是 canonical 记录；旧终态保留。
- R5 一次 Run 可对应多条 observation（如 verify 一次跑多 check），observation 靠 run_id 汇入；不能把每个 check 当新 Run。
- R6 没有持久化尝试的工具（现在 verify/conformance/audit 只见报告/stdout）不能声称有 canonical Run；旧报告不能反推一个尝试 [?]。这是一条真实缺口，不是实现要求。

**谁能写 / 谁只读.** 只有拥有该尝试的执行器写自己的终态 Run 记录（一次）；治理/审计/UI/CLI/MCP/Timeline 只读；人类不能编辑终态（可另行追加说明作为 Evidence）。执行器实现者负责 mint attempt_id 并写 subject_digest。

**必填链接.** `subject_digest`；`plan_digest`（或 definition ref）；`executor{name,version,digest?}`；`started_at`/`ended_at`；终态；`native_refs`；`evidence_refs`（终态证据）。可选：`retry_of`、`gates_evaluated[]`（也可从 observation 侧导出）。

**最小字段 [P].**

    run_id: run:<executor>:<attempt_id>
    executor: {name, version, digest?}
    subject_digest: sha256:<64hex>
    plan_digest: sha256:<64hex>       # 或 definition_ref；不能空
    input_digests: [sha256...]
    started_at: ISO-8601
    ended_at: ISO-8601
    termination: completed | failed | cancelled | interrupted
    exit_code: <int, optional>
    native_refs: [{kind, id, status?, path?}]   # e.g. nf-run/1, job id, local run_id
    evidence_refs: [ev:sha256:...]              # 终态证据
    run_digest: sha256(canonical(record sans run_digest))
    producer: <who/what>


## 7. evidence —— 不可变、内容寻址的原始记录

**Purpose [P].** 当时留下、可作为依据的不可变记录：原始报告、stdout/stderr、收据、批准、签名包、快照、diff。Evidence 是「字节」，不是有效性判定。

**权威 owner.** 写它的生产者（executor、gate runner、人工确认采集器、账本写入者）；字节以实际存储库为准，没有统一 evidence store [E]。存储/保留策略的 owner 另定。

**ID 方案 [P].** `ev:sha256:<64hex>`，hex = **用户保存的那串确切字节**的 SHA-256。若记录为 JSON 且按 `nf-canonical/1`（CONTRACT §2）存储，则该字节就是 canonical 字节。与 ON-01 的候选「规范化后的摘要」有意不同：证据即字节；重新缩进/重排的副本是另一条 Evidence。若 owner 要「逻辑 JSON 规范化 id」，请改名区分 [? Q-05]。原生 id（`r_*`、`brc_*`、`j_*`…）不全局唯一 → 只进 `native_refs`，不能拼成 canonical id。

**version / digest.** 无 version：身份 == 摘要。改写任何一字节 = 新 id，旧 id 永远可查。跨对象引用 `ev:sha256:<hex>` 即自带摘要。

**生命周期.** **没有状态机**；写入即冻结（唯一状态可称 `frozen`）。不存在 `valid/current/pass` 状态。保留/删除是保留策略的外部记录（删除也只追加 tombstone/记录，不修改 evidence）；签名/验签是**关于**该 evidence 的新证据 [P]。

**不变量 [P].**
- E1 字节不可变、append-only；同一 id 必是同一字节；写入相同内容只去重，不重写。
- E2 Evidence 本体不带权威 verdict；生产者写入的 `validation`、`signature`、`status` 只是自报字段，不因存在就通过；签名只证字节未被篡改（`nf-iade-receipt/1` 描述原文「签名只证明字节未被篡改」）。
- E3 每条 evidence 必须可答「关于什么」：至少一个 `subject_digest`（或 `about[]`）；能带 `run_id` 就要带。
- E4 Evidence 不等于 gate 观察：要支持「通过/失败」还须 §1 R7 的 observation，绑定 gate_id@version、run_id、verdict。
- E5 同 id → 同字节；想「修正」就写新 Evidence 并指向被取代的 id，不删除旧条。
- E6 一个 Evidence 可含多条结果（如整份报告）；从它导出逐条观察的解析规则必须可复算，否则只能当原始记录。
- E7 引用缺 digest / 文件缺失 → `unknown`，不是 pass。

**谁能写 / 谁只读.** 任何被授权的生产者 append-only 写一次（executor、runner、人工确认采集器、账本写入者）；所有人可读；验证工具只能对 Evidence 产新 Evidence（验签结果、重放结果、比对结果），不能回写原 Evidence。UI/CLI/MCP/Timeline 只读。

**必填链接.** `subject_digest`/`about[]`（至少一）；`producer`；`captured_at`；`native_refs[]`（原生载体）。若用于判定：`run_id` + `gate_id@version`。可选：`media_type`、`byte_length`）。

**最小字段 [P].**

    evidence_id: ev:sha256:<64hex>
    bytes_digest: sha256:<64hex>        # == evidence_id
    byte_length: <integer>
    media_type: <e.g. application/json | text/plain | application/octet-stream>
    captured_at: ISO-8601
    producer: <who / which tool+version>
    subject_digest: sha256:<64hex>      # 或 about: [digest...]
    run_id: <optional>
    gate_refs: [<gate_id>@<version>...] # optional；仅当它能说明结果
    native_refs: [{kind, id, path?}]    # r_*, brc_*, receipts entry, file path …
    # 注意：nf-evidence/1 是没有顶层 id 的一种原生 payload（含 artifact/input_shas/plan_sha/graph_sha/validation/provenance/signature/tool_versions/created_at）[E]

## 8. release —— 选定并封存 artifact+证据的具名决定

**Purpose [P].** 在某个 `scope` 的某个 `version` 上，选定一组 artifact、列出所依赖的同主体证据/观察，并记录具名责任人放行/阻断的决定。它是「现在能不能放行」的唯一 canonical 来源，且只对 record 内的 subject 精确成立。

**权威 owner.** 具名的发布责任人（人类维护者）+ 政策 owner（`protocol/release_policy.json` 定义 required_artifacts/version_faces/freeze_chain，但它是 should，不是决定 [E]）。自动化/gate 只产证据与 eligibility，**不得自宣 released** [P]。

**ID 方案 [P].** `release:<scope>:<version>@<commit12>`，配 `release_digest`。`scope` 的词表现在不存在（release_policy 没有 scope 字段）[? Q-06]；`version` 按 scope 自己的版本面（pyproject 1.0.5、app/version.properties 0.4.0-preview.2、mcp_package 1.0.5 是不同轴，不能捏成一个）。`nf-change-set.release {release_id, linked_by, linked_at}` 是人工关联的外来字符串 [E schema defs]，只作 native_refs，不是 canonical id。

**version / digest.** `commit` 全 40hex（或显式 subject_digest）；`artifact_set_digest = sha256(canonical(排序后的[{kind,name,sha256,size?}]))` [P]；`release_digest = sha256(canonical(record 去掉 release_digest))` [P]。任何一项变（artifact/证据/决定）→ 新 digest/新记录；旧记录保留。

**生命周期 [P].**
- **只有存在具名决定时才有 canonical Release 记录**；候选 manifest（RC_MANIFEST 等）只是输入/证据，不是 Release。
- 记录里 `decision`：`released` | `withheld` | `revoked`；`withheld` 后修复再放行 = 新记录（可 `supersedes` 旧 digest）；`revoked` = 追加撤销记录；被后来的记录指为 `supersedes` 的旧记录称 `superseded`（派生）。**任何转换都是追加新记录，不改旧记录。**
- `stale` 不是生命周期状态，是**派生 freshness**：当查询的当前 subject_digest ≠ record 的 subject_digest（例如 HEAD 又移动）→ 旧决定不再是当前结论。
- `eligibility_now`（不存，查询时算）：`eligible | blocked | incomplete | stale | unknown`。blocked=有必需 gate 的 fail 观察；incomplete=缺必需 artifact/证据；stale=subject 变了；unknown=policy/gate/version 不认识。无政策豁免则 gate fail 不能靠 accepted 风险或旧 audit 100 翻绿。

**不变量 [P].**
- L1 必钉 scope、version 面、commit/subject_digest、artifact_set_digest、policy_ref@version；不得只用单一 `ok` 或某一个版本号。
- L2 决定须有具名 `decided_by`（责任人）+ `decided_at` + `reason`；自动机只能 withheld/产证据，不能自宣 released。
- L3 `ok/eligible` 不长期存储；它由 policy + 同 subject 的 observation/evidence 派生。旧证据可读，但不自动变当前。
- L4 所有 artifact 内容寻址；必须验的 artifact 缺失/digest 不符 → incomplete/blocked，不是 pass；签名状态是被观察的字段，不假设已签。
- L5 Release 不能覆盖 gate fail：only policy 明示的豁免规则可把 fail 变 eligible，且豁免本身要有证据。risk 的 accepted、Timeline done、旧 audit/verify/blueprint 数字不能覆盖。
- L6 revoked/superseded 是追加记录；旧记录不可删改。
- L7 多版本面按 scope 分开；没有统一 `version` 之前，release 的版本不能从任一 version face 单独推出。
- L8 发布的证据必须覆盖 commit 后的实际工作树（若存在未提交改动，commit 不足以钉 subject → subject_digest 应包含实际输入 digest）[? Q-05]。

**谁能写 / 谁只读.** 具名发布责任人/维护者追加决定记录；CI/gate runner 只写 evidence/observation；UI/CLI/MCP/Timeline 只读；不能编辑过去决定，只能追加撤回/替代记录。当前没有任何组件写 canonical Release（缺口）。

**必填链接.** `policy_ref`（id + version/digest）；`commit/subject_digest`；`artifact_set_digest` 与 `artifact_set[]`；`evidence_refs[]`（同 subject 的）；`decided_by/at/reason`；`native_refs[]`（如 RC_MANIFEST、RELEASE_GATE、RELEASE_ARTIFACTS）。可选：`supersedes`、`gate_observations`（或内含于 evidence）。

**最小字段 [P].**

    release_id: release:<scope>:<version>@<commit12>
    scope: <policy 认可的范围>              # 词表待定 [?]
    versions: {<face>: <version>, ...}     # 或多值字段；不对不同产品轴做统一
    commit: <full 40hex>  / subject_digest
    artifact_set: [{kind, name, sha256, size?, signed?}]
    artifact_set_digest: sha256:<64hex>
    policy_ref: {id: "nf-release-policy/1", digest: sha256:<...>}
    evidence_refs: [ev:sha256:...]         # 同 subject_digest 的
    decision: released | withheld | revoked
    decided_by: <named human>
    decided_at: ISO-8601
    reason: <text>
    supersedes: <prior release_digest>?
    native_refs: [...]
    release_digest: sha256(canonical(record sans release_digest))

## 9. 状态词对照：同一个词在不同轴的合法归属

| 现词 / 字段 | 出处 [E] | 在 canonical 模型里是什么 |
|---|---|---|
| module 元信息 `状态: active/deprecated/retired`（缺省 active） | `desktop/src/core/module_lifecycle.py`、check24 | Unit(module) 的声明生命周期；只对 module kind 实证，不外推 |
| `machine_contract.conformance` L0–L3 | 01 §1.2 | Unit 的声明-可证等级（信任档），不是 lifecycle、不是 verdict |
| registry `modules[].mounts[].status=active` | `desktop/src/core/registry.json` | mount 关系投影；不是 Unit lifecycle；registry 自身是 02 的投影 |
| contract `status` draft/active/deprecated/retired | `protocol/production/contract.schema.json`、`contract_lifecycle.json` | Contract 的声明生命周期 |
| `nf-run/1.status` stopped/awaiting_gate/completed | `app/schema/nf-run-state.schema.json` | 可变检查点的原生状态；不是 canonical Run 终态；awaiting_gate/stopped = 未终局 |
| `steps[].status` pending/done | `nf-run/1`（CONTRACT §5.13） | 步骤进度，不是 Run 或对象的完成 |
| `nf-job.state` queued/running/paused/failed/done | `app/schema/nf-job.schema.json` | job 原生状态；done 只是 job 原生的（待映射），不等于 canonical completed |
| `nf-ai-run.status` queued/running/partial/done/failed/cancelled | `app/schema/nf-ai-run.schema.json` | AI 编排原生状态；partial 不是对象的部分完成 |
| `nf-local-run.status` accepted/rejected/failed | `app/schema/nf-local-run.schema.json` | accepted/rejected 是产出校验判断 → observation/evidence；不是 canonical Run 结局 |
| verification_report `summary` pass/fail/warn/error；`items[].status` | `protocol/verification_report.json` | 某次样本报告的观察值 → Evidence；不是对象状态，也不是 Gate 定义 |
| `GATES.results[].status` PASS/FAIL；SELF_AUDIT dimensions status | `app/results/GATES.json`、`SELF_AUDIT.json` | 某 head 快照上的观察；不是 unit/gate 的 state |
| conformance_report `verdict/passed/total` | `protocol/conformance_report.json` | 某次报告观察值（ON-01 记 26/27、non-conformant） |
| `risk.json` items `status` fixed/accepted/open | `results/app/WINDOWS_IADE_AUDIT-2026-12-21/risk.json` | 治理处置（claim/决定），不是六类字段；沿用即可，不得拿去覆盖 gate |
| Timeline task `done` | lead 消息（仓库无 schema） | 协调词，不是验收 |
| RELEASE_GATE `ok`/`hashes_ok`/`all_signed` | `results/app/RELEASE_GATE-2026-12-07.json` | 对 12-07 manifest 的观察，不是 Release 状态 |
| legacy audit 100.0 | `audit/report.md`（ON-01 引） | 历史审计快照；不是当前结论 |

## 10. 现有记录映射：六类实例 or 不是 canonical 对象

判定原则：**定义 → unit（若它是被引用的生产单元）；约束 → contract（仅 nf-contract/1）；谓词 → gate；尝试 → run；字节 → evidence；封存决定 → release；其余是投影/观察/政策/协调，明确标「不是 canonical 对象」。**「目标类」不等于「已是 canonical 实例」：现状没有记录满足完整最小字段，下表说缺什么。

| 现有记录 / 载体 | 判定 | 归属 / 理由 | 成为 canonical 实例还缺什么 |
|---|---|---|---|
| `04_模块库/*/*.md` `machine_contract` + `02`/registry | unit 的 native 定义 | Unit(module)；`machine_contract` 是 Unit 声明，**不是 Contract** | canonical unit 信封（content_digest 等）；别把 conformance 当状态 |
| `03_管线库` Pipeline、`community/*/protocol.yaml` package、`05_资产库/provenance.json` assets/asset_keys | unit 的 native 定义 | Unit(pipeline/asset/package) | 同上；package/asset 的 lifecycle 目前 unknown |
| 资产条目键（如 CONCEPT_GRAPH 的 D14-01） | 子地址，首版不是 canonical unit | 仅作为 asset key 下的条目引用 | 无跨包统一条目登记前不升级 [? Q-08] |
| `nf-contract/1`（`protocol/production/contract.schema.json`；实例仅夹具） | **contract**（唯一已有自洽形状） | 生产/治理共享边界对象 | 真实实例、owner、状态迁移规则、digest 钉；见 Q-01/Q-02 |
| `protocol/schema/contract.schema.json`（`machine_contract` schema）、`protocol/*_contracts.json`（asset/data/capability/endpoint…） | **不是 canonical Contract** | Unit 声明 schema / 域契约词汇与政策；同名不同物 | — |
| `protocol/schema/release.schema.json` | **不是 Release** | 是 `nf-release-policy/1`（release policy）的 schema，名字误导 | — |
| `verify.sh` checkNN、`app/gates/gates.json` checks、`protocol/assertions.json` assertions、`audit/rules.json` | gate 定义候选（多 suite） | Gate；无统一 envelope | stable_name（QA 有重复）、definition_digest、生命周期；见 Q-03 |
| QA0–QA8 族、verify_version v2.35、蓝图工单 G-01 | **不是 Gate** | 族 / 版本标签 / 工单 | — |
| graph/2 的 gate node、plan/2 的 gate step、`Sxx/gate.json {confirmed:true, by:"human"}`、`nf-human-gate/1` | **不是 Gate** | 人工闸步骤 / 确认记录 / 观察报告 | — |
| verification_report、GATES、SELF_AUDIT、conformance_report、`audit/evidence/<commit>/meta.json`、`nf-build-gate-report/1` | 不是对象，是**观察报告** | 可作为 Evidence 的字节内容；内含 verdict/status | 要 usable 需 observation 信封（§1 R7）＋ gate@version |
| `app/core/src/ops/run.rs` 的 `run.json` `nf-run/1` | **不是 canonical Run** | 可回滚检查点；run_id=plan_digest[:16] 不唯一；可当 native_ref | attempt_id、不可变终态记录、subject_digest；见 Q-04 |
| `nf-job/1`、`nf-ai-run/1`、`nf-local-run/1` | run 类**原生记录**（不是 canonical Run） | 各自 executor 的 native run；状态词各异；local-run accepted/rejected → 校验判断 | 同上；先有 executor 短名→canonical attempt 映射 |
| `nf-run-lock/1`、`nf-input-fingerprint-lock`、dry-run/can-build/provenance/source-card 等 | **不是 canonical 对象** | 锁/预检/解释报告；可作 Run 的输入 digest 或冻结为 Evidence | — |
| `nf-assembly-plan/2`、`nf-production-order/1`、graph/2、`nf-md-spec/1`、`nf-recipe/1`、模板、draft、suggestions | **不是 canonical 对象** | 计划/订单/规格/配方/草稿文档（artifact）：被 Contract.artifact、Run.plan_digest 或 Evidence 引用；要约束它们就写 Contract | — |
| `nf-evidence/1` | evidence 的 native payload | 无顶层 id；被内容寻址；`validation` 为自报；signature 只证完整性 | ev digest 身份、subject_digest、producer 等信封 |
| `nf-iade-receipt/1`（r_*）、`nf-build-receipt/1`（brc_*）、`nf-task-confirm-receipt/1`、`nf-human-confirmation/1`、`nf-approval/1`、`protocol/RECEIPTS.json` entries | **evidence 原生记录** | 收据/批准/证明/签名 → Evidence；**receipt 不是第七类**；native id 不全局唯一 | ev 内容寻址 + native_refs；签名/批准只证它们声称的事 |
| `audit/evidence/<commit>/meta.json`、evidence_snapshot、build_record、closure ledger、risk.json 整份冻结 | evidence | 审计/快照/台账字节（当冻结） | 绑定 subject_digest/run 才有观察含义 |
| `risk.json` items、DEBT_LEDGER、REMEDIATION-STATUS | **不是 canonical 对象** | 治理 claim/处置；fixed/accepted/open 不是六类字段；可引 evidence | 不能替代 gate/pass 或 release |
| `RC_MANIFEST-2026-12-07.json`、`RELEASE_ARTIFACTS-*`、`RELEASE_GATE-2026-12-07.json` | **不是 canonical Release** | 候选 manifest / 文件清单 / 观察输入；RC 无 id、ARTIFACTS-12-21 无 commit、GATE ok=false 只对 12-07 | scope/version 面/commit/artifact_set_digest/policy_ref/决定人；见 Q-06 |
| `protocol/release_policy.json` | **不是 canonical 对象** | 政策（should），Release.policy_ref 的输入 | — |
| `nf-change-set/1.release` {release_id, linked_by, linked_at} | **不是 canonical release id** | 人工关联的外来字符串；仅 native_refs | 需 owner 给映射 |
| CHANGELOG、VERSION-MATRIX、README、`pyproject.toml` 1.0.5、`app/version.properties` 0.4.0-preview.2、mcp 1.0.5 | **不是 canonical 对象** | 版本面/历史/展示（不同轴，不能相加成一个版本） | — |
| `nf-object-type/1`、`nf-object-instance/1`、`nf-object-check/1`、`nf-object-address/1`、`nf-address-*.json`、`nf://` URI | **不是 canonical 六类** | 另一套用户对象建模/地址子模型；`nf://` kind 枚举、pin 语义都不是本 ontology；不可直接当 canonical id | 需单独 crosswalk [? Q-08] |
| `nf-dataset-contract/1`、`nf-slot-task/1`（槽位任务合同）、`nf-point-unit/1` 等带 contract/task/unit 字样者 | **不是 canonical Contract/Run/Unit** | 域级数据契约、任务单、要点单元；同名不同物 | — |
| registry.json、capability-*.json、event_registry、mcp_package、blueprints、checklist、baseline 数字 | **不是 canonical 对象** | 投影 / 注册 / 叙述 / 建议 / 历史快照；只在需要时作为 Evidence 或引用 | — |
| Timeline tree/task 及其状态词 | **不是 canonical 对象** | 协作记录；无仓库 schema；只能引用上述对象 | — |


## 11. 矛盾、缺口与开放问题（不掩盖）

- **Q-01 Contract draft 义务自相矛盾 [E].** `protocol/production/contract.schema.json` 的 `required` 含 `acceptance` 且 `minItems:1`（所有状态都必须有）；`protocol/contract_lifecycle.json` 却说 draft `acceptance_required:false`、`evidence_min:0`。即 schema-legal 的 draft 仍必须带至少一条 acceptance，与生命周期文本不一致。本报告不替它选边；canonical Contract 落地前需 owner 选：放宽 schema 或修订 lifecycle。另：`acceptance`/`evidence` 的 ref 只必填 `id`，`digest` 可选 [E]，弱于 CONTRACT §2「digest 缺一不可」；本报告 [P] 取更严的带 digest。
- **Q-02 Contract 状态迁移与 id 治理未定 [?].** `contract_lifecycle.json` 只给状态义务，未规定「改 status 是否 bump version/digest」；本报告 [P] 取「任何迁移 = 新版本记录，旧版保留」。`id` 的 `nf:` 命名空间没有 issuer 注册表/所有权规则；`protocol/` 内未检索到真实 `nf-contract/1` 实例（仅夹具）。谁有权 set active 未定 [? Q-09]。
- **Q-03 Gate 无稳定唯一名与定义摘要 [?].** `app/gates/gates.json` 40 条 checks 中 `q0-schema-json` 在 QA0 内出现 2 次（规则不同）；`GATES.results[].check` 因此不是唯一键。`verification_report` 的 `declared` 明说 report_items=32 ≠ expected_checks=57，且 items[].id 形状如 `purity`，不是 checkNN，不能 1:1 当 gate id。`verify_version=v2.35` 是 suite 级版本；没有 per-gate definition_digest。本报告给的 `gate:<suite>:<name>@<definition_digest12>` 是形态，**不是可立即生成的 ID**；需 suite owner 定 suite 词表、QA 重复命名、definition 规范化范围、生命周期归属。
- **Q-04 Run 的 attempt 身份与持久化缺口 [?].** `nf-run/1.run_id=plan_digest[:16]` 同计划重跑撞 id；`run.json` 无时间戳、无绝对路径、键序 canonical 且可回滚，CONTRACT §5.13 明说「要记时间必须升版 `nf-run-state/2` 并在实例里声明 `x-digest-exclude`，不许在原地加字段」[E]。所以 canonical Run 不能是给 `nf-run/1` 原地加字段。没有 executor 短名词表与 attempt_id mint 规则；`verify`/`conformance`/`audit` 目前只有报告/stdout，没有持久化尝试记录。resume 同尝试 or 新尝试、rollback 后重算是否新尝试待裁决（[P] 提议：resume 续用、rollback/重发新尝试）。
- **Q-05 Evidence 身份与 subject 粒度 [?].** `nf-evidence/1` 无顶层 `id`，需接受 `ev:sha256:<hex>`；本报告 [P] 取「确切存储字节」而 ON-01 候选写「规范化摘要」，两者不同需 owner 定名/固定。evidence 的 `validation` 是生产者自报、`signature` 不独立验证正确性。subject_digest 对 repo 类 evidence 应是什么（commit、tree、还是含未提交改动的输入摘要）未定——当前工作区 `GATES.json`/`SELF_AUDIT.json` 已被并行会话改动，只看 commit 会漏掉工作树差异。现有原生 id 多族（r_、brc_、j_…）不全局唯一，且没有统一 evidence store。
- **Q-06 Release 无记录、scope 词表缺失 [?].** 仓内无 canonical release schema/id（`protocol/schema/release.schema.json` 其实是 `nf-release-policy/1` 策略 schema）；`RC_MANIFEST-2026-12-07.json` 有 date/commit/versions/artifacts/blockers 但无 id、无 policy_ref；`RELEASE_ARTIFACTS-2026-12-21.json` 只有 schema/files，无 commit；`RELEASE_GATE-2026-12-07.json` 是 gate 观察（`ok=false`）不是决定记录。`release_policy.json` 没有 `scope` 或 per-scope 要求。`nf-change-set` 的 `release_id` 是外来字符串、无映射。不同版本轴（pyproject 1.0.5 / app 0.4.0-preview.2 / MCP 1.0.5 / TUI 1.0.0；ON-01 记）不能捏成一个；scope 词表、eligibility 规则、决定人权限都需 owner 定。
- **Q-07 生命周期并非六类都有实证 [?].** 只有 module 有 status 位与引用禁则（check24），Contract 有 lifecycle JSON；pipeline/package 未见 lifecycle 字段，asset 台账 `status` 只见过 active、无迁移规则；Gate/Run/Release 的状态词全为本报告 [P]。`conformance` L0–L3 不能借用。对无字段的 kind，本报告取 `unknown` 而非默认 active。
- **Q-08 同名不同物 / 地址体系冲突 [?].** 「contract」至少 4 义（`machine_contract`、`nf-contract/1`、`*_contracts.json`、`protocol/mme_contract.json` 等域件）；「object」有 `nf-object-type/1` / `nf-object-instance/1` 的用户对象建模；「gate」有 plan 人工闸 step 与 verify/QA 判定；「unit」有 `nf-point-unit/1`；文件名 `release.schema.json` 装的是 policy。`nf-object-address/1` 的 `nf://` kind 枚举是 `order/document/module/asset/block/slot/run`，pin 有 revision/version/digest，和 canonical 六类 id 不同且未覆盖六类；**不能直接互当 ID**，需另立 crosswalk。资产条目键（如 `D14-01`）在各 key 内存在，但无跨包条目注册，首版不升为 canonical unit。另：`nf-object-address` 的 `run` 子地址是否等于唯一 attempt，未核实，勿假设。
- **Q-09 权限/批准边界未成文 [?].** 现有只有 `contract_lifecycle.can_reference()`、module 的 deprecate/restore 与审批文件（`nf-approval/1`）；没有「谁可把 Contract 置 active、谁可 deprecate Unit/Gate、谁可 release、是否必须人类」的统一角色模型。本报告 [P] 提议具名人类责任人 + 治理审批；在 owner 确认前不执行。风险台账的 `accepted` 也不能自动豁免 gate fail。
- **Q-10 旧观察怎样变「当前」未定 [?].** 现有 GATES/SELF_AUDIT 用 `head` 表示快照（当前快照两边都是 `a1194815…`），freshness 有专门检查；本设计把它一般化为 `subject_digest` 绑定 + 派生 freshness。但每类 subject 的计算范围（commit 或 tree、是否含工作树、artifact set 规范化、门禁定义版本）都要 owner 分别定，不能一个 `sha256` 走天下。

**需优先裁决的 6 件事（按依赖顺序）：** ① 是否接受「只有 `nf-contract/1` 是 Contract、`machine_contract` 不是」；② Gate 的 suite 词表 + stable_name + definition_digest 口径；③ Run 的 executor 词表 + attempt_id mint + 只认终态记录；④ Evidence 的 `ev:sha256` 字节口径与 subject_digest 粒度；⑤ Release 的 scope/version 面/决定权限与 record 形状；⑥ Contract draft 冲突与状态迁移规则。未决前，本报告中的 ID/状态词只可用于讨论，不可写进 schema 或当现有事实引用。

## 12. 快照、来源与限制

- **快照 [E 实测].** 2026-12-25 00:10 +08: HEAD `a1194815b5fc54be1f2263ff501521cf1396e07b`；`git status --porcelain` 显示 `M app/results/GATES.json`、`M app/results/SELF_AUDIT.json`（并行会话写入）与未跟踪 `results/…/P02_SLOT_CRITIQUE/`。这两个结果件此时 `head` 均为 `a1194815…`；GATES `results` 40 条 `PASS=38 / FAIL=2`；SELF_AUDIT `summary` covered=15 / open=3（只作快照，不是本报告的验证结论）。ON-01 报告的快照是 HEAD `78070f4…`、GATES/SELF_AUDIT head `b8d1e8e…`、未跟踪 P01——均已过时，读时以文件为准。
- **实际只读来源.** ON-01 报告；`01_核心协议.md`（§1–§7 及 §1.x 迁移注记中相关条）；`06_Agent执行协议.md` §5/§7；`app/docs/CONTRACT.md` §1–§3、§5.12–5.13、§5.13.1 等；`protocol/production/contract.schema.json`、`protocol/contract_lifecycle.json`、`protocol/RECEIPTS.json`、`protocol/approvals/protocol__conformance_report.json`、`protocol/verification_report.json`、`protocol/assertions.json`、`protocol/release_policy.json`、`protocol/asset_keys.json`；`app/gates/gates.json`、`app/results/GATES.json`、`SELF_AUDIT.json`；`app/schema/` 下 nf-evidence、nf-iade-receipt、nf-build-receipt（build_receipt/）、nf-build-gate-report、nf-run-state、nf-job、nf-ai-run、nf-local-run、nf-object-address、nf-object-type、nf-object-instance、nf-change-set（change_set/）、nf-production-order、nf-assembly-plan-v2、nf-asset 等形状（仅读 field/title/required 级摘要）；`desktop/src/core/module_lifecycle.py` 前 120 行；`desktop/src/core/registry.json`；`05_资产库/provenance.json`；`results/app/RC_MANIFEST-2026-12-07.json`、`RELEASE_GATE-2026-12-07.json`、`RELEASE_ARTIFACTS-2026-12-21.json`、`results/app/WINDOWS_IADE_AUDIT-2026-12-21/risk.json`。ON-01 引用的 audit 166 条、蓝图 v1–v3、`REMEDIATION` 等本报告未重新复跑，只沿用 ON-01 的说法。
- **未做.** 未改任何代码/schema/GATES/baseline/tests；未 commit/reset；唯一落盘为本文件。未运行 verify.sh、pytest、MSBuild、run_gates、freshness，也没有声称任何门禁结论；未实现六类任何 schema/存储/CLI。Timeline 的 tree/task 只来自 lead 指派文本，仓库检索无此 id，无法核验它的原始对象/枚举。
- **设计偏差 / 取舍.** ① `@ev:sha256:<hex>` 取实际字节而非 ON-01 的「规范化后摘要」；② 把「是否构成 canonical 实例」与「现有原生记录」分开：现状全部 native，无一 canonical 实例；③ 明确把「观察」排除在六类之外，作为连接四类的断言形状；④ Gate/Run/Release 的生命周期是提案，不是现状。没有任何生产实现或 schema 因此生效。
