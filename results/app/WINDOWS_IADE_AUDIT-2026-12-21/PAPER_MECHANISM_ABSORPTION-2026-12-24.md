# 论文机制吸收审计：可语义绑定、可精确拼装的 NF 构件

> 审计日期：2026-12-24 · Timeline：`tree-9feff3696d8fd064` / `bp-lit-absorb` · 类型：**只读审计 + 本报告**（唯一落盘件）。
> 读者：内部方案输入（results/app 下审计档案）。**不是**公开承诺、**不是**立项文件、**不是**质量评级。

## 0. 结论摘要

NF 在「契约 → 摘要 → 检查点 → 门」这一面已经很厚：模块机读契约与边界冻结（223 件已签）、管线静态干跑（110 管线 / 229 执行模块）、`plan/2` 顺序执行与检查点、`nf-provenance/1` 来源锚、`order-can-build` 的存在性见证、`slot-task` 的 task→submission→acceptance 链、`context_packer` 的预算/引用/注入清洗、`asset contract` 四面判据。**「可精确拼装」的骨架在，缺的是更细粒度的语义绑定与可逆压缩；「异步吸取」也不应重复造这些已有件。**

三个最大缺口（按与用户目标的贴近程度排序）：

1. **逐槽位/逐句的「有证据的自评」**：门的粒度是 artifact / task / acceptance（PASS-WARN-FAIL 或 issues），没有 Self-RAG 式的分段评审判据（relevant / supported / useful 等离散标签 + 证据跨度 + 阈值），也没有 GraphRAG 式的 helpfulness 打分与 map-reduce。→ 原型 P-02。
2. **上下文与检索的「位置 / 顺序 / 路由 / 循环」**：`context_packer` 有硬预算与确定性，但未读到首尾位置策略、位置置换夹具、运行时 conditional/loop 路由或分支融合；`plan/2` 执行器只认顺序 step（module / operation / gate）。→ 原型 P-01。
3. **子模块粒度的合同保持宏（可逆压缩）与渐进展开**：NF 的最小装配单位是整模块 + 槽位（`granularity` 的 paragraph / slot 目前 fail-closed）；没有 SkillZip 式的 section 级节点、typed ports、verifier 可达性校验、可逆展开与 name/contract/outline/source 分级 hydration。→ 原型 P-03。

另有两个「已有但可加深」的面：DSPy 式「签名 → 可替换技术模块 → 以指标编译」的回路缺失（NF 只有契约与门，没有候选生成/选择）；依赖类型式的「值依赖义务 + 复合见证」缺失（NF 已有 can-build witness 与 provenance，可作轻量落点）。

## 1. 审计方法与证据口径

- **论文**：arXiv abs 页面 + arXiv HTML 全文，2026-12-24 抓取；11/11 成功（HTML 全文转文本后在本地只读摘录，临时文件在系统 TEMP，不在仓库）。版本见下表。
- **NF**：读 `01_核心协议.md`（415 行，最后更新 2026-11-12）、`STRATEGY.md`（尤其 §〇、§三）、`docs/` 下 module_signature / asset_contract / output-validation / context-packer / pipelinerun / patterns / decision-layer / combos / domain-packs / knowledge / assembly-runtime；`app/docs/IADE.md`；`app/docs/CONTRACT.md` 的 §5.12–5.13（plan/2 执行器）、§5.5–5.7（md-spec / 装配 / 校验）、§5.55（slot-task）；`desktop/src/core/` 的 gate_engine / gate_graph / gate_router / grain_units / retriever / claim_labels / concept_graph / grounding 等模块 docstring；`protocol/module_signatures.json` 实读 count=223。
- **证据标记**：`[P]` 论文原文机制；`[N]` 仓库实读（本轮打开的文件/数据）；`[D]` 文档快照数字（标注日期，本轮未全量重跑）；`[H]` 工程假设/原型提案（未验证）。
- **不声称**：未穷尽全仓（desktop 与 app 双实现面很大）；未跑全量 verify；未调用任何外部模型、未做外部实测（封闭式发育期，按作者裁决）；未改任何代码 / 门禁 / conftest / baseline / tests list；未 commit。

| # | arXiv | 版本（日期） | 简称 |
|---|---|---|---|
| 1 | [2407.21059](https://arxiv.org/abs/2407.21059) | v1 · 2024-07-26 | Modular RAG |
| 2 | [2310.03714](https://arxiv.org/abs/2310.03714) | v1 · 2023-10-05 | DSPy |
| 3 | [2404.16130](https://arxiv.org/abs/2404.16130) | v2 · 2025-02-19 | GraphRAG |
| 4 | [2310.11511](https://arxiv.org/abs/2310.11511) | v1 · 2023-10-17 | Self-RAG |
| 5 | [2307.03172](https://arxiv.org/abs/2307.03172) | v3 · 2023-11-20 | Lost in the Middle |
| 6 | [2003.03785](https://arxiv.org/abs/2003.03785) | v1 · 2020-03-08 | Dependently Typed KG |
| 7 | [2412.15588](https://arxiv.org/abs/2412.15588) | v1 · 2024-12-20 | NeSyCoCo |
| 8 | [2608.29596](https://arxiv.org/abs/2608.29596) | v2 · 2026-09-28 | Agentic Skills 综述 |
| 9 | [2608.05604](https://arxiv.org/abs/2608.05604) | v1 · 2026-08-06 | SkillZip |
| 10 | [2607.08028](https://arxiv.org/abs/2607.08028) | v1 · 2026-07-09 | From Prompts to Contracts |
| 11 | [2305.16291](https://arxiv.org/abs/2305.16291) | v2 · 2023-10-19 | Voyager |


## 2. 论文机制逐篇（2–4 条/篇，落到工程）

### 2.1 arXiv:2407.21059 · Modular RAG（LEGO-like 可重配置）

- **机制 1｜六类模块 × 可换算子。** 把 RAG 系统拆成 Indexing（chunk 优化、结构组织）、Pre-retrieval（query expansion / transformation / construction）、Retrieval（retriever 选择、微调）、Post-retrieval（rerank / compression / selection）、Generation（微调、verification）、Orchestration（routing / scheduling / fusion）六类；每类是可插拔的算子集合（multi-query、sub-query、HyDE、step-back、Text-to-SQL/Cypher、RRF 等）。模块化发生在「算子」而非只在「整条管线」。`[P]`
- **机制 2｜路由 Routing。** `f_r: Q → F` 把查询映射到一条 flow。三类打分：metadata/keyword 路由用关键词交集归一化 `|K_i ∩ K'_j| / |K'_j|`；semantic 路由对意图集做 softmax 取 argmax；hybrid 用权重 α 线性混合二者后 argmax。决策依据是「输入 → 选哪条 flow」，不是固定一条流水线。`[P]`
- **机制 3｜调度 Scheduling。** 三档判官：规则（token 概率 ≥ τ 才接受，否则重生成）、LLM 判官（prompt 内判，或带特殊 token 的微调式如 Self-RAG / Toolformer）、知识图谱引导（从 KG 抽推理链节点再检索/生成）。它们决定「继续、停止、还是再检索一轮」的循环控制。融合 Fusion 则有 LLM 摘要式融合、按 query 相似度 softmax 加权的集成（`p(y|q,D^q)=Σ p(y|d,q)·λ(d,q)`）、RRF 排名融合。`[P]`
- **机制 4｜五种 flow pattern。** linear / conditional（routing 决定下一模块）/ branching（并行多分支）/ loop（迭代检索生成）/ tuning（微调检索器 / 生成器 / 双边）；可作为管线形态的检查清单。`[P]`
- **NF 落点与判定。** 已有：`01_核心协议.md` §1/§2 的模块↔管线正交（I1/I3）、§2 `structure.type` 已含 linear|loop|branch|fold|parallel|nested|custom|techdoc；`nf pipeline dryrun`（docs/pipelinerun.md：110 管线 / 229 执行模块 / hard 0 / advisory 1100，2026-12-14 快照）；`docs/combos.md` 的五条不变量是**编译期**组合闭包。缺：`app/docs/CONTRACT.md` §5.12–5.13 的 `plan/2` 执行器只有顺序 step，executor ∈ {module, operation, gate}，未见运行时 conditional / loop / 多分支结果融合；`docs/decision-layer.md` 的 `choice/noul/score` 与 `stub` 适配器未读到接入 plan/2 分支。**判定：结构/静态面已有；运行时编排（routing / scheduling / fusion）缺。**

### 2.2 arXiv:2310.03714 · DSPy（声明式 LM 调用编译成自改进管线）

- **机制 1｜Natural-language Signature。** 用「输入字段 → 输出字段（+ 可选 instruction）」声明文本变换（如 `question -> answer`；字段可带 prefix / description）。字段名本身给语义角色，框架负责格式化与解析，取代手写 prompt 模板；DSPy 还会把签名展开成给 LM 的指令。`[P]`
- **机制 2｜参数化 Module 与同签名替换。** `Predict(signature, LM, demos)` 可调用；`ChainOfThought` 只是在签名上 `prepend_output_field(rationale_field)` 再调一次 `Predict`，`ReAct` / `ProgramOfThought` / `MultiChainComparison` 同理。同一签名可 drop-in 换推理技术，模块可任意组合成程序（define-by-run），编译时跟踪每条 trace。`[P]`
- **机制 3｜Teleprompter / Compiler 三段。** ① 候选生成：递归找全部唯一 Predictor，模拟 teacher program（可带高温度多次采样），用**指标**过滤出通过的 trace，自举中间步骤的 demonstrations（训练集只需最终输出标签，中间标签可缺）；② 参数优化：在候选 demonstrations / instructions 上做 random search、Optuna 等选择，或 BootstrapFinetune 微调；③ 高阶程序优化：以 teacher program 采样示范来监督 student，组合 teleprompters。`[P]`
- **NF 落点与判定。** 已有：`01_核心协议.md` §1.1 的 `machine_contract`（id / inputs / outputs / events / interfaces / io_types / conformance）、§1「替换模块须满足相同 inputs/outputs/events」；`docs/module_signature.md`：7 个边界字段冻结重签（223/223 已签）；`app/docs/CONTRACT.md` §5.55 的 slot-task output_schema 与 constraints 白名单。缺：`io_types` 只有粗 kind（string|integer|number|boolean|array|object|event|state|untyped），不是字段级自然语言签名 + 解析器；没有「示例/演示可参数化」的 module 变体；没有任何以 metric 驱动的 candidate→select→bootstrap 编译回路（verify 是 PASS/FAIL 门）。**判定：契约层已有（不重做）；字段级签名与编译回路缺。**

### 2.3 arXiv:2404.16130 · GraphRAG（Local to Global、query-focused summarization）

- **机制 1｜LLM 建图索引。** text chunks → LLM 抽 entities / relationships / claims，并为每个元素生成短 description（domain few-shot 可定制）；同名元素多次抽取后聚合，实体/关系 description 被总结，重复关系次数成为边权。作者基线用 exact string matching 做实体对齐（软对齐可换 prompt/代码）。`[P]`
- **机制 2｜层级社区（Leiden）+ 预算内摘要。** 用 Leiden 递归求子社区，直到叶社区；每一层是节点集的一个 mutually exclusive, collectively exhaustive 划分，支撑 divide-and-conquer 全局摘要。叶社区按节点度（prominence）顺序往 context 里塞元素摘要直到 token 上限；高层的子社区摘要（更短）迭代替换元素摘要（更长）直到塞得下。`[P]`
- **机制 3｜Map-Reduce 全局回答。** 对给定层级：把 community summaries 随机 shuffle 后切成 token 大小的块（防相关信息挤在一个窗口）；并行生成 intermediate answer，并让 LLM 打 0–100 helpfulness 分，0 分过滤；再按 helpfulness 降序把 intermediate answers 塞进最终 context，生成 global answer。`[P]`
- **机制 4｜全局 sensemaking 的评估题生成。** 由 corpus 描述生成 K 个 persona × N 任务 × M 题（K=N=M=5 → 每数据集 125 题），要求「需理解整个语料、不依赖低层事实检索」，用于检验 global question 答案的 comprehensiveness / diversity。`[P]`
- **NF 落点与判定。** 已有：`desktop/src/core/concept_graph.py` 的概念图门禁（结构/图论/证据面 provenance 强度）；`desktop/src/core/grounding.py` 的锚点回验（标点空白归一 + token 重叠阈值；其 docstring 自述接线属后续波次）；`docs/context-packer.md` 的 `max_chars` 硬上限 + `citation_rate=100%` + 截断必 `truncated=true`；`docs/knowledge.md` 的 contract/reference 权威分层与三档证据晋升。缺：未见 community 层级摘要、helpfulness 0–100 打分与过滤、map-reduce 式全局回答；`context_packer` 预算截断是确定性切片，不是按分数选择。**判定：证据/锚点已有；分层全局摘要与评分式 map-reduce 缺。**

### 2.4 arXiv:2310.11511 · Self-RAG（自反式检索增强）

- **机制 1｜四类 reflection token。** `Retrieve ∈ {yes, no, continue}`（何时检索）；`IsRel ∈ {relevant, irrelevant}`（检索段与问题相关否）；`IsSup ∈ {fully supported, partially supported, no support}`（生成陈述是否被该段支持）；`IsUse ∈ {5,4,3,2,1}`（回答对问题是否整体有用）。它们是扩词表后的特殊 token，由 generator 作为普通 next-token 预测生成；segment 论文取句子，可推广到任意段。`[P]`
- **机制 2｜分段推理 + 自适应检索。** 每段先预测 Retrieve：yes → 检索 top-K 段落，对每段生成候选 + IsRel/IsSup/IsUse 评审判据；no → 直接生成再给 IsUse。可用阈值（归一化后的 `P(Retrieve=Yes)` 超过阈值）替代硬判，随任务调「多检索保事实」还是「少检索保自由发挥」。`[P]`
- **机制 3｜带评审判据的 segment-level beam decoding。** 每段分数 `f(y_t,d) = p(y_t | x,d,y_<t) + S(critique)`，`S` 是各评审判据 token 归一化概率的线性加权和；权重随任务设定；也可对 IsRel / IsSup / IsUse 设硬阈值（论文附录给出各 critique token 的阈值示例）做 hard control。`[P]`
- **机制 4｜critic 独立训练再蒸馏给 generator。** 用 GPT-4 按各 token 组指令生成监督（每组 4k–20k），训练独立 critic（与 generator 同底模）；再离线把 critic 在生成文本中插入 reflection token 来构造训练数据，最后用标准下一词目标训练 generator 自己产生评审判据。`[P]`
- **NF 落点与判定。** 已有：`verify.sh` check 族（PASS/WARN/FAIL）、`docs/output-validation.md`（形态/契约/引用拒收、失败码与 `nf-output-report/1`）、`slot-task` 的 checks[]（id/kind/verdict/path/message；失败即 NF-STASK-021/022）、`nf-provenance/1`（fragment→activity→slot 来源）、`desktop/src/core/grounding.py`。缺：门是 artifact / task / acceptance 粒度，未读见 per-claim / per-sentence 的「相关 / 被支持 / 有用」离散标签 + 证据跨度 + 阈值重试；`claim_labels.py` 的 label（core-contract / product-hypothesis / default-pattern / example）是规格主张的认识论强度，不是「是否被证据支持」。**判定：独立 critic（门）思想已有；分段 typed critique + 证据跨度 + 阈值缺。**


### 2.5 arXiv:2307.03172 · Lost in the Middle（长上下文的 U 形位置效应）

- **机制 1｜位置是自变量：U 形性能曲线。** 把 gold 文档放在输入上下文的 beginning / middle / end：性能在首或尾最高（primacy / recency bias），中段显著下降；论文实测 GPT-3.5-Turbo 在 multi-document QA 中段低于 closed-book 的 56.1%。扩展上下文模型也不必然更会用上下文（与其 extended-context 对照表现相近）。`[P]`
- **机制 2｜可复用的受控实验设计。** 两个任务：多文档 QA（变化文档总数 = 上下文长度；变化 gold 文档的位置）与合成 key-value 检索（给 JSON 键值对，问某 key 的 value）。两个维度分别控制：长度 × 位置；再按位置重复统计。`[P]`
- **机制 3｜工程读法。** ① 「塞更多/更长上下文」不是单调增益，检索条数与位置需当设计变量；② 打包不是只截到预算内，还要决定「什么放头尾」；③ 对打包/排序/检索策略的验收应包含位置置换（position permutation）夹具与失败可见性。`[P][H]`
- **NF 落点与判定。** 已有：`docs/context-packer.md`——`max_chars` 硬上限、`spec_ref` / `citations` 永不截（只可截 summary）、超预算必 `truncated=true`、角色隔离（author/reviewer/governance）、抗注入（summary 命中可疑指令即替换并计数）、同 ids/预算/角色逐字节一致（稳定排序）、`citation_rate` 必须 100%。缺：打包契约未读见首尾放置策略（must_keep 优先 / 头尾槽位）、未读见位置置换夹具、`truncated` 清单是否逐条列出被截内容需实跑确认。**判定：预算/引用/抗注入已有；位置策略与位置敏感性验收缺。**

### 2.6 arXiv:2003.03785 · Dependently Typed Knowledge Graphs（查询即类型、见证即答案）

- **机制 1｜Queries-as-types, answers-as-witnesses。** 把查询编码成 dependent record type：主字段是答案（如 father : Person），次字段是「它满足的条件」的证明；项（term）就是该查询的 witness。取答案 = 投影主字段；无/一个/多个 inhabitant 对应无/唯一/多答案；解释性来自 witness 本身。`[P]`
- **机制 2｜依赖记录抽象与 coercion。** `Record Father (x : Person) := { father :> Person; proof_father : FatherOf x father }`：同一 tactic 可构造 `Father sasha`、`Father malia` 等；`father :>` 让查询项可被当 Person 用。类型依赖值（参数 x），这是比普通「类型标签」多的表达力。`[P]`
- **机制 3｜复合查询靠 witness 组合 + 自动化 tactic。** 把复杂查询分解为子查询，用已构造的子查询 witness 拼复合 witness；Coq 中把 `eapply c; constructor` 收成自定义 tactic `dqt c`（DTKG Query Tactic）；构建者可解释、可自动。代价：Coq 原型、非规模系统，论文只是 proof of concept。`[P]`
- **NF 落点与判定。** 已有：`order-can-build` 的 `witness = {selection[id@version], fills{slot→id@version}, cost, covered_requirements, witness_digest}` + `unsat_core`（CONTRACT §5.13.3）——已经是「存在性证明项」的雏形；`nf-provenance/1` 的 fragments / activities / agents / edges / gaps 与 `nf-source-card/1`（CONTRACT §5.13.2）是「回答→来源」的解释链；`machine_contract.io_types` 是 coarsely typed。缺：值依赖的义务（「若 A 槽选了这个模块，B 槽必须满足 P」）没有一等表达；没有 coercion / 复合查询 tactic / 可复算的复合证明项（witness 只是一次搜索的投影，不跨步骤复合）。**判定：存在性见证部分已有；依赖类型表达力、复合证明缺。**

### 2.7 arXiv:2412.15588 · NeSyCoCo（神经符号概念组合器）

- **机制 1｜依赖结构增强符号程序生成。** 对自然语言查询做依存解析，把依存序列（如 `[square, pobj, to, ADP, [the, blue]]`）与原查询拼接后交给 LLM，生成更对齐的符号程序（`point(lambda x: blue(x) and square(x))`）。给 LLM 的「结构化绑定线索」= 依存边。`[P]`
- **机制 2｜谓词用分布式表示连到神经模块。** 用词分布式表示作为谓词表示，把 lexically-motivated predicates 接到神经模块，从而不必用一组预定义的固定谓词；处理语言变体与新概念。`[P]`
- **机制 3｜归一化后的 soft composition。** 先归一化各谓词输出分，再用面向任务语义的 soft 组合函数合成——让每个谓词相对同等贡献、组合可微。`[P]`
- **NF 落点与判定。** NF 是确定性、可机读、非神经训练的装配底座；「可微神经模块 / 图像感知」不适面。可借的只有：① 用结构化线索（而不是自由文本）做槽位→候选的语义匹配；② 多源分数先归一化再加权合成。NF 已有：`01_核心协议.md` §3 `asset_match(key, profile)` 的画像匹配；`app/docs/CONTRACT.md` 的 import 映射建议带 `confidence + rationale`（段落→slot / code_block→example）；`docs/combos.md` 的闭包校验。**判定：神经符号/可微部分不适面；分数归一化与「结构化线索绑定」可作 P-02 的小借法。**

### 2.8 arXiv:2608.29596 · A Systematic Survey of Agentic Skills（综述）

- **机制 1｜Skill 六元组。** `s = (A, I, C, T, π, E)`：激活条件、过程指令、执行约束、工具接口、执行策略、预期效果；用它与 prompt / episodic memory / stateless API call 划界。属于可复用的 externalized procedural knowledge。`[P]`
- **机制 2｜能力包含（capability containment）。** 激活前置：`A(x_t,g)=1 ⇒ T_s ⊆ T_permitted(x_t)`；任何 `T_s ⊄ T_permitted` 即 privilege escalation。静态审计与运行时沙箱是两个面。`[P]`
- **机制 3｜渐进披露 + 九阶段生命周期。** progressive disclosure：先读轻量元数据，真正执行时才加载完整实现（元数据→激活→全文）。生命周期：发现 → 编写与表示 → 存储 → 动态检索路由 → 组合编排 → 执行/修复 → 持续适应 → 经验评估 → 安全治理。`[P]`
- **机制 4｜安全面：注入与声明-实现落差。** 攻击面包括 markdown/HTML 注释中的间接 prompt injection、tool 权限滥用等；综述引用的审计里（n=49,943 skills）约 80% 与声明行为有偏差。运行期防线：契约式 pre/post 不变量 + 失败给 counterexample；工具交互式复核；LLM judge 有迎合偏差，需 hybrid verifier。`[P]`（综述自引的数字，非本报告实测）
- **NF 落点与判定。** 已有：`desktop/src/core/retriever.py` docstring 明言「Discovery 轻量：每 Hit 只带元数据卡片…全文按需在装配/选择时加载（对齐 Agent Skills 渐进披露 Discovery/Activation 两层）」；`docs/context-packer.md` 的抗注入与 `citation_rate`；`docs/knowledge.md` 的 visibility（public ⊂ internal ⊂ restricted）与时效；`docs/decision-layer.md` / `nf-capability-*` schema 与 MCP ingress consent；`docs/module_signature.md` 的边界冻结；`01_核心协议.md` §1.1 的「零矛盾投影」/ check16·28。缺：`machine_contract` 没有显式六元组中的 A（激活条件）、C（执行约束）、E（预期效果）（`plan/2` 的 step 才有 `effects[]`，是 plan 不是 module）；未见 name→contract→outline→source 四级 hydration 枚举（retriever 是元数据 vs 全文两层）。**判定：渐进披露/安全/生命周期部分已有；六元组字段与细粒度 hydration 可补。**


### 2.9 arXiv:2608.05604 · SkillZip（合同保持的图压缩 / 可逆宏）

- **机制 1｜Sec2Graph：把 skill 变成 section 级程序图。** 每个 section 是带角色的节点：role signature、resource family、I/O shape、verifier tags、依赖/弱序边、来源指针；从 trigger 节点到 verified output 终端节点，形成带显式起止/依赖/动作/校验的结构化过程。跨 skill 可指向共享 canonical prototype，但每次出现仍是独立 occurrence（保留 skill 归属、局部边、来源指针）。`[P]`
- **机制 2｜MotifZip：合同保持的宏替换（可逆）。** 候选从执行接口兼容的 bucket 出发沿依赖边生长，而不是无约束频繁子图挖掘；occurrence 冲突定义 = 共享内部节点或端口不相容。宏含 typed ports、executable contracts、verifier hooks、source expansion pointers。准入三条：① 接口稳定（I/O 端口、role signature、资源需求跨出现一致）；② 执行闭合（依赖在 motif 内或经 port 显式暴露）；③ verifier 仍可达（每个改状态的操作其 verifier 在宏合同内或从宏输出可达）。收益分 `Δ(g)=freq(g)L(g)−L(M_g)−L(rule_g)+α·Reuse(g)−λ·Cut(g)−μ·Risk(g)`，按 Δ 降序贪心重写；展开是逆操作，恢复 source-grounded 图。`[P]`
- **机制 3｜PathHydrate：预算内的最低充分渲染。** 查询时在压缩图上路由，取一个紧凑且 dependency-closed 的子图；缺执行角色则修复；把每个宏按最低足够层级渲染：name → contract → outline → full source。`[P]`
- **机制 4｜ReZip：随证据演进。** 新 skill 到来时复用兼容宏、把反复出现且合同合法的残余提升成新宏；执行证据（多次触发展开、verifier 失败、下游修补）用于提高 hydration 细节、拆分或退役高风险宏。`[P]`
- **NF 落点与判定。** 已有：`pipeline dryrun` 的依赖/事件闭包（steps/edges/tokens/issues）；`docs/module_signature.md` 的边界冻结；`desktop/src/core/retriever.py` 的两层加载；`app/docs/CONTRACT.md` §5.13 的 `granularity{module,paragraph,slot}` 中 module 默认 true，paragraph/slot 为预留层且置 true 时执行器 fail-closed（`NF-ASM-013`）；`docs/combos.md` 的资产只读借阅（不复制）。缺：section 级节点/typed ports/verifier 可达性/可逆展开/宏字典/每层 hydration 均未在已读面见到；`granularity` 粒度仍是整模块 + 槽位。**判定：缺（与「可精确拼装」目标最贴近）；可先做 scratch 原型 P-03。**

### 2.10 arXiv:2607.08028 · From Prompts to Contracts（可审计企业 LLM harness）

- **机制 1｜Harness engineering：把行为从 prompt 搬进 code-owned 契约。** 控制层（code 拥有）负责 source gates、routing rules、claim eligibility、answer contracts、trace generation、validation；manifests 定义允许的源，routing metadata 把问题绑到实体，answer contract 定义可见回答，trace 记录答案如何拼成。确定性的留给 code/清单/schema/校验件，LLM 只负责在组合边界做措辞（replaceable composition boundary）。`[P]`
- **机制 2｜source→claim 分层。** raw documents → evidence records → runtime-eligible claims → maintained wiki context → reader-facing answers；wiki 只是紧凑上下文，source manifests 与 source-backed claims 才是权威（分层而非同层互抄）。`[P]`
- **机制 3｜系统化验证设计。** 固定场景集 + fault injection（故意破坏契约，确认 validator 能抓）；模型替换测试（3 个 hosted models × 30 scenarios × 3 repeats = 270 runs，temperature 0.2；harness 拥有的 checks 全过，失败只出现在模型措辞侧并被记录）；执行层消融（只用 prompt 时违规会到达读者；harness 拦截；外挂 guardrail 会 over-refuse，utility 88/120 vs harness 120/120）。`[P]`（论文自报结果，仅说明其机制，不作 NF 质量证据）
- **NF 落点与判定。** 已有且更偏「代码拥有的门」：`docs/knowledge.md` 的 contract/reference 权威分层 + 晋升需 machine-checkable / reproducible / externally-attestable 三档证据；`app/docs/CONTRACT.md` §5.13.2 的 provenance + explain-check（独立复算 schema/digest/引用闭包/覆盖/stale）；`docs/output-validation.md` 的拒收语义；`docs/context-packer.md` 的 role isolation + 抗注入；`docs/assembly-runtime.md` 的 K-001..K-004 与 blocked 语义；`docs/knowledge.md` 的 visibility 与 `nf-human-*` 门。缺：在已读文档中未见成套的「固定 scenario × fault injection × model substitution」夹具（`desktop/src/core/eval_harness.py` 存在但本轮未读其内容）。**判定：code-owned 契约与 source→claim 方向已有并更彻底；fault-injection / 换模型回归的测试形状可借。**

### 2.11 arXiv:2305.16291 · Voyager（开放探索、代码技能库、迭代纠错）

- **机制 1｜Automatic curriculum。** 由 LLM 根据探索进度与 agent 状态提出逐渐变难的新任务，overarching goal 是「发现尽可能多样的东西」——in-context 的 novelty search。`[P]`
- **机制 2｜Skill library：可执行代码 + 描述嵌入检索。** 每个 skill 是一段可执行代码（Minecraft 用 Mineflayer JavaScript API），按描述文本的 embedding 建索引；遇到新任务先用 LLM 生成解决建议，再结合环境反馈检索 top-5 相关 skill 放入 prompt；复杂 skill 可由简单程序组合而成，能力随时间复合增长。`[P]`
- **机制 3｜迭代提示闭环 + self-verification 后才入库。** 生成代码 → 在环境里执行并收集 observations / 编译器错误栈 → 反馈进 prompt 修正 → 直到 self-verification 模块确认任务完成，才 commit 到 skill library。`[P]`
- **NF 落点与判定。** 已有：模块/资产库、`nf module signature` 的边界冻结、`retriever.py` 的四类对象统一检索（**明言不上向量库**：全表线性扫描、tag/name/description 子串）；`assemble` 后必须过校验/回执；`app/docs/CONTRACT.md` §5.55 的 slot-task acceptance 链是「验证通过才入稿」。缺/不适面：autonomous curriculum 与 embodied loop 不属于 NF，**不适面剔除**；描述索引的向量化非必须（NF 现有规模线性扫描足够）；「验证通过后才 commit 为可复用构件」NF 已有 receipt/gate 对齐。**判定：commit-after-verify 已有；课程/具身循环剔除；embedding 检索不作建议（NF 自述当前规模不需要）。**


## 3. NF 当前术语映射与已有/缺口

### 3.1 术语映射（以 01_核心协议.md 为主，app 运行态另注）

| NF 术语 | 现行定义 / 载体（证据） | 可对应论文概念 | 边界与备注 |
|---|---|---|---|
| **模块 module** | `01_核心协议.md` §1：id/name/layer/inputs/outputs/events/core(assets,logic)/replaceable；§1.1 `machine_contract`：schema/id/name/category/layer/inputs/outputs/events/interfaces/io_types/conformance（可选 `tool_face`、`world_model`）；§1.2 L0–L3 一致性分级；`docs/module_signature.md` 冻结 7 个边界字段，`protocol/module_signatures.json` 实读 count=223（2026-12-24；docs 2026-12-14 快照 223/223 已签，漂移 0） | DSPy Signature + Module；Agentic skill 六元组；SkillZip 的 macro（子模块粒度） | 粒度是**整模块**；替换须同 inputs/outputs/events；无激活条件/执行约束/预期效果字段；未见 section 级节点。 |
| **管线 pipeline** | `01_核心协议.md` §2：id/name/structure.type（linear/loop/branch/fold/parallel/nested/custom/techdoc）/`layers`（default_modules / allowed_modules）/dependencies/tags；`registry.json` 的 `mount_points`、`execution_order`（I5 唯一真相）；`docs/pipelinerun.md`：`nf pipeline dryrun` 产 steps/edges/tokens/issues（110 管线 / 229 执行模块 / hard 0 / advisory 1100，2026-12-14 快照）；`app/docs/CONTRACT.md` §5.12–5.13：graph/2 + plan/2 → 顺序 step 执行、检查点、rollback | Modular RAG 的 flow pattern / routing；DSPy 的 program 组合 | 声明面的 `structure.type` 比执行面宽：plan/2 的 step 仅 module / operation / gate，未见运行时 conditional / loop / 多分支 fusion。 |
| **资产 asset** | `01_核心协议.md` §3 五接口 `asset_get / asset_query / asset_match / asset_roll / asset_register` + §5 I4 数据隔离（禁直读）；`docs/asset_contract.md` 四面 data / code / script / index + chains（`asset contract`、check40）；`protocol/asset_keys.json`、`protocol/RECEIPTS.json`；资产签名/目录、只读借阅（`docs/combos.md`） | GraphRAG 的图索引/社区摘要；Voyager 的 skill library；SkillZip 的 section 节点 | 资产是「在什么世界做」的内容/数据/代码；I4 禁直读；不等同于可执行构件。 |
| **槽位 slot** | `nf-md-spec/1`：`sections` + `slots`（`SLT-\d{2,5}`；`kind`、`required`、`constraints`、`budget`、`example` 等，CONTRACT §5.5）；`nf-production-order/1.inputs`（slot→digest）；`plan/2.slots`；`assemble-dry-run` 的 bound / pending / ambiguous / candidate / missing（§5.13.1）；`nf-dataset-slot/1` 数据槽（contract + dataset_digest + rows_digest + swap history，§5.33）；`nf-length-budget` 长度预算槽（§5.36）；`nf-slot-task/1` 槽位任务合同（§5.55）；`order-can-build` 的 `fills{slot→id@version}`；`plan.asset_provenance` / workbench-provenance（IADE.md） | NeSyCoCo 的「谓词→神经模块」绑定；DTKG 的 dependent record 字段；DSPy 的 signature 输出字段；LITM 的「放哪个位置」 | **目前最接近「可语义绑定」的既有载体**：槽位有 ID、kind、required、约束、预算、任务合同（output_schema 封闭子集 + constraints 白名单 + acceptance）与来源链；但类型仍是粗 kind，非值依赖；`granularity` 的 paragraph/slot 预留且 fail-closed。 |
| **门 gate** | `verify.sh` check 族（PASS/WARN/FAIL；`nf explain <N>`；check 只增不减）；`nf conformance` 的一致性级别与契约；`protocol/approvals` 的批准绑定对象 digest（一改即失效）；`app/docs/CONTRACT.md` §5.12：plan/2 gate step（`gate.prompt` + `block_on ∈ {always, fail}`；awaiting_gate；`confirm_gate=true` 只能人工，NF-ASM-009）；`docs/assembly-runtime.md`：K-001..K-004；`docs/output-validation.md`：拒收码与 `nf-output-report/1`；`desktop/src/core/gate_engine.py`（只编排不改判据，delegated/native/pending）；`gate_router/gate_graph`（按变更闭包选专家，UNSAFE 必 dense） | Self-RAG 的 critic / 阈值；DSPy 的 metric（仅 pass/fail 一面）；Prompts→Contracts 的 validator / fault injection | 门是**artifact / task / acceptance 粒度**的 pass/warn/fail；没有分段/逐句 typed critique 与分数化选择；metric 未用于候选搜索（不是编译器）。 |
| **协议 protocol** | `01_核心协议.md`（RFC NF-0001，Status Active，最后更新 2026-11-12）；`protocol/schema/contract.schema.json`（machine_contract 封闭词表，`additionalProperties:false` + `propertyNames`）；`protocol/vocabularies.json`；`protocol/EXTENSION.md`（V1 只增不删；V2 bump；V3 版本字段独立）；社区 `protocol.yaml`（schema_version 2，references 钉扎）；`protocol/conformance_report.json` + 批准链；`protocol/normative.json`；app 层有 `app/docs/CONTRACT.md` 与 `app/schema/*.schema.json` | DSPy 的声明式签名；DTKG 的 dependently typed 规范；NeSyCoCo 的符号-神经接口 | 协议层（01–07）与 app 运行态（plan/2、nf-*-/1 对象）是两层真源；本报告明确区分。 |
| **（补充）registry / 事件** | `01_核心协议.md` §4：active_pipeline / modules / subscriptions（唯一 publisher）/ dependencies / mount_points / execution_order 是运行状态唯一真相（I5）；§1.1 发布方唯一 + ASCII 蛇形事件名；`protocol/event_registry.json` | Modular RAG 的 orchestration / event-driven 流程 | 事件桥跨包需经官方核心 M22；builder 不能直接互调内部逻辑（I3）。 |
| **（补充）plan/2 · provenance · witness** | `app/docs/CONTRACT.md` §5.12–5.13：graph/2 → plan/2（每 step 显式 executor；`inputs_digest`；`produces`；`effects[]`；`provenance`）；`nf-provenance/1`、`nf-source-card/1`、`nf-explain-coverage/1`；`order-can-build` 的 witness + unsat_core；`nf-dry-run/1` | DTKG 的 witness；GraphRAG 的 provenance；Prompts→Contracts 的 trace | 「existence witness」已有；「复合 proof / 依赖类型」缺。 |

### 3.2 已有（不重做）

- **契约化模块 + 机器可读投影 + 边界冻结重签**：`machine_contract`、`io_types`、`interfaces`、`conformance` L0–L3、`module signature`（223 件）。替换须同 inputs/outputs/events。
- **声明式管线的静态可执行性**：`pipeline dryrun`（steps/edges/tokens/issues；hard 判死、advisory 供人工）；`combine` 五条不变量（模块唯一可定位、依赖闭合、事件闭合、层位堆叠确定、资产可寻址）与可复算证书；`combine breadth` 的 C(107,2)=5671 两两 + 抽样多元。
- **槽位合同链**：`nf-md-spec` 的 ID/kind/required/constraints/budget → `nf-slot-task`（task→slot→submission→acceptance）的封闭 output_schema、constraints 白名单（length_max/min、forbid_terms、require_terms、must_cite）、acceptance（non_empty/schema_required/contains/equals/cites_known_refs）、digest 链与 `slot-task-chain` 复核；`nf-dataset-slot` 的 digest 与 swap 语义；`nf-length-budget`。
- **存在性见证与可解释来源**：`order-can-build` 的 witness（selection/fills/cost/covered_requirements/witness_digest）+ unsat_core + unknown（hit_limit 绝不当 true）；`nf-provenance/1` 的 fragments（UTF-16 锚、quote、prefix/suffix、text_digest）/activities/gaps；`nf-source-card/1`；`assemble-explain-check` 的独立复算。
- **门与治理**：verify check 族、approval（绑定对象 digest）、release freeze chain、conformance 报告重签；`gate_engine` 的判据同源与只增不减；`slot-task-acceptance` 上的 `checks[]`；`docs/output-validation.md` 的拒收语义。
- **知识权威分层与晋升证据**：`knowledge_sources` 的 contract / reference 分工（全部 contract 排在全部 reference 之前）、时效（stale_after / ttl）、可见性裁剪（public ⊂ internal ⊂ restricted）、晋升三档证据（machine-checkable / reproducible / externally-attestable）与可复算频次。
- **上下文打包**：`context_packer` 的 `max_chars` 硬上限、`spec_ref`/`citations` 永不截、超预算 `truncated=true`、`citation_rate=100%`、角色隔离（author / reviewer / governance）、抗注入替换与计数、同输入逐字节一致。
- **渐进披露两层**：`retriever.py` 的 Discovery 只带元数据卡片（ref/name/tags/layer），全文按需在装配/选择时加载；不上向量库。
- **能力/权限与来源**：schema 层的 capability registry/grant、MCP ingress consent、`_meta.consent=true` 写闸；资产合约、签名资产、只读借阅（I4）。

### 3.3 缺口（仅据本轮读到面；按影响排序）

| 编号 | 缺口 | 证据锚点 | 最贴近的论文机制 | 优先级 |
|---|---|---|---|---|
| G-01 | 运行时条件路由 / 循环 / 多分支结果融合 | plan/2 executor 仅顺序 step（CONTRACT §5.12–5.13）；decision-layer 三原语未接 plan 分支 | Modular RAG routing / scheduling / fusion | 高（若要做「可编排构件」） |
| G-02 | 上下文位置策略与位置敏感性验收 | `docs/context-packer.md` 有预算/引用/抗注入，无位置规则与置换夹具 | Lost in the Middle；GraphRAG map-reduce | 高（成本最低的验证） |
| G-03 | 逐槽位/逐句 typed critique + 证据跨度 + 阈值 | 门是 artifact/task 粒度；`claim_labels` 是认识论标签，非支持标签 | Self-RAG；Prompts→Contracts | 高 |
| G-04 | section 级合同保持宏 + 可逆展开 + verifier 可达性 | `granularity{module,paragraph,slot}` paragraph/slot fail-closed；模块是 min unit | SkillZip | 高（「精确拼装」最贴近） |
| G-05 | 值依赖义务 / 复合见证 / coercion | `order-can-build` 只有存在性 witness；`io_types` coarsely typed | Dependently Typed KG | 中 |
| G-06 | 宏的 name→contract→outline→source 分级 hydration | retriever 仅 metadata vs 全文两层 | SkillZip PathHydrate；Agentic skills 渐进披露 | 中 |
| G-07 | metric 驱动的候选生成与选择（编译回路） | verify 是 PASS/FAIL；无 candidate/teleprompter 对应物 | DSPy compiler | 中（模型调用需外部实测，封闭期暂缓） |
| G-08 | 固定 scenario × fault injection × model substitution 的成套回归夹具 | 本轮未见成套件（eval_harness 未读） | Prompts→Contracts §5 验证设计 | 中（可离线部分先做） |
| G-09 | module 六元组缺 A/C/E | `machine_contract` 无 activation / constraints / effects；plan step 才有 `effects[]` | Agentic Skills survey | 中 |
| G-10 | 多源/多谓词分数的归一化合成约定 | 各 check 无统一归一化分；门是离散 verdict | NeSyCoCo soft composition（弱借） | 低 |



## 4. 三个最小可做实验 / 原型（全部 scratch-only，预算建议 ≤1 天/项）

> 共同约束：只读/scratch（写到系统 TEMP 或独立未入库草稿目录），**不改协议 schema、不改 verify.sh / GATES / conftest / baseline / tests list、不 commit**；不调用外部模型（封闭期）；所有产物确定性、无时间戳、同输入同字节。原型结果即使通过，也只是内部机制实证的候选输入，不自动立项。

### P-01 · 上下文「位置策略」夹具（Lost in the Middle → context_packer）

- **输入**：临时 fixture `ctx-pack-pos.json`：6 条 context entry（每条 `id`、`summary`、`citations`、`kind`、`must_keep` 布尔），一个 `role`，一个只能留下 2 条 entry 的 `max_chars` 预算（保证必然触发截断），以及 1 个 task/query 文本。使用现有 `context_packer` 的打包口径（不改其实现）。
- **步骤**：① 以原顺序打包，记录 report（`entries` 顺序、`truncated`、`used_chars`、`citation_rate`）；② 对同一组条目生成 5 种置换：原序 / 逆序 / must_keep 放首 / 放尾 / 放中；③ 检查每种置换下 must_keep 是否被保留、落在输出 `entries` 的哪个位置（第 1、第 n、或中段）；④ 在 scratch 加一条排序策略：有 must_keep 时优先保留并放头/尾槽，塞不下就显式 WARN（列出被截 id）；⑤ 对 5 种置换重跑并比较 digest。
- **判据**：同一 ids / 预算 / role 两次输出逐字节一致；`citation_rate=100%` 且 `spec_ref`/`citations` 永不截；must_keep 均被保留且位置 ∈ {首, 尾}（不在中段），否则必须可见失败；每次截断 `truncated=true` 且能列出被截 entry；**顺序进入 digest**（置换会改变 digest）。
- **负例**：① must_keep 放中段、预算只够前 2 条 → 现口径若静默把它截掉，即 FAIL（必须 WARN/FAIL，不许绿）；② 改顺序而 digest 不变 → digest 未覆盖顺序，FAIL；③ 引用了 must_keep 的 `citations` 被截 → FAIL。
- **不测什么**：论文的 U 形曲线本身要靠真实模型调用才能验证，本轮不做、不作为 NF 质量结论。仅测「打包器把什么放在哪里、是否可见」的确定性契约。

### P-02 · 槽位级「证据支持度评审判据」（Self-RAG + Prompts→Contracts + NeSyCoCo 归一化）

- **输入**：任取一个已有 `nf-slot-task` 夹具（或临时两槽 `nf-md-spec`）+ 一份候选填充（含一段像样但可能无依据支撑的文本）+ 2–3 条带 digest 的 `context_refs` 证据（每条有 `chunk_id`、text）。不写正式真源，不调模型。
- **步骤**：① 在 scratch 写 `slot-critique/1`（**不注册进 protocol schema**）：每槽一条 `{slot, label ∈ supported|partial|unsupported, evidence:{ref_id, quote, quote_digest}, signals:{evidence_match, schema_fit, constraint_ok}, score: 0..1}`；② 用现有 `grounding.py` 的 token 重叠（或精确 quote 命中）算 `evidence_match`，用 slot-task 的 `output_schema` 校验算 `schema_fit`，用 `constraints` 求值算 `constraint_ok`；③ **先冻结权重再跑**（示例：`score=0.5*schema_fit+0.3*evidence_match+0.2*constraint_ok`，权重不得看结果后再调）；④ 判定映射：`unsupported` 或缺 `evidence` 或 quote 在 context 里定位不到 → 拒收（fail-closed）；`partial` → 不得 accepted（进 human review）；`supported` 且 schema/constraints 全过 → accepted；⑤ 同一输入跑两遍比 digest，并对照 `nf-slot-task` 的 `checks[]` 形状（id/kind/verdict/path/message，CONTRACT §5.55）看是否可无摩擦嵌入。
- **判据**：每条 check 有 id/kind/verdict/path/message；quote 可在给定 context 中定位且 digest 一致；任一 unsupported → rejected（exit 1），不得写 acceptance；全部 supported 才 accepted；两次输出逐字节一致（无时间戳/随机）；`score` 不得越过 hard 证据判据（无证据的高分必须败）。
- **负例**：① 编造一段通顺文字且模型自评 0.9 但无任何 quote → 必须 rejected；② `evidence` 缺失但 score 高 → fail-closed；③ label=partial 却写成 accepted → FAIL（阈值边界必须可测）；④ quote 存在但 digest 不对（被改过）→ FAIL。
- **边界**：不训练 critic、不微调 generator、不做特殊 token 扩词表/beam search；只借「独立 critic + 离散标签 + 证据跨度 + 阈值」四件。

### P-03 · 合同保持的「片段宏」最小原型（SkillZip-like + DTKG 见证）

- **输入**：从 `04_模块库` 或 `community/` 现有模块文档中挑**两份**含同名/同职责小节的模块（如「输入校验」「来源回验」这类），各抽 2–4 个 section 组成一个 scratch `section-graph.json`（不改原文，只在 TEMP）。节点：`id, role, in_ports[], out_ports[], resource_family, verifier_hooks[] (既有 check id / 约束 id), source{path, heading, start, end, sha256}`；边：依赖/弱序，外部边带端口。
- **步骤**：① 手选一个候选 motif g：在两份模块中各出现 ≥1 次、role signature + 端口 + resource_family + verifier tags 相同；计入非冲突 occurrence 数；② 建宏：`M_g[I_g,O_g]` + port map `φ_ω` + 可执行合同 `χ_g` + `source_expansion` 指针；③ 过三条准入：interface stable（I/O 端口/role/资源跨出现一致）、execution closed（依赖在 motif 内或经 port 暴露）、verification reachable（每个改状态的操作，其 verifier 在宏合同内或从宏输出可达）；④ 重写：以 M_g 替换内部节点，外部边按 φ_ω 重接；展开为逆操作，逐字节比对原 section 文本（sha256）；⑤ 按 `Δ(g)=freq(g)·L(g)−L(M_g)−L(rule_g)` 判是否正收益（可加 Reuse/Cut/Risk 项，但先不加）。
- **判据**：`expand(compress(graph))` 的每个 section 文本 sha256 与原文件一致（含 source pointer）；三条准入全过；宏 digest canonical 且两次生成同字节；occurrence ≥2 且不冲突；Δ(g)>0 才入字典。
- **负例**：① 两节文字像但端口/资源不同 → 必须拒绝合并；② 压缩把某个校验步骤吞掉 → 展开在文本上成功但 verifier 不可达 → 第③条必须 FAIL；③ 两个 occurrence 共享内部节点/端口冲突 → 不得计数、不得重写。
- **边界**：不自动挖掘全仓、不改模块文件、不新立 schema；只证明「合同保持 + 可逆 + verifier 可达」三条在真实模块片段上可量。若选中片段找不到 verifier hooks 可标（说明 verifier 本身缺记），不得伪造。

**不做（本轮明确排除）**：DSPy 式编译回路需模型调用与训练数据（封闭期不做；等外部实测解封后另议）；Voyager 的课程/具身环境（不适面）；NeSyCoCo 的可微神经模块（不适面）；GraphRAG 的 LLM 建图索引（需 LLM 调用，可先离线复现其社区摘要结构的 SKELETON，不入本轮 3 个最小原型）。


## 5. 边界声明：论文是机制借鉴，不是质量背书（STRATEGY §3）

- **3.1 合格判据只来自内部链**：verify check 族 → audit 建档 → 五维自评 → 真实战例。任何「达标/不达标」结论只能由内部链产生、只引用内部证据。本报告没有、也不得用于产生任何 NF 质量达标结论。
- **3.2 外部输入只有两种合法角色**：环境实测类（当前封闭式发育期冻结，重启由作者裁决）、**机制借鉴类**（仅作输入源，逐条对照真实仓库实证，已具备不重做、不适面剔除、实证留档）。本报告属于后者：逐篇摘机制 → 对照 NF 已读实证 → 给「已有 / 部分 / 缺 / 不适面」判定与候选原型。
- **3.3 三条禁令**：① 立项理由不得引用「某外部项目有 X」；开项依据只能是内部差距实证；② 质量论证不得引用外部规模/评价/背书；③ 公开文档提及外部项目只写「机制借鉴 + 实证判定」一句结论，不展开推崇性叙事。
- **因此**：论文里的任何实验数字（Self-RAG 的评测增益、GraphRAG 的 comprehensiveness/diversity 提升、SkillZip 的 3.46× 压缩 / 99.2% 依赖保持 / 98.7% verifier 可达、Voyager 的 3.3× / 2.3× / 15.3×、Prompts→Contracts 的 270 runs / 120-of-120 等）**只是论文自报**，在这里只用来理解机制，**不作为 NF 任何能力、质量、成熟度、优先级或立项的论据**；本报告不引用外部背书。
- **吸收与否**：报告中的判定与原型只是「候选输入」。是否进入标准集/代码需另走内部差距审计与作者授权（STRATEGY §3.2 / §四）；本轮未改任何协议/代码/门禁/基线，未立新标准。
- **公开可见性**：本件位于 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/` 的内部审计档案，不是公开文案；如未来要进公开文档，须按 §3.3.3 压缩成「机制借鉴 + 实证判定」一句式并服从发布边界。
- **时效/来源**：论文为 arXiv 预印本（其中 2026 年三篇 v1/v2 未经同行评审）；模型行为、市场与工具版本会变。本报告只记录抓取当时的版本（见 §1 表）。

## 6. 本轮做了什么 / 遗留 / 设计偏差

**做了什么**：① 11 篇论文的 arXiv abs + HTML 全文抓取、逐篇摘 2–4 条可落地机制，并标注 arXiv 版本/日期；② 读 `01_核心协议.md` 全文、`STRATEGY.md` §〇/§三、`docs/` 关键摘要、`app/docs/IADE.md`、`app/docs/CONTRACT.md` 的 plan/2 执行器 / md-spec / 装配 / 校验 / slot-task 段，以及 `desktop/src/core/` 若干 docstring；③ 给出 NF 模块 / 管线 / 资产 / 槽位 / 门 / 协议（+ registry/事件、plan/2·provenance·witness）的术语映射与「已有/缺口」清单；④ 设计 3 个最小 scratch 原型（各含输入 / 步骤 / 判据 / 负例）；⑤ 写本报告（唯一落盘件）。

**遗留**：① 3 个原型**未执行**（本轮仅只读审计 + 写报告；未写原型代码、未改门禁/测试）；② 未跑全量 verify、未重算文档快照数字（110 管线、229 模块、advisory 1100 等均为 docs 2026-12-14 快照，标 `[D]`；`module_signatures.json` 的 223 本轮实读）；③ 未读全 `desktop/` 与 `app/` 两个实现面，因此「缺」均为「在本轮读到的面未见」，不是全仓不存在；`eval_harness.py` 未读，G-08 的「未见成套夹具」需后续确认；④ G-01/G-07 涉及运行时/模型调用，受封闭式发育边界限制，不在本轮也不建议立即做；⑤ 未执行任何外部实测（作者未显式触发）。

**设计偏差**：① 审稿目录名是 `WINDOWS_IADE_AUDIT-2026-12-21`，本报告按任务文件名日期 `2026-12-24` 落在其下；报告主题跨模块/管线/资产面，不局限于 WINDOWS IADE，故不是纯 Windows 审计；② 按任务要求只读 + 写报告，所以「原型」只以文字规格交付，无代码、无夹具文件；③ 未新建规划类文档到公开面，未改任何 GATES/conftest/baseline/tests list；④ 引用路径用仓库相对路径（本档案位于 results/app/... 下，避免绝对路径进档案）。

**只读复核入口（如后续需要）**：`python scripts/nf.py module signature`、`python scripts/nf.py pipeline dryrun --all`、`python scripts/nf.py conformance`、`python scripts/nf.py asset contract --json`。这些本轮未全量跑，数字以实跑为准。

---

*报告完 · 2026-12-24 · tree-9feff3696d8fd064 / bp-lit-absorb · 只读审计产物*
