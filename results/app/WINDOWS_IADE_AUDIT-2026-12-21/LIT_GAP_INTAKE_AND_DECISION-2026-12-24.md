# 文献机制缺口收口与 P-01/02/03 provisional 采纳决定（LIT gap intake & decision）

> 日期：2026-12-24（文件名日期；实际核对于 2026-12-25 凌晨 +08）。Timeline：`tree-2c5acfe2060aca6c` · 任务：`gap-g01` `gap-g05` `gap-g06` `gap-g07` `gap-g08` `gap-g09` `gap-g10` `lit-decide-review`。
> 类型：**只读综合 + 本报告唯一落盘**（内部审计档案；不是协议、不是门禁、不是发布面、不是立项、不构成质量评级）。
> 快照：HEAD `0fd8744f9b0c51b176826d4ef73f5a917ededc46`；本轮开工时 `git status --short` 仅 `M app/results/GATES.json`、`M app/results/SELF_AUDIT.json`（并行会话既有改动，不属本报告；本轮未碰）；收尾时并行会话又出现未跟踪 `app/windows/src/NFStudio.App.Core/Help/`、`HomeTourReplay.cs`，同样不属本报告。**本轮只写本文件，未改任何代码 / schema / 协议 / GATES / baseline / tests，未 commit / reset。**

## 0. 一页结论

1. **逐条缺口的依据**：`PAPER_MECHANISM_ABSORPTION-2026-12-24.md` §3.3 的 G-01、G-05..G-10 七行；三份 scratch 原型报告 P-01（上下文位置）、P-02（槽位证据评审）、P-03（合同保持片段宏）；ON-01..ON-10 的本体/账本/迁移线只取与本次决定相关的结论（§6）。本轮另对仓库与结果 JSON 做了少量只读抽查（§1）。
2. **七个缺口没有一个被 P-01/02/03 关闭。** 只有两处算「部分回应」：**G-08** 收到三份原型的负例/故障注入形状（3+6+3 = 12 个负例，均 scratch、零散、未入 tests）；**G-10** 收到 P-02 的冻结加权分数（单槽 scratch）。G-05 / G-06 / G-07 / G-09 只有相邻素材，G-01 完全无关。
3. **Provisional 采纳建议（仅候选，不是生产采纳）**：P-01、P-02、P-03 **全部 `adopt-as-candidate`**。含义是：把它们保留为内部候选输入（问题实证 + scratch 契约语义 + 负例夹具 + 冻结口径）；**不等于**采纳进标准集 / schema / 代码 / 门禁，**不等于**论文机制被验证，**不等于**任何质量结论。
4. **边界**：论文自报数字（含 SkillZip、Self-RAG、Prompts→Contracts 等）只是机制来源的说明，**不作为 NF 的任何能力、质量、成熟度、优先级或立项论据**（吸收报告 §5）。P-01/02/03 的 PASS 计数是 scratch harness 的本地结果，同样不是质量背书或 was 裁决（ON-03 语义）。
5. **需要作者批准的事项**见 §7：任何 `context_packer` 原生改动、注册 `slot-critique/1` 或改 `nf-slot-task`、注册 section-graph/macro schema 或改 `granularity` fail-closed 行为、把候选写入协议/标准集/公开面、开 G-01/G-07 的立项、以及任何外部模型调用——均须另获作者明确批准。本轮一概未做。
6. **命名冲突警示**：ON-01..10 中的「G-06」是 Windows IADE 蓝图的 freshness 工单（`scripts/windows_gates_freshness.py` 的 G-06），与本报告从吸收报告用的 G-06（宏的 name→contract→outline→source 分级 hydration）**同名不同物**；两者不可互引为完成证据（详见 §6.1）。

## 1. 读入、口径与只读抽查

### 1.1 读入材料

| 材料 | 读法 | 用到的内容 |
|---|---|---|
| `PAPER_MECHANISM_ABSORPTION-2026-12-24.md` | 全文（224 行） | §2 各论文机制、§3.2 已有（不重做）、§3.3 G-01..G-10 缺口表、§4 P-01/02/03 规格、§5 边界、§6 遗留 |
| `P01_CONTEXT_POSITION_REPORT-2026-12-24.md` | 全文（196 行） | 9/9 判据、基线 4/5 FAIL、3 负例、6 个 GAP-P01 |
| `P02_SLOT_CRITIQUE_REPORT-2026-12-24.md` | 全文（110 行） | 8 case、冻结权重、checks 形状、可逆性/确定性、8 项残留与偏差 |
| `P03_SECTION_MACRO_REPORT-2026-12-24.md` | 全文（127 行） | 8 节点/20 边、三准入、Δ 口径、N1–N3、残留/偏差 |
| ON-01..ON-10 报告 | 相关部分：ON-01 §0/§1/§3/§4；ON-02 §0/§11；ON-03 §0/§10；ON-04 §0/§11；ON-05 §0/§10；ON-06 §0/§7；ON-07 §0/§3/§4；ON-08 全文；ON-09 §0/§10；ON-10 §0/§7 | 本体六类对象、should/did/was、ledger/identity 未决项、freshness slice 的定位与限制 |
| 三份原型的结果件 | 只读 JSON 关键字段抽查 | P-01 `overall=PASS`、9 条 criteria 全 PASS、`baseline_summary{pass:1,fail:4}`；P-02 `summary.json` `case_count=8`、`all_expectations_met=true`、`summary_digest=97de…`；P-03 `admissions.*.pass=true`、`dictionary_eligible=true`、`cost.delta_bytes=1803`、`negatives/summary.json` `case_count=3`、`all_blocked_as_expected=true` |

### 1.2 本轮只读抽查（[V]，2026-12-25 凌晨快照）

- `protocol/schema/contract.schema.json`：顶层 properties = `schema, conformance, id, name, category, layer, inputs, outputs, events, interfaces, io_types, tool_face, world_model`；无 `activation` / `constraints` / `effects`（G-09 的封闭词表）。
- `app/docs/CONTRACT.md` L170–209（§5.12–5.13）：`plan/2` step 的 `executor ∈ {module, operation, gate}`、`effects[]{kind:none|fs_write,target?}`、`granularity{module,paragraph,slot}` 的 paragraph/slot fail-closed（`NF-ASM-013`）；执行器状态与 `mode`；`run_id = plan_digest[:16]`。L256–268（§5.13.3）：`order-can-build` 的 witness / `unsat_core` / `unknown` 语义（G-01、G-05）。
- `desktop/src/core/retriever.py` L8–9：Discovery 只带元数据卡片（ref/name/tags/layer），全文按需加载，「Discovery/Activation 两层」（G-06）。
- `docs/context-packer.md` L21–30：`max_chars` 硬上限、超预算必 `truncated=true`、`spec_ref`/`citations` 永不截、report 键清单中没有 `truncated_ids` / `must_keep`（G-02 相关；支撑 P-01 的 native 缺口判断）。
- `protocol/eval/protocol.json`：`nf-eval-protocol/1`、`frozen_before_run:true`、4 conditions × 4 tasks × 3 samples、维度为 count/blind-rank（禁打分）；`desktop/src/core/eval_harness.py`（389 行）含 `validate_protocol`、`record_run`、采集单/负对照/盲评门槛（G-07/G-08 的新增现有覆盖，见下）。
- `git rev-parse HEAD` 与 `git status --short`（见页首快照）。

### 1.3 证据标记

- `[R]`：引自原报告/吸收报告所载，本轮未逐字重读其原始实现；`[V]`：本轮实读文件或 JSON 抽查确认；`[S]`：scratch 原型结果（harness 本地 PASS/FAIL，仅候选）。
- 本轮**没有**重放 P-01/02/03 的 harness、没有跑 verify.sh / pytest / MSBuild / run_gates / freshness；所有原型数字引自其三份报告并对关键结果 JSON 做了字段抽查。

## 2. 七个缺口的收口总表

| ID | 缺口一句话 | 现有已覆盖（要点） | P-01/02/03 部分回应？ | 建议处置 |
|---|---|---|---|---|
| G-01 | 运行时条件路由 / 循环 / 多分支结果融合无执行面 | 声明面 structure.type 含 loop/branch；`plan/2` 仅顺序 step + 人工 gate；decision-layer 原语未接入 | 否 | **defer + owner decision** |
| G-05 | 缺值依赖义务 / 复合见证 / coercion | `order-can-build` 存在性 witness + `unsat_core`；粗 `io_types`；`nf-provenance/1` | 否（仅相邻） | **defer**；可选只读表达力实验 |
| G-06 | 缺 name→contract→outline→source 分级 hydration | retriever 元数据卡片 / 全文字符两层；module signature 冻结 | 否（P-03 提供素材） | **defer，排在 P-03 后** |
| G-07 | 缺 metric 驱动的候选生成与选择（编译回路） | 预注册 eval protocol + `eval_harness`（不是 compiler）；verify PASS/FAIL | 否（仅相邻） | **defer（封闭期，需作者解封）** |
| G-08 | 缺 scenario × fault injection × model substitution 成套回归夹具 | `eval_harness` 预注册协议/采集单/负对照门槛；拒收语义 | **部分**（12 个 scratch 负例的形状） | **离线 scratch 可做；换模型列 defer** |
| G-09 | `machine_contract` 六元组缺 A(激活)/C(约束)/E(效果) | 封闭词表无这三键；`plan/2` step 有 `effects[]`；`nf-contract/1` 的 constraints 是 artifact 级 | 否 | **owner decision；默认 defer** |
| G-10 | 缺多源/多谓词分数的归一化合成约定 | 离散 verdict；`grounding.overlap` 0..1；`claim_labels` 是认识论标签 | **部分**（P-02 冻结公式） | **defer（跟随 P-02/G-03）** |

## 3. 逐条缺口

### G-01 · 运行时条件路由 / 循环 / 多分支结果融合

- **缺口一句话**：`plan/2` 执行器只有顺序 step（`module|operation|gate`），没有运行时 conditional / loop / 多分支 fusion；Modular RAG 的 routing / scheduling / fusion 落不到执行面。
- **报告依据**：吸收报告 §2.1（机制 2–4，L45–48）、§3.3 G-01（L158）；[V] `app/docs/CONTRACT.md` §5.12–5.13（L170–209）。
- **现有已覆盖**：[R] `01_核心协议.md` §2 声明面 `structure.type` 已含 `linear|loop|branch|fold|parallel|nested|custom|techdoc`；`docs/pipelinerun.md` 的 `pipeline dryrun` 静态闭包；`docs/combos.md` 的编译期不变量；`docs/decision-layer.md` 有 choice/noul/score 原语（吸收报告未读见其接入 plan/2）。[V] `plan/2` 的 gate step 仅 `block_on ∈ {always,fail}` + 人工确认 `confirm_gate`；`mode` 只有 `step|until|all`，`run.json` 的 step status 只有 `pending|done`。均**不是**运行时条件跳转/循环/多分支融合。
- **是否被 P-01/02/03 部分回应**：**否**。P-01 只重排 context pack 的输入顺序；P-02 是单槽证据评审；P-03 的 `weak_order` 是文档节序的静态边（P-03 报告 §2.2 明说「不是真实数据流」）。三者都没碰 `plan/2` 执行器。
- **下一步 / 决定**：**defer + owner decision**。任何实现都会改 `plan/2` 执行器/schema/错误码/检查点语义/测试清单，还需面对 `run_id=plan_digest[:16]` 重跑不唯一等本体未决（ON-02 Q-04、ON-03 §10），超出本轮只读边界。建议 owner 先决定「可编排构件」是否进入内部立项；若进入，最小只读实验是在 TEMP 做「2 分支 + 确定性 fan-in」的 scratch 图，证明判据可复算，不调模型、不改 schema。

### G-05 · 值依赖义务 / 复合见证 / coercion

- **缺口一句话**：`order-can-build` 只有一次搜索投影的存在性 witness，没有「若 A 槽选了这个模块，则 B 槽必须满足 P」的一等值依赖义务，也没有跨步骤可复算的复合见证 / coercion。
- **报告依据**：吸收报告 §2.6（DTKG 机制 1–3，L83–86）、§3.3 G-05（L162）。
- **现有已覆盖**：[V] `app/docs/CONTRACT.md` §5.13.3（L256–268）：`witness = {selection[id@version], fills{slot→id@version}, cost, covered_requirements, witness_digest}`、`unsat_core`、`unknown` 绝不当 true（hit_limit）；[R] `nf-provenance/1` 的 fragments/activities/gaps 与 `nf-source-card/1` 来源链；`machine_contract.io_types` 只有粗 kind（string|integer|number|boolean|array|object|event|state|untyped）。缺口仍在：witness 只是一次 search 的投影、不跨步骤复合；requires/conflicts 是静态集合，不是依赖所选值的义务。
- **是否被 P-01/02/03 部分回应**：**否（仅相邻）**。P-02 的 `schema_fit` / `constraint_ok` 是对单槽候选的硬项检查，不是值依赖义务；P-03 的 typed ports / role / verifier 合同是接口一致性约束，不是依赖类型式义务或复合见证。
- **下一步 / 决定**：**defer；可选的最小只读实验**（约 0.5 天，仍 scratch）：挑 1 个真实模块/订单，手写 2–3 条值依赖义务，对照现行 `inventory` / `order-can-build` 的 `requires` / `conflicts` 字段检查能不能表达（TEMP 记录，不改代码/schema）。能表达则从 gap 清单降级；不能表达则得到一份缺口实证。是否值得做由 owner 决定。

### G-06 · 宏的 name→contract→outline→source 分级 hydration

- **缺口一句话**：检索/装配只有「元数据卡片」与「全文」两层，没有 SkillZip PathHydrate 式的 name→contract→outline→source 四级（预算内最低充分渲染）。
- **报告依据**：吸收报告 §2.9（SkillZip 机制 3，L108）、§2.8（渐进披露，L99–101）、§3.3 G-06（L163）。
- **现有已覆盖**：[V] `desktop/src/core/retriever.py` L8–9：每 Hit 只带元数据卡片（ref/name/tags/layer），全文按需在装配/选择时加载，自述为 Discovery/Activation 两层；[R] `docs/module_signature.md` 223 件边界冻结、`machine_contract` 字段。缺：outline 层、contract 层作为独立可渲染档位、按预算取最低足够层级的渲染器。
- **是否被 P-01/02/03 部分回应**：**否（P-03 提供相邻素材）**。P-03 的 macro 同时带 role/ports/合同与 `source_expansion` 指针，节点内含全文与 source sha256（具备做分级渲染的素材），但没有渲染器、没有四个 level、没有按预算取最低层级；P-01 只调 entry 顺序，不改层级。
- **下一步 / 决定**：**defer，排在 P-03 之后**。若作者接受 P-03 候选，最小 scratch 实验是在 P-03 的 macro/section-graph 上增加只读 4 档渲染（name/contract/outline/source）并断言：同输入逐字节一致；source 展开仍与原文 sha 相等；预算只影响选档、不影响内容真值。不注册 schema、不改 retriever。

### G-07 · metric 驱动的候选生成与选择（DSPy 式编译回路）

- **缺口一句话**：NF 的门是 PASS/FAIL/verdict 与预注册评测，缺「候选生成 → 以指标筛选或自举 → 选择/微调」的编译回路；`verify` 不是 compiler。
- **报告依据**：吸收报告 §2.2（DSPy 机制 3，L54–55）、§3.3 G-07（L164，明确「模型调用需外部实测，封闭期暂缓」）。
- **现有已覆盖**：[V] `protocol/eval/protocol.json`（`nf-eval-protocol/1`，`frozen_before_run:true`，4 conditions × 4 tasks × 3 samples，维度仅 count/blind-rank，禁 score/grade/rating）与 `desktop/src/core/eval_harness.py`（validate_protocol / record_run / 采集单 / 负对照与盲评门槛）——这是**预注册评测/采集**，不是以 metric 生成或选择候选；[R] `verify.sh` 仍是离散 verdict；`docs/decision-layer.md` 的 choice/noul/score 未读到接入 plan/2（吸收 §2.1）。
- **是否被 P-01/02/03 部分回应**：**否（仅相邻）**。P-02 的 0.5/0.3/0.2 分数与阈值是**单槽确定性重算 critic**，权重运行前冻结、不搜索不调参；P-03 的 `Δ(g)>0` 是手选单个 motif 的入字典门槛，不是候选生成/选择回路；P-01 只有夹具判据。
- **下一步 / 决定**：**defer（封闭式发育期）**。需要真实模型调用与训练/示范数据，按 STRATEGY §3 与吸收报告 §4「不做」须由作者显式解封外部实测后才议；本轮不调模型、不做候选生成。owner 只需决定是否继续挂账。

### G-08 · 固定 scenario × fault injection × model substitution 的成套回归夹具

- **缺口一句话**：缺一套「固定场景集 + 故意破坏契约的故障注入 + 换模型回归」的系统化夹具；现有负例是各原型自带、零散、未入 tests。
- **报告依据**：吸收报告 §2.10（Prompts→Contracts 机制 3，L116）、§3.3 G-08（L165）、§6 遗留④（`eval_harness.py` 未读，需后续确认）。
- **现有已覆盖**：[V] 本轮补读 `desktop/src/core/eval_harness.py` 与 `protocol/eval/protocol.json`：有冻结协议、条件/任务/样本单元、采集单校验（全部 reviewed + 负对照出结论 + 每任务≥2 盲评）、禁 score 键等，属「固定场景/预注册」的一半；[R] `docs/output-validation.md` 有拒收语义、`verify.sh` 有 check 族。缺：fault injection 的成套矩阵与 model substitution 回归（`eval_harness` 没有换模型列，也没有对契约故意注入故障的成套夹具）。吸收报告「未见成套件」在本轮补读后仍成立，只是要补记 `eval_harness` 的预注册面。
- **是否被 P-01/02/03 部分回应**：**部分回应（仅夹具形状，不是成套回归）**。P-01：3 个指定负例 + 1 个 AUX WARN（NEG-03 即 citations 截断故障注入）；P-02：4 个指定负例 + 2 个额外 schema/constraint 负例 = 6 个负例（另有 1 个 partial→human_review 边界例）；P-03：N1 端口/资源不一致、N2 吞掉 verifier、N3 共享节点/端口冲突。合起来是 3+6+3 = **12 个 scratch 负例**样张，只覆盖各自机制、均为合成夹具、只在各自 scratch harness 中、不在 tests / GATES / baseline，也没有 model-substitution 维度。
- **下一步 / 决定**：**离线最小实验可做（scratch），model-substitution 列 defer**。离线：把三份原型的负例形状 + `eval_harness` 的采集单/负对照门槛合成一份 TEMP 的 scenario × fault-kind 表（每类故障至少 1 例，预期 verdict 写死），验证可复算与失败可见；不改 `eval_harness` / tests / GATES。换模型回归需作者显式触发外部实测后才做。是否开这个 scratch 任务由 owner 决定。

### G-09 · module 六元组缺 A（激活条件）/ C（执行约束）/ E（预期效果）

- **缺口一句话**：`machine_contract` 顶层是封闭字段（无 activation / constraints / effects），`effects[]` 只在 `plan/2` step；模块级六元组缺 A/C/E。
- **报告依据**：吸收报告 §2.8（Agentic Skills 机制 1–2，L97–101）、§3.3 G-09（L166）。
- **现有已覆盖**：[V] 本轮解析 `protocol/schema/contract.schema.json`：顶层 properties 只有 `schema, conformance, id, name, category, layer, inputs, outputs, events, interfaces, io_types, tool_face, world_model`，检索无 `activation|constraints|effects`；`01_核心协议.md` §1.1 规定其封闭词表与扩展纪律；[V] `app/docs/CONTRACT.md` L173 的 `effects[]{kind:none|fs_write,target?}` 属于 plan/2 step；`nf-contract/1`（`protocol/production/contract.schema.json`）的 `constraints`/`acceptance` 是 artifact 级合同，不是 module 六元组，且 ON-02 记录 protocol/ 内没有真实 `nf-contract/1` 实例（仅夹具）。ON-02 Q-08 还提醒「contract」至少四义，扩展前须分辨。
- **是否被 P-01/02/03 部分回应**：**否**。P-03 的 scratch 图模型含 role / in_ports / out_ports / resource_family / verifier_hooks / contract.verifier_requirements（接近 C/E 的表达素材），P-02 有 constraints 求值；但都没有给 `machine_contract` 提议或增加字段，也未触及 activation。
- **下一步 / 决定**：**owner decision；默认 defer**。任何字段新增都是 protocol 封闭词表变更（schema + check16/check28 + `protocol/module_signatures.json` 223 件重签 + conformance 重批），明确越过本轮边界。最小只读实验：取 1 个模块文档的职责/边界/事件段，手工映射 3 个候选 A/C/E 值并与 human-read 原文比对，检验「是否真有信息增量、是否与 plan step effects 重复」，交 owner 决定。

### G-10 · 多源/多谓词分数的归一化合成约定

- **缺口一句话**：各 check 只有离散 verdict / 布尔 / 计数，没有跨源统一归一化与加权合成约定（NeSyCoCo 的 soft composition 是弱借）。
- **报告依据**：吸收报告 §2.7（NeSyCoCo 机制 3，L92）、§3.3 G-10（L167，优先级低）。
- **现有已覆盖**：[R/V] 门是 PASS/WARN/FAIL；`nf-slot-task.checks[]` 固定 `{id,kind,verdict,path,message}`（P-02 报告 §2.2）；`desktop/src/core/grounding.py` 有 token overlap 0..1 与 `DEFAULT_THRESHOLD=0.8`（P-02 报告 §1.1）；`desktop/src/core/claim_labels.py` 的标签是认识论强度（core-contract 等）不是支持分。缺：多项分数的合成约定（权重、归一化、如何被 hard gate 截断）。
- **是否被 P-01/02/03 部分回应**：**部分回应（仅 P-02，单槽 scratch）**。P-02 冻结 `score = round(0.5*schema_fit + 0.3*evidence_match + 0.2*constraint_ok, 6)`，`evidence_match` 为 0..1 的 `grounding.overlap`，`schema_fit`/`constraint_ok` 为二值；权重/阈值运行前冻结（sha256 `a87db08d…`），且 score 不得越过 hard 证据判据（无证据高分 case 03/04/06 均 rejected）。这不是通用约定：只 1 个真实槽 `cards`、词法 overlap、权重未校准、没有多源聚合，`slot-critique/1` 未注册。
- **下一步 / 决定**：**默认 defer；跟随 P-02/G-03**。若 P-02 候选进入下一步，先只把该冻结公式作为候选约定存档；是否推广到其它 check/来源需作者决定，不新造归一化层。可选最小只读核对：在 TEMP 对 P-02 的 score 与三个 signals 做扰动敏感度表，确认权重不越过 hard gate；不调参、不改生产。

## 4. P-01 / P-02 / P-03 provisional 采纳建议

**总表（provisional，可被作者改判）**

| 原型 | 对应吸收项 | 实跑核心结果（[S]，引自原报告，本轮抽查 JSON） | provisional | 候选物是什么 | 不是什么 |
|---|---|---|---|---|---|
| P-01 上下文位置夹具 | G-02（位置策略/位置敏感性；不在本轮七个 gap 内） | 9/9 判据 PASS；3 个指定负例均被抓住；基线（不套策略）1 PASS / 4 FAIL；AUX-WARN-01 WARN；重复运行同字节 | **adopt-as-candidate** | 「native 缺口实证 + must_keep/首尾槽/顺序敏感 digest/truncated_ids/WARN 的 scratch 契约语义 + 3 负例」 | 不是 `context_packer` 已原生具备；不是 U 形曲线证据 |
| P-02 槽位证据评审判据 | G-03（typed critique；不在本轮七个 gap 内），并部分回应 G-10 | 8/8 case 符合预期；4 个指定负例 + 2 个额外负例全部 rejected exit1；边界 partial→human_review exit1；正例 accepted exit0；run1/run2 9/9 文件逐字节相同 | **adopt-as-candidate** | `slot-critique/1` 草案形状 + 确定性 critic 映射 + checks 可嵌入性 + 冻结权重/阈值 + 8 个夹具 | 不是语义真实性/模型质量结论；不是生产 schema |
| P-03 合同保持片段宏 | G-04（section 级宏/可逆展开；不在本轮七个 gap 内） | 8 节点 / 20 边；freq=2；两 occurrence 三条准入全 PASS；expand 逐字节恢复 8/8 section；N1/N2/N3 均被拒；Δ=+1803 字节（仅图级口径） | **adopt-as-candidate** | section-graph + macro 模型 + 三准入 + 可逆 expand + Δ 口径 + 负例；两份真实 community 文档的 4 节 | 不是纯文本压缩收益；不是全仓复用率；不是生产 schema |

### 4.1 P-01 · 上下文「位置策略」夹具

- **结果（[S]，报告 §2–§3）**：fixture 6 条 entry、`role=reviewer`、`max_chars=478`，任何置换恰好只留 2 条；5 种置换 `original/reverse/must_keep_head/must_keep_tail/must_keep_mid`。scratch 外层策略 5/5 保留 must_keep 且落 head（判据要求 ∈ {首,尾}）；现口径基线 1 PASS / 4 FAIL（M 在中段即被截）。C1–C9 共 9 条判据全 PASS；`overall=PASS`（本轮读了 `run-result.json` 确认）。3 个指定负例均按契约 FAIL：NEG-01 原生丢 must_keep 且 `validate_pack` 返回 `[]`；NEG-02 顺序不进 digest 的坏 digest 被拒；NEG-03 截掉 citations 后原生仍 `[]`、scratch 深比较抓出。AUX-WARN-01 为 WARN（2 条 must_keep 只够 1 条，列出 `dropped_must_keep` 与被截 ids）。重复运行结果文件 sha256 相同（`ed23326e…`）；既有 `test_context_packer_contract.py` 9 tests OK；`context_packer.py` sha256 `b934d6d5…` 与 `git diff` 均未变。
- **关键限定（报告 §0、§4.1）**：现有 `context_packer` 原生**没有** `must_keep` 语义、位置/头尾槽策略、顺序敏感 digest，report 无被截 entry id 清单，`validate_pack` 不校验 citations 与源一致，也无 WARN 通道。「must_keep 必留且首尾 / 顺序进 digest / 被截 id 可见 / WARN」四类判据只由 **scratch 外层 wrapper**（重排喂给 `pack_ids` 的 ids + 包装层比对/派生 digest）满足。因此候选的不是「context_packer 已经会做」，而是「native 缺口实证 + 外层策略语义草案 + 负例夹具」。
- **局限（报告 §4.2–4.3）**：仅合成 6 entry、单一 must_keep；正例统一放 head 槽，tail 槽只由 `slot in (head, tail)` 判据覆盖；`_add_entries` 首条塞不下即 `break` 的 greedy 观察未触发、未作判据；未测 U 形曲线（需真实模型调用）；`truncated_ids` 用补集派生，遇到 relations/角色过滤不适用；未跑全量 verify/conformance。
- **Provisional**：**adopt-as-candidate**。「采用」的边界是：内部保留为候选输入，供后续（需作者批准）评估是否把 `must_keep`/位置策略/顺序进 digest/被截 id 清单/WARN 做成 context_packer 原生能力。**不是**原生能力事实，**不是**对 U 形位置效应的质量证据。
- **需作者批准才会做（本轮没做）**：改 `desktop/src/core/context_packer.py`；改 `nf-context-pack/1` / `nf-context-report/1` 或 `nf-wiki-pages/1` schema；改 `docs/context-packer.md`；新增/修改契约测试、baseline、`verify.sh`、GATES；把 `p01-context-position-*` 之类 scratch 命名注册进 protocol；公开面表述。

### 4.2 P-02 · 槽位级证据支持度评审判据

- **结果（[S]，报告 §2）**：8 case。`01-positive-supported` accepted exit0（score 1.0）；`02-partial-review` partial（evidence_match 0.588235）→ human_review exit1（score 0.87647）；4 个指定负例 `03`（无 quote 自评 0.9）、`04`（缺 evidence 自评 0.95，输出 `evidence:null`）、`05`（partial 冒充 accepted）、`06`（quote 存在但 digest 错）全部 rejected exit1；2 个额外负例 `07`（多 bogus 字段 → output_schema fail）、`08`（缺引用标记 → cite_src fail）虽 supported 仍 rejected；`summary.json` `all_expectations_met:true`、`case_count:8`、`summary_digest=97de1a7e…`，run1/run2 9/9 文件逐字节相同（`determinism_digest=fd002cff…`）；`weights_frozen` sha256 `a87db08d…`；harness sha256 `4810d4a4…`。生产 `nf-app-core.exe slot-task-submit` 只读复算：`task_id=st_2cc2f34943b00f10`、`task_digest=2cc2f349…`。结果 `checks[]` 都是恰好五键 `{id,kind,verdict,path,message}`（生产 checks 原样 + scratch `critique:<slot>:*`），形状可嵌 V6-45 但本原型没写 acceptance。
- **关键限定（报告 §3）**：只用 1 个真实 `nf-slot-task` 槽 `cards`；`evidence_match` 是词法 `grounding.overlap`（去 `[...]` 后），**不能识别语义否定、同义改写或事实蕴含**；阈值 0.8 沿用 grounding 默认、partial 下界 0.4 是运行前手冻的原型选择、未校准；权重 (0.5,0.3,0.2) 运行前冻结，不看结果调；`schema_fit`/`constraint_ok` 二值；`human_review` 用 fail-closed 的 exit 1、`accepted=false` 是本原型出口约定。`slot-critique/1` 未注册进 protocol；`context_refs` 的三条证据写在 scratch fixture（`ref_id/chunk_id/text/digest`），未改生产 `nf-slot-task.context_refs` schema。未测多槽聚合（聚合规则只在报告文字里），未训练 critic、未调模型。
- **Provisional**：**adopt-as-candidate**。候选物 = `slot-critique/1` 草案 + 确定性 critic 的硬门槛/映射 + `checks[]` 嵌入形状 + 冻结权重阈值 + 8 例夹具，作为 G-03/G-10 的后续候选输入。**不是**生产 schema、**不是**语义真实性结论、**不是**质量评级。
- **需作者批准才会做（本轮没做）**：注册 `slot-critique/1` 或任何 protocol schema；改 `nf-slot-task` / `nf-slot-task-submission` / acceptance 形状或写 acceptance；把 score 或 checks 接入门禁/verify/测试清单；改 grounding 阈值或权重公式；任何模型调用。

### 4.3 P-03 · 合同保持的「片段宏」最小原型

- **结果（[S]，报告 §2–§4）**：手选 `community/数据标注与标注质量域包/modules/C02a_…口径登记.md` 与 `community/合成数据生成域包/modules/C03a_…口径登记.md`，各取 §1/§3/§4/§5 四节 → 8 节点 / 20 边；freq=2、distinct documents=2；`interface_stable` / `execution_closed` / `verification_reachable` 三条准入 PASS、`dictionary_eligible=true`（本轮读 `result.json` 确认 admissions 均 pass）。macro canonical sha256 `2132a962…`（2553 B）；compressed canonical sha256 `921bafe2…`（8207 B）；run1/run2 3 件逐字节相同。`expand_compressed` 后 nodes/edges 相等、8/8 section 文本原文件 bytes/sha256 相等（nodes sha `140e0afd…`、edges sha `a6f27fe8…`）。Δ(g) = 10010 − 2553 − 5654 = **+1803 字节**（18.012%，图级 canonical JSON 字节口径）。N1（文本相似 0.996471 但端口类型/资源族不一致）→ interface_stable fail；N2（吞掉 emit verifier 需求，expand 仍成功）→ verification_reachable fail；N3（共享节点/端口冲突）→ frequency 0/conflict；三者均 `eligible=false, rewritten=false`。
- **关键限定（报告 §3.3、§5）**：两个 occurrence 是**逐字节同模板**的手选文档（§1/§3/§5 文本相同，§4 仅事件前缀不同），不能外推为全仓复用率或领域语义可互换；verifier hook 只做**静态**取证（check32 存在，produce 由文档显式、emit 由 `payload_registry.scan` / `event_registry.json` 推导而非 §4 原文显式；scope/boundary 无 hook），未运行完整 verify.sh / check32 / pytest；`weak_order` 只是文档节序不是数据依赖；typed ports/role/合同是手写 scratch 图模型，不是生产 schema 解析产物；**Δ 正收益只在图级字节口径成立**——纯文本 2892 B 对照 8207 B 为 −5315 B（负），不得表述为文本压缩率；Reuse/Cut/Risk 项未加。
- **Provisional**：**adopt-as-candidate**。候选物 = 三准入（interface stable / execution closed / verifier reachable）+ 可逆 expand 逐字节判据 + Δ 口径及口径敏感性 + 负例形状，作为「precision assembly / 可逆宏」方向的机制候选。**不是**生产宏字典、**不是**压缩收益承诺、**不是**质量背书。
- **需作者批准才会做（本轮没做）**：注册 section-graph/macro 类 schema 或字典；改 `app/docs/CONTRACT.md` §5.13 的 `granularity{paragraph,slot}` fail-closed 行为（`NF-ASM-013`）或执行器；改任何模块文档/community 文档；自动挖掘全仓；把 scratch 结果写成协议/标准集/公开文案。

## 5. 论文数字与质量背书边界

- 吸收报告 §5 已定：合格判据只来自内部链（verify check 族 → audit 建档 → 五维自评 → 真实战例）；论文只作机制借鉴。**本报告重申并执行**：arXiv 论文自报的任何实验数字（例如 SkillZip 的压缩/依赖保持/verifier 可达比例、Self-RAG 的评测增益、GraphRAG 的 comprehensiveness/diversity、Prompts→Contracts 的 270 runs/120-of-120、Agentic Skills 综述的 49,943/约 80%、Lost in the Middle 的 56.1% 等）**只是论文自报**，在本次缺口收口与采纳建议中**不作** NF 的能力、质量、成熟度、优先级或立项的论据，也不用于给 P-01/02/03「背书」。
- P-01（9/9 判据 PASS、3 负例被抓）、P-02（8/8 期望符合、两次运行同字节）、P-03（三准入 PASS、Δ=+1803）是 scratch harness 在特定合成/手选夹具上的**本地结果 [S]**：它们说明原型按自身规格可运行、可复算，**不是**生产门禁结论、**不是** was 裁决、**不是**质量评级。按 ON-03 的 should/did/was 分层，harness 的 PASS/FAIL 属「生产者报告/did 内容」，不能代替审计层 was；本报告只给候选建议。
- 即便三份原型都通过了自己的判据，吸收报告 §6 的遗留仍在：未跑全量 verify、未穷尽全仓、未调模型、未做外部实测。P-01 未测模型位置效应本身；P-02 未测语义；P-03 未测实际运行与全仓复用。
- **公开文案纪律**（吸收 §3.3.3）：公开面提及外部项目只写「机制借鉴 + 实证判定」一句式结论，不展开推崇性叙事；本件在内部审计目录，不是公开文案。

## 6. ON-01..ON-10 的定位与对本次决定的输入（相关部分）

### 6.1 命名冲突与定位

- ON 系列是并行的「本体 / 真源 / 账本 / 迁移」审计与一个 freshness 切片，与文献吸收/原型 P-01/02/03 是**两条线**。本轮只读相关摘要与未决项（§1.1），未逐字通读非相关章节。
- **ON 的 G-06 ≠ 本报告的 G-06**：ON-01 §4 / ON-06/07/08/09 的 G-06 是 Windows IADE 三份蓝图中的工单「freshness：GATES/SELF_AUDIT 对齐当前 HEAD」（执行器 `scripts/windows_gates_freshness.py --check --json`）；本报告的 G-06 是吸收报告 §3.3 的「宏的 name→contract→outline→source 分级 hydration」。**同名不同物**，不能拿 ON-06/07/08 的 slice 去关闭本报告 G-06，反之亦然。
- **ON 不关闭本报告任何 gap**：ON-01..10 没有为 G-01/G-05/G-06/G-07/G-08/G-09/G-10 新增能力或 schema。其已落盘实现（`scripts/on06_slice.py`、`desktop/src/core/on06_g06_readonly_view.py`、`scripts/on10_migration_guard.py`、`app/tests/test_windows_on06_slice.py`、`app/tests/test_windows_on10_migration_guard.py` 等，见 ON-07/ON-10 报告）属于 slice-local 本体原型，不是 P-01/02/03 的产物，也未注册为全局 schema。ON-08 的验收结论是「slice-local PASS」，其报告明确不等于 NF 全局 quality 或 production release。

### 6.2 对本次决定有约束力的点

1. **verdict 的归属（ON-03 §0、§1）**：PASS/FAIL 只属于审计层 was；Gate 定义里只是目标（should），执行器打印只是自报（did 内容）。因此 P-01/02/03 的 harness PASS 与 ON-08 的 slice PASS 都是自报/本地结果，不能写成 was 或质量结论——这也是本报告对三份原型只给 `adopt-as-candidate`、不写成「采纳通过」的理由。
2. **canonical 对象与 ledger 仍是提案（ON-02 §0/§11、ON-04 §0/§11）**：六类对象中只有 `nf-contract/1` 有自洽 schema 但 protocol/ 内无真实实例；Gate 无稳定唯一名/定义摘要、Run 无 attempt id、Release 无记录。P-02 的 score 不能进任何 canonical verdict；任何要改 schema/账本的动作都在作者未决清单内。
3. **「contract」一词多义（ON-02 Q-08）**：至少有 `machine_contract`、`nf-contract/1`、`*_contracts.json`、域件四义。所以 G-09 讨论的只是 `machine_contract` 顶层词表，其 constraints/acceptance 不能与 `nf-contract/1` 的 artifact 级字段混同；ON-02 Q-04（`run_id=plan_digest[:16]` 重跑不唯一）与 Q-03（gate 无稳定唯一名/definition_digest）说明 G-01 类运行时改动前还要先面对这些未决。
4. **不假绿/不自动升格（ON-09 §0、ON-10 §0/§7）**：ON-09 两条硬规则（旧状态不自动升格为 was；新账本启用前 legacy 仅 claim）与 ON-10「`guard_ok=true` 只表示不变量通过、不是质量通过」与本轮「不改 GATES/baseline、不把 scratch PASS 写成生产通过」同向。同理，`adopt-as-candidate` 只代表进入候选讨论，不代表通过。
5. **不引用 ON 快照当当前状态**：ON 报告各自的 HEAD/门禁数字（如 ON-03 的 freshness exit 1、GATES 38 PASS/2 FAIL、ON-07 的 acceptance 12/12、ON-08 的 S0/view_digest）都是其时日期的快照；本轮未重跑 freshness/gates，不拿它们判断当前。本轮自己的只读快照只有页首的 HEAD `0fd8744…` 与 `git status` 的两件既有修改。

## 7. 需要作者批准 / owner decision 的清单

| # | 决定 / 批准事项 | 相关 gap/原型 | 建议默认 |
|---|---|---|---|
| D-01 | 是否把 P-01 的 must_keep / 位置策略 / 顺序敏感 digest / truncated_ids / WARN 做成 `context_packer` 原生能力（改实现 + schema/report + 契约测试） | P-01、G-02 | 本轮只保留候选；批准后才立项 |
| D-02 | 是否注册 `slot-critique/1`、扩展 `nf-slot-task` checks/acceptance、冻结权重阈值 (0.5/0.3/0.2, 0.8/0.4) 与 human_review 出口约定 | P-02、G-03、G-10 | 作者批准前不注册、不接门禁 |
| D-03 | 是否把 section-graph/macro 做成正式候选 schema、改 `granularity{paragraph,slot}` fail-closed、允许改模块文档/建宏字典 | P-03、G-04、G-06 | 作者批准前只在 scratch |
| D-04 | 是否把任何候选写入 protocol/标准集/verify.sh/GATES/baseline/tests list/公开文档 | 全部 | 作者批准（STRATEGY §3.2/§四）；本轮未写 |
| D-05 | G-01 是否进入「可编排构件」立项；G-07 是否继续挂账（模型调用须作者显式解封外部实测） | G-01、G-07 | 默认 defer |
| D-06 | G-05 是否做只读表达力实验；G-09 是否进入 `machine_contract` 封闭词表变更（需重签 223 件、conformance 重批） | G-05、G-09 | 默认 defer；先只读实验/owner 决定 |
| D-07 | 是否开 G-08 的离线 scenario × fault-injection scratch 套件；model-substitution 列等作者触发 | G-08 | 离线可 scratch；换模型列 defer |
| D-08 | G-10 是否泛化归一化合成约定（否则跟随 P-02/G-03 走） | G-10 | 默认 defer |

## 8. 本次做了什么 / 遗留 / 设计偏差

**做了什么**：① 全文读吸收报告与 P-01/02/03 三份报告；② 读 ON-01..ON-10 的相关部分（摘要、未决项、slice 定位）；③ 对结果 JSON/仓库若干处做只读抽查（§1.2），核对关键数字（P-01 overall/baseline、P-02 summary、P-03 admissions/cost/negatives、`contract.schema.json` 顶层键、CONTRACT 的 plan/2 与 witness 行、retriever 两层、eval harness/protocol、git HEAD 与 status）；④ 写出本文件，给出七个 gap 的逐条收口与 P-01/02/03 的 provisional 建议。

**遗留**：① 七个 gap **没有任何一个被关闭**；G-01/G-05/G-06/G-07/G-09 维持开放（多为 defer），G-08/G-10 仅得部分回应；② P-01/02/03 仍是 scratch 候选，是否推进见 §7；③ 本轮未重放三个原型的 harness，未跑 verify.sh / pytest / MSBuild / run_gates / freshness / conformance，未调模型、未做外部实测；④ 吸收报告 §6 的遗留（未穷尽全仓、G-08 原未读 eval_harness 已在本轮补读）仍在；⑤ ON 报告只读相关部分，其快照数字未复核。

**设计偏差（如实登记）**：① 文件名日期是 2026-12-24（任务约定），实际核对发生在 2026-12-25 凌晨，快照以页首为准；② 报告落在 `results/app/WINDOWS_IADE_AUDIT-2026-12-21/`（同目录既有审计档案），主题跨模块/上下文/本体，不局限于 WINDOWS IADE；③ 本文件是唯一落盘件，无 schema/代码/夹具改动；P-01/02/03 的既有 scratch 夹具未动；④ 对 `eval_harness` 的补读（吸收报告时未读）只增加了 G-07/G-08 的现有覆盖说明，不改变「缺编译回路/缺成套 fault-injection+换模型回归」的判定；⑤ ON 的 G-06 freshness 与本报告 G-06 同名冲突已在 §6.1 显式处理。

## 9. 只读复核入口

- 吸收报告：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/PAPER_MECHANISM_ABSORPTION-2026-12-24.md`（§2、§3.3、§4、§5）。
- 原型报告：同目录 `P01_CONTEXT_POSITION_REPORT-2026-12-24.md`、`P02_SLOT_CRITIQUE_REPORT-2026-12-24.md`、`P03_SECTION_MACRO_REPORT-2026-12-24.md`；结果件在各自 `P01_CONTEXT_POSITION/run-result.json`、`P02_SLOT_CRITIQUE/result/run1/summary.json`、`P03_SECTION_MACRO/result/run1/result.json` 与 `result/negatives/summary.json`。
- 本体线：同目录 `NF_ONTOLOGY_ON01_TRUTH_MAP-2026-12-24.md` … `ON10_MIGRATION_GUARD-2026-12-24.md`、`ON07_SLICE_IMPLEMENTATION_REPORT-2026-12-24.md`、`ON08_ACCEPTANCE/ON08_ACCEPTANCE_REPORT-2026-12-24.md`。
- 仓库只读复核（本轮实读、未改）：`protocol/schema/contract.schema.json` 顶层 properties；`app/docs/CONTRACT.md` §5.12–5.13（L170–209、L256–268）；`desktop/src/core/retriever.py` L8–9；`docs/context-packer.md`；`protocol/eval/protocol.json`；`desktop/src/core/eval_harness.py`。

---

*报告完 · 2026-12-24 档期 / 2026-12-25 凌晨核对 · tree-2c5acfe2060aca6c / gap-g01,gap-g05..gap-g10,lit-decide-review · 只读综合产物；未改代码/schema/协议/GATES/baseline/tests，未 commit/reset*
