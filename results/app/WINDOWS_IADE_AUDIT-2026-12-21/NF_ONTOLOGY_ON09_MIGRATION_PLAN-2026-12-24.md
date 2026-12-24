# NF 本体 · ON-09 旧账本 / 旧蓝图层映射与迁移路线（设计提案）

> 性质：**只设计，不实施**。本报告是迁移路线提案，不是已批准 schema，不是新真源；不改任何代码 / schema / GATES / baseline / tests；不 commit、不 reset。唯一落盘＝本文件。
> 标题日期：2026-12-24（与文件名一致）；实际读取 / 快照：2026-12-25 00:36–00:42 +08。仓库：D:/NinFenz。
> Timeline：tree=tree-89b8fc11482685fa；task=onto-migration-plan（来自 lead 指派；仓库内检索不到该 tree/task 的对象或 schema，只当协作引用）。
> 上游：已全文阅读 ON-01..ON-05（2026-12-24 版）。本报告沿用其六类对象、should / did / was 边界、账本草案与身份规则；不重开本体设计，只回答「旧源怎么映射、何时能切换、何时算迁移完成」。上游未决项仍为 [?]，不替 owner 拍板。
> 对齐 ON-06《G-06 freshness 只读链》（slice-spec，2026-12-24）：首条 slice 的 slice-local 选择以其为准 —— ledger_id=ldg:on06-g06；gate:windows-iade:g06-freshness@1（suite windows-iade）；typed subject kind=g06-freshness-input/1（HEAD + 三份输入原始字节的 manifest）；run:on06-run:<attempt_id>；case evidence nf-on06-g06-case/1；release:on06-g06-rehearsal:1；本 slice 只允许 evidence.recorded / run.closed / adjudication.recorded / release.decided 四种事件。ON-06 是 slice-local [S] 规格，不是全局 schema / 权限批准；全局命名与角色仍待 owner。
> 图例：[E]＝仓内文件 / 字段 / 本次只读实测；[P]＝本报告或上游提案（尚未存在，不是已批准 schema）；[?]＝待 owner 裁决。

## 0. 一页结论

1. **两条硬规则（全文不可被后文豁免）**
   - **旧状态不能自动升格为 was。** GATES / SELF_AUDIT 的 PASS / FAIL、verify / conformance 的 summary / verdict、risk 的 fixed / accepted / open、蓝图的 implemented / partial、Timeline 的 done、registry 的 active、文档数字，都是 claim（生产者自报 / 治理处置 / 叙述快照 / 协调词 / 投影），不是 was。was 只能由被授权的审计角色，按钉住的 gate 定义、主体、证据集合复算后，以账本 adjudication.recorded 追加（见 §1、§4）；不能因为「文件里已经写了 PASS」「旧系统一直这么用」就迁移成 was。
   - **新账本首次启用前 legacy 仅 claim。** 在首个经授权的 ledger 前缀生效（owner 批准 ledger_id / 权威域，首条合法条目入账并锚定 checkpoint）之前，一切旧文件只能以 legacy-claim/1 只读显示，canonical 状态一律 UNKNOWN；不得进入新的 was、release eligibility 或门禁判定。启用之后旧数据**仍然**只是 claim：启用只让新记录有权威，不会追认旧状态；旧报告甚至不能自动当新证据，除非按 §4 的 evidence 规则冻结且用于它真正 about 的主体。
2. **迁移不是「把旧状态转换 / 导入」，而是权威的逐切片切换**：冻结旧语义（只读）→ 建立新账本 → 对新主体做一次新的执行取证 → 审计角色裁决（was）→ 派生状态 → 消费者改读 canonical → 旧权威退役为只读档案。六类中没有任何一类靠批量转换旧字段得到 canonical 实例。
3. **第一条 slice＝G-06 freshness**（ON-01 §4 的推荐）：唯一 gate 是现有只读检查脚本 `scripts/windows_gates_freshness.py` 的既有判据（`--check --json` 的 ok 结果），不新增、不修改判据。它同时逼出 typed SubjectRef、Gate 定义摘要、一次新 Run、原始 Evidence、审计裁决与消费者切换六个关键点，范围却只有一条谓词。
4. **当前实测（只读，约 00:40 +08）**：HEAD `c6827fb10514074388f40038d67cf593482d9dd7`；工作区已有并行会话改动 `M app/results/GATES.json`、`M app/results/SELF_AUDIT.json`；GATES.head = SELF_AUDIT.head = `a1194815b5fc54be1f2263ff501521cf1396e07b`；freshness 脚本 `ok=false`、exit 1、issues 两条 stale。GATES 40 条结果 38 PASS / 2 FAIL（QA0 q0-encoding、QA1 q1-core-test）只是自称 a119… 主体上的旧 claim。按新模型，在完成合法捕获 + 授权裁决后，这个 slice 的预期 canonical 结果是 **FAIL（阻断）**；尚未入账 / 无裁决时 canonical 查询是 **UNKNOWN（NO_ADJUDICATION）**，不是 FAIL 也不是 PASS。迁移成功不是把它变绿，而是能给出可复算、可追溯、绑定当前主体的结果（无论 FAIL 还是 UNKNOWN），并让该决定生效。
5. **六类从哪来**：gate 来自 suite owner 的定义（现行 `gates.json` / verify / assertions 只是候选定义，缺唯一名、per-gate version、definition_digest、evidence_policy）；run 来自新的真实尝试（旧 `nf-run/1` 等只是 native 检查点 / 原生记录）；evidence 来自新增的确切字节（`ev:sha256:…`）；adjudication 是 Evidence 子型（不是第七类）；release 来自具名发布责任人按政策追加的决定；unit 来自原生定义源（04 / 03 / 05 / community）加内容摘要；contract 只取 `nf-contract/1`，目前无真实实例。legacy 报告可冻结为 evidence，但「冻结」只证明有这些字节，不等于证明它关于某个当前主体的结论。
6. **哪些旧源不会成为六类实例**：三份蓝图与核验清单、Timeline / tasks、文档数字、registry 投影、risk 治理账、质量 baseline、旧 audit、回执与 `nf-ai-ledger/1`、发布候选 manifest 等，保留各自原生用途或只读展示，只作 evidence / 政策 / 投影 / 协调记录，不进入 derive。能成为 canonical 输入的只有：原生定义（→unit）、suite 定义（→gate）、新执行（→run / evidence）、授权裁决（→adjudication）、具名决定（→release）。
7. **双真源窗口按切片有界**：切换中的切片，canonical ledger 是唯一决定依据，legacy 只并列显示、不投票；不允许「两边取有利」「取最新时间」「ledger 不可用就回退旧绿」。窗口从首次用 canonical 状态做决定起，到该切片全部消费者改读为止；到期未完＝未完成。窗口期内不回滚到 legacy 权威；实现有缺陷就阻断（fail-closed）并追加新版本 / 新记录修复。
8. **不回滚、保历史、不改 baseline 假绿**：旧文件字节不改不删；修正只能追加（新版本、revoke、supersede、新 attempt、新证据、新裁决）。baseline / GATES / SELF_AUDIT / tests / 阈值不为迁移而改；要绿只能用真实改进通过原生流程。定义口径变化＝新 gate 版本 / 新 digest，旧观察保留（例如 `async_void` 白名单口径变化使 44→0，不是同一谓词的 44 变 0，不得据此说旧红被修绿）。迁移本身也不宣称产品质量变好。
9. **完成定义**：迁移完成＝声明的 scope 内所有决定消费者只从通过校验的 ledger 前缀 + 钉住的 active gate 定义 + 当前 typed subject 得到状态；每个旧源有明确处置且不再供决定；baseline / GATES / tests 未被迁移改绿；有具名 owner 签收与可复算的完成审计证据。完成不是「旧文件全删」「六类全填满」「GATES 全绿」，详见 §9。
10. **需 owner 先裁的阻塞项**：ledger 作用域 / id、schema / 域标签冻结、writer / auditor / release owner 的授权与分离、gate 命名 / 版本 / definition_digest / evidence_policy、subject 粒度与 worktree 捕获算法、外部 checkpoint 锚定、是否允许 legacy 回溯裁决（默认否），详见 §10。未裁定的部分保持 UNKNOWN / 不写；本报告不替 owner 选。

## 1. 迁移公理（A0–A10）

| # | 公理 | 说明 |
|---|---|---|
| A0 | 只增不改，保历史 | legacy 原件字节不改、不删；ledger 条目接受后不改不删不重排；所有更正＝追加新记录（新版本 / 新 attempt / revoke / supersede）。 |
| A1 | 无证据不肯定 | 缺失 / 不可解析 / 不自洽 → UNKNOWN 或 CONFLICT，fail-closed；绝不默认 PASS，也不把 legacy claim 当证据（除非只是证明「当时存在这些字节」且 subject 绑定正确）。 |
| A2 | 单写者 | 定义层写 unit / contract / gate / release；executor 写自己的 run；producer 写自己的 evidence；只有 registered auditor 写 adjudication；ledger ingress 只机械鉴权 / 排序 / 写；其他只读。 |
| A3 | 身份、内容、状态分开 | id 稳定，digest 钉住内容与主体；状态由 derive 派生，不落成可变字段。 |
| A4 | 同一 SubjectRef 跨层传播 | contract artifact → gate applicable kind → run.subject → evidence.about → adjudication.subject → release.subject 必须同一 {kind,digest}；commit 不覆盖工作树。 |
| A5 | 谓词变更＝新定义 | 规则 / 阈值 / evaluator / verdict 映射 / evidence_policy 任一变 → 新 gate version + 新 definition_digest，旧观察永不重标；不得借迁移改定义。 |
| A6 | 治理处置不能替代 was | risk accepted / fixed、Timeline done、旧 audit 100、蓝图数字、旧 GATES 绿都不能翻 verdict 或充当豁免；豁免只可由 policy 明示、具名、有证据。 |
| A7 | 不造假绿 | 不改 baseline 数字 / 阈值 / tests / 生成器输出来迎合迁移；不手改 GATES / SELF_AUDIT；不做 no-op 刷新换 head；不把「重跑过」当「通过」；不把迁移完成当质量通过。 |
| A8 | 不回滚到 legacy 权威 | 切片切换后，即使新链路出问题也不得退回把旧 claim 当决定；阻断在 canonical UNKNOWN / FAIL，用新版本 / 新记录修复。 |
| A9 | 范围最小、一次一片 | 一个 slice 只放一个谓词（或同 owner / 同 evaluator 的极小组）；完成并关闭窗口后再开下一片；禁止大爆炸式迁移或一次性全量回溯。 |
| A10 | 旧状态是历史而非敌人 | 它们作为 dated claim / evidence 保留可查；文档与报告仍可引用，但必须带 legacy 标签与原主体；「弃用」是撤销权威，不是删除。 |

## 2. 迁移专用术语

| 词 | 定义 |
|---|---|
| legacy claim（legacy-claim/1） | 旧载体中的状态或数字，按来源类型只读显示的声明；带 source path / pointer / legacy id / raw value / legacy_head / captured_at；不是 was，不参与 derive，不作 eligibility。 |
| claim 类型 | producer_self_report（GATES / SELF_AUDIT / verify / conformance / audit）；governance_disposition（risk / REMEDIATION）；narrative_snapshot（蓝图 / checklist）；coordination_claim（Timeline / task）；projection（registry / docs numbers）；definition_candidate（suite 定义）；native_definition（模块 / 管线 / 资产 / 包原生定义）；policy（release_policy / contract_lifecycle）。 |
| canonical slice | 一个 gate（或同一 owner / evaluator 的一组 gate）从定义到消费者切换的完整闭环：gate 定义 → 新 Run → Evidence → adjudication → 派生状态 → 消费者切换。 |
| 启用（enablement） | owner 批准 ledger_id / 权威域 / 写入与裁决角色后，第一条合法条目入账并锚定 checkpoint 的时刻。此前没有 canonical 状态，只有 claim；此后新记录有权威，旧 claim 仍非 was。 |
| 双真源窗口 | 一个 slice 从「canonical 可用于决定」到「该 slice 全部消费者只读 canonical」之间的过渡期。规则见 §6。 |
| 冻结 F0 / F1 / F2 | F0 语义冻结（旧状态仅 claim）；F1 停用为决定输入；F2 权威退役（归档只读）。见 §5。 |

## 3. 当前快照（只作锚定，不是权威）

日期 2026-12-25，约 00:36–00:41 +08；全部来自只读读取或只读命令，均属该时点的 legacy claim / 实测 [E]。

| 载体 | 本次读取 | 读法 |
|---|---|---|
| git | HEAD `c6827fb10514074388f40038d67cf593482d9dd7`；`git status --porcelain` 仅 `M app/results/GATES.json`、`M app/results/SELF_AUDIT.json`（并行会话，不是本任务） | 当前工作树与 HEAD 不一致；这两个文件的实际字节可能还在变。 |
| app/results/GATES.json | schema `nf-app-gates/1`；head `a1194815b5fc54be1f2263ff501521cf1396e07b`；results 40 条 = 38 PASS + 2 FAIL；FAIL 为 QA0 `q0-encoding`、QA1 `q1-core-test`；open_items 含 S3 / S15 / S19 | 自称 a119… 主体的生产者报告；不是当前 HEAD 的 was。 |
| app/results/SELF_AUDIT.json | head 同为 `a1194815…`；summary `{covered:15, dimensions:18, gap:0, open:3, p0:2, p1:3}`；18 维中 covered 15、open 3（S3 / S15 / S19） | 另一个生产者报告 / 自评；非 was。 |
| scripts/windows_gates_freshness.py --check --json | `ok=false`、exit 1；`git_head=c6827fb1…`、`gates_head=self_audit_head=a1194815…`；issues＝stale GATES.head、stale SELF_AUDIT.head | 只在本次只读调用上成立；不是本报告产生的 canonical run / 裁决。 |
| protocol/verification_report.json | schema verify v2.35；summary 28 pass / 2 fail / 2 warn；declared.report_items 32、expected_checks 57；built_for_date 2026-12-15 | 32 条样本自报；≠ 57 道全量；无当前 head 绑定。 |
| protocol/conformance_report.json | verdict `non-conformant`、passed 26 / total 27、root `ec8da8f5ba3b9396b2ce9d5df295447cf0c25656ae74d858553cd3b0174c5588` | 一次报告观察值；定义面本报告未核实。 |
| results/app/WINDOWS_IADE_AUDIT-2026-12-21/risk.json | head `2fb58146c955163e99d7c6ed5d8b9d69cf560967`；36 项 = fixed 19 / accepted 14 / open 3；audit_commit `5ab6cba2…` | 治理处置台账；--check 只证结构，不是 was 或豁免。 |
| results/app/WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json | head `86d6532f…`；`async_void=0`、`null_forgiving=0`、`json_object=1860` 等（本次读取的 metrics） | 棘轮基线快照；与蓝图 v3 的 2fb58146c 时值（44 / 356 / 2,298）不同口径 / 时点，不是「同一谓词变绿」。 |
| 三份蓝图 + 核验清单 | v1（12-22）/ v2（12-23）/ v3（12-23）基线 `2fb58146c`；v3 的 G-06 是工单「gate 证据对齐 HEAD」；`THREE_BLUEPRINT_CHECKLIST-2026-12-24.md` 是 12-24 只读核验（5 implemented / 17 partial，引用旧 tree-9feff…） | 历史叙述 / 建议 / 带日期的核验 claim；不是 gate、不是 was。 |
| desktop/src/core/registry.json | `truth_source=02_联动注册表.md`；本次计数 modules 13、protocols 107、subscriptions 1、mount_points 1；自述是投影 | 在册登记的机读投影，不是 canonical Unit；02 是登记源。 |
| Timeline / tasks | 本会话只有 lead 消息里的 tree / task id；仓库与检索不到对应 schema / 对象。仓库里的 `nf-order-timeline/1` 是订单域只读聚合（`app/schema/order-timeline/nf-order-timeline.schema.json`），不是 DSH Timeline | coordination_claim，不可作证据或验收。 |

说明：这些数字只用于证明「旧源彼此不一致，且多数挂在旧主体上」，不用于得出结论；它们会随并行会话改变。本报告不冻结也不修正它们。

## 4. 旧源 → 六类 canonical + ledger 的映射

### 4.1 核心旧源总表

| 旧源（当前载体） | 现在是什么（ON-01..05 定性） | 目标 canonical / ledger 落点（成立条件） | 本路线处置 |
|---|---|---|---|
| **三份蓝图 + 核验清单**：`results/app/WINDOWS_IADE_INTERNAL_ENGINEERING_BLUEPRINT-2026-12-22.md`、`…-v2-2026-12-23.md`、`…-v3-2026-12-23.md`、`THREE_BLUEPRINT_CHECKLIST-2026-12-24.md` | 叙述 should / 建议 + 编写时快照（旧 HEAD 2fb58146c）；implemented / partial / missing 是某次核验 claim；G-xx 是工单不是 gate；核验清单还引用旧的 tree-9feff… / bp-*-audit | 永不成为 canonical 实例。只能作为 Evidence（且只 about 其文件字节 `file/1`，或作为设计输入）；「优秀线」可启发未来 Contract acceptance 或 gate 定义，但都是 owner 正式发的新版本；G-06 工单名不得当 gate id | F0 → F2：永久只读叙述档案；不自动升格；不改写旧蓝图。 |
| **Timeline / tasks**：DSH tree-89b8fc11482685fa；本任务 onto-migration-plan；历史任务名仅见各自 lead 消息 / 报告文字 | coordination_claim；不是 canonical 对象；仓库无对象 / schema / 导出；不写仓库域事实 | 永不进入六类 / derive / eligibility。若日后有导出：只可冻结为 evidence（about 文件字节 `file/1`）或只读显示；task 状态不改写仓库对象 | F2：永久只读 display claim；无导出就记 unknown，不编造。仓库的 `nf-order-timeline/1` 是另一域对象，不得混当。 |
| **GATES / SELF_AUDIT 的定义**：`app/gates/gates.json`（`nf-app-gates/1`；9 族 40 checks；QA0 内 `q0-schema-json` 重复两次且规则不同）、`app/gates/dimensions.json` | Gate 定义候选（suite: windows-qa）；QA0–QA8 是族不是 gate；缺 stable_name 唯一、per-gate version、definition_digest、evidence_policy、生命周期 | → Gate：只能由 suite owner 改名去重、定版本 / 定义摘要 / 证据策略后登记（`gate:<suite>:<stable_name>` + version + 完整 definition_digest）；首 slice 只取既有 freshness 一条（不在 gates.json 40 条内，独立脚本） | F0 冻结候选；P3 再逐条注册；不得直接生成 canonical gate id，不得把族当 gate。 |
| **GATES.json / SELF_AUDIT.json 的结果**：`app/results/GATES.json`、`app/results/SELF_AUDIT.json` | producer self-report 的 observation report；内含 verdict / summary / head 是自报，不是 was；head 自称 a119…；本次读取仍 38 PASS / 2 FAIL、covered 15 / open 3 | 可选：把确切字节冻结为 `evidence.recorded`（about 其文件字节或经版本化适配器映射的旧 commit，附 native_refs）；若要用于裁决，须有钉住的 gate 定义 + 同 subject + evidence_set 并获授权回溯（默认不允许）。derive 只读 ledger，不读这些文件 | F0 只读 claim；保留原件，不改、不刷新以迎合；不自动入账；不得用于当前 subject 的决定。 |
| **verify**：`verify.sh`（v2.35，check1–57）与 `protocol/verification_report.json` | Gate 定义候选（suite: verify，checkNN）+ 生产者自报样本报告；summary 28 pass / 2 fail / 2 warn；report_items 32 ≠ expected_checks 57；built_for_date 2026-12-15，无 head | 报告字节可冻结为 evidence（只 about 其字节）；Gate 须 suite owner 逐项定义（report item id 如 purity 不 1:1 映射 checkNN）；以后要新 run + adjudication | F0 claim；不得当 57 条全量、不得与 QA 比、不得当当前 PASS / FAIL；不改报告。 |
| **conformance**：`protocol/conformance_report.json` | 报告的观察值（verdict non-conformant、26 / 27、root ec8da8f5…）；定义面未核实；另一 suite，与 verify / QA 不可互换 | 字节可冻结为 evidence；只有 owner 定义 conformance 的 gate / evaluator / evidence_policy 后才能裁决；之前保持 claim | F0 claim；不得当当前 was；不得并进「总健康 / 全绿」。 |
| **risk / 旧账本**：`results/app/WINDOWS_IADE_AUDIT-2026-12-21/risk.json`（head 2fb5814…，36 = 19 fixed / 14 accepted / 3 open）；`DEBT_LEDGER-2026-12-21.md`、`REMEDIATION-2026-12-21.md`、`REMEDIATION-STATUS.md` | 治理处置 claim / 治理账（fixed / accepted / open 是治理轴）；accepted 不是豁免，fixed 不是 PASS；`--check ok` 只证形状 / 证据字段；`fixed` 是待证据支持的声明；多段追加须按时间读 | 不是六类；保留为原生治理账，可被 evidence / native_refs 引用；release 只按 policy 明示、具名、有证据的豁免规则（FAIL 仍保留）；不产生 was | F0；不吸收进 ledger、不改；不得拿 accepted 盖 gate fail / 当 eligibility。 |
| **文档数字**：`README.md`、`app/windows/README.md`、`docs/meta/VERSION-MATRIX.md`、`CHANGELOG.md`、蓝图里的度量；`scripts/windows_docs_stats.py`、ratchet baseline；版本面 `pyproject.toml` / `app/version.properties` / `protocol/mcp_package.json` 等 | display / 投影 / 历史叙述；有的由生成器从 baseline / 代码派生；数字带日期 / 口径，不能证明当前 was；多个版本轴不能相加成一个版本 | 不是六类；只作派生投影（带 generator + 输入 digest）或冻结为 evidence；要改数字只走原生生成器 / 真实流程；版本面不推出 Release | F0 / F2 只读 claim；不在迁移里手改或追平旧数。 |
| **registry**：`02_联动注册表.md`（自述 truth_source）+ `desktop/src/core/registry.json`（`truth_source=02_联动注册表.md`，自述投影）；`capability-*.json`、`protocol/event_registry.json`、`protocol/mcp_package.json` 等各有独立投影 | 在册装配的登记投影，不是 canonical Unit；原生定义在 `04_模块库` 的 machine_contract、`03_管线库` 的 Pipeline、`05_资产库` 与 `protocol/asset_keys.json`、`community/*/protocol.yaml`；02 自述唯一登记真相，registry 只是投影；`machine_contract.conformance` L0–L3 是信任档不是生命周期 / 判定 | → Unit 只从原生定义 + 版本化抽取口径得 `content_digest`（id `unit:<kind>:<native_id>`，kind∈{module,pipeline,asset,package}）；registration / mount 只作派生关系查询；lifecycle 只有 module 有状态位，其余 kind 报 unknown；资产子条目首版不单列 | F0 只读投影；P3 可做只读 Unit 索引，但 registry 继续自身原生登记用途；不得把 registry 条目 / 挂载 active 当 canonical Unit 或 PASS。 |
| **质量 baseline**：`results/app/WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json` | 棘轮基线快照（native 阈值治理）；不是 was；`--check ok` 只证数字不高于基线，不是 freshness 或质量通过；本次读取 head 86d6532… 等 | 不是六类；不进 ledger 作决定；可选冻结为 evidence；永远不因迁移改数字 / 阈值 | 保留原样；原生 ratchet 只在真实改进后 `--write`；不得调宽 / 造假绿。 |

### 4.2 其余相邻旧源（同样处理，不在上面的主角清单）

| 旧源 | 定性 / 目标 | 处置 |
|---|---|---|
| `audit/`（rules 166 条，0.3.6 冻结范围；report 100.0、证据 d40368cb5、32 条 not-run） | 历史审计快照 / evidence；不是当前 IADE 的 was；规则是历史 suite 定义候选，不可当当前 gate | F2 历史档案；只读；不改不重算旧分 |
| `nf-ai-ledger/1`、`nf-job-ledger/1`、`protocol/RECEIPTS.json`（66 条）、`transparency_log.py` 链 | 相邻的 append-only 先例 / 原生证据；schema 与公式不是 `nf-evidence-ledger/1`；回执 / 批准是 Evidence 原生形状，不是第七类 | 不迁移、不改写、不冒充新账本；需要时只作 native_refs / 冻结其字节 |
| `nf-evidence/1`、`nf-iade-receipt/1`（r_*）、`nf-build-receipt/1`（brc_*）、`nf-approval/1` 等 | Evidence 原生 payload；无统一顶层 id；`validation` / `signature` 是自报 / 仅证完整性 | 只可经 envelope + exact bytes 登记为 evidence；不因签名就 pass |
| `nf-run/1`（`run_id=plan_digest[:16]`、可回滚检查点）、`nf-job/1`、`nf-ai-run/1`、`nf-local-run/1` | 原生运行态 / 原生记录；不是 canonical Run；`run_id` 同计划重跑会撞，`accepted` 是产出校验不是 Run 终态 | 只作 native_refs；canonical Run 必须新 attempt；不得从报告反推 run |
| `protocol/production/contract.schema.json`（`nf-contract/1`，实例仅在夹具）、`protocol/contract_lifecycle.json`、`protocol/schema/contract.schema.json`（machine_contract）等 | 唯一有自洽形状的 Contract 类型，但无真实实例；Q-01（draft acceptance 必填 vs lifecycle）、Q-02 未决；machine_contract 与 `*_contracts.json` / `release.schema.json`（其实是政策）同名不同物 | Contract 只能由 issuer / 治理按 nf-contract/1 新写；首 slice 不依赖；不把 machine_contract 当 Contract |
| RC_MANIFEST-2026-12-07.json、RELEASE_ARTIFACTS-2026-12-21.json、RELEASE_GATE-2026-12-07.json、`protocol/release_policy.json`、`nf-change-set.release` | 候选 manifest / 文件清单 / 一次 gate 观察 / policy（should）；都不是 canonical Release；scope 词表缺失；`nf-change-set` 的 release_id 是外来字符串 | 不生成 Release；只有具名 release owner 按已定 scope / policy 追加 `release.decided`；首 slice 仅在 owner / policy 存在时可选 withheld |
| `nf-object-type/1`、`nf-object-instance/1`、`nf-object-address/1`、`nf://` URI、`nf-dataset-contract/1`、`nf-slot-task/1`、`nf-point-unit/1` 等 | 另一套用户对象 / 地址子模型 / 域级同名不同物；和六类 id 不通用 | 不直接当 canonical id；crosswalk 另行裁决 [? Q-08] |
| `app/gates/gates.json` 中 QA0..QA8 的 40 条 check、`protocol/assertions.json` 79 条 assertion、`audit/rules.json` 166 条 | 不同 suite 的 gate 定义候选；不是同义；assertion 可作候选稳定词表 | 逐 suite 由 owner 定 id / version / definition_digest；不跨 suite 借用 |

### 4.3 六类对象与 ledger 的允许写入来源

| canonical | 未来实例的唯一来源 | 首 slice 是否涉及 | 旧源禁止的进入方式 |
|---|---|---|---|
| **unit** | kind owner 的原生定义（04 / 03 / 05 / community）经版本化抽取成信封（id、authority_ref、content_digest、可选 native_version、lifecycle）；owner 写 | 否（P3） | registry / capability-* 投影不能直接当 Unit；machine_contract.conformance 不是 lifecycle / verdict。 |
| **contract** | issuer 的真实 `nf-contract/1` 实例（owner + 治理批准）；现无真实实例 [?] | 否（首 slice 的约束只作 gate 语义 / should 描述） | machine_contract、`*_contracts.json`、release policy schema 都不是 Contract。 |
| **gate** | suite owner 对现行定义逐条命名 / 版本 / 摘要化（definition_digest 覆盖 rules、evaluator、verdict map、evidence_policy、applicable subject） | 是：一条 slice-local gate `gate:windows-iade:g06-freshness@1`（ON-06 选定；全局命名仍待 owner） | 族 QA0–QA8、verify_version、蓝图工单 G-06、人工闸 step、`nf-human-gate/1` 都不是 Gate；定义体不得含 verdict。 |
| **run** | executor 新 mint attempt_id 的一次真实尝试，终态一次写入、不可变 | 是：新执行器 / 封装实际触发一次 `--check --json` | 旧 `nf-run/1` 检查点、job / ai-run / local-run 原生记录、旧 stdout / 日志都不能反推 canonical Run（ON-02 R6）。 |
| **evidence** | producer 对确切存储字节算 raw SHA-256：`ev:sha256:<64hex>`；about 至少一个 typed SubjectRef；append-only | 是：ON-06 `nf-on06-g06-case/1` case bundle 原始字节（inputs + stdout/stderr b64 + exit） | 旧报告可冻结为 evidence（只证字节），但不自动成为 was；evidence 本体无 PASS / valid 状态。 |
| **adjudication**（Evidence 子型，不是第七类） | registered auditor 按钉住的 D + S + E 复算，写 `adjudication.recorded`；outcome ∈ {pass,fail,warn,error} | 是：freshness 当前预期 outcome=fail | 旧 GATES / verify / conformance 的 summary / verdict 都不是 adjudication；不能把旧行升级成 was。 |
| **release** | 具名发布责任人按已定 policy 追加 `release.decided`（released / withheld） | 可选：若已具名 owner + policy，则 withheld；否则无 Release（不生成） | RELEASE_GATE 的 ok、RC_MANIFEST、`nf-change-set` 的 release_id、版本号都不是 Release；自动化不能自宣 released。 |
| **ledger** `nf-evidence-ledger/1` [P] | 唯一 ingress / sequencer 机械写入：evidence.recorded、run.closed、adjudication.recorded、adjudication.revoked、evidence.withdrawn、release.decided、release.revoked；seq / prev / entry_digest / checkpoint | 是：启用（genesis）+ 3 类记录（可选 4 类） | `nf-ai-ledger/1`、job-ledger、风险台账都不是本账本；不迁移旧条目；状态不是事件（不写 state.set / gate.passed 之类）。 |

### 4.4 关键判断（为什么「自动升格」不成立）

- **was 的成立条件一条都不能少**（ON-03 §6 / §7.3，ON-04 §6.2）：(1) active 的 gate 定义 + 完整 definition_digest；(2) typed subject 与查询主体相等（kind + digest）；(3) 按 evidence_policy 唯一选出的 evidence_set，其字节可读且 raw SHA-256 相符、about 含该 subject；(4) 记录 outcome 与独立复算一致；(5) 授权 auditor 具名。现有 GATES / SELF_AUDIT / verify / conformance / audit 报告都没有 (1)(4)(5)，多数没有 (2)(3) 所需的 typed 绑定。把它们标 was 等于跳过整个裁决层。
- **旧 claim 不是假**：它们是真实的旧字节 / 旧结论，只是主体、口径、证据完备性不同、未按新定义裁决。保留它们作历史可查；在 legacy-claim/1 视图中 `canonical_state` 通常为 UNKNOWN（无 canonical 裁决），`subject_relation` 另标 matches / differs / unknown，二者不合并成第 8 个 canonical 状态。
- **冻结为 evidence 不等于升格为 was**：把 GATES.json 字节登记为 evidence 只回答「当时有这些字节、关于文件 / 旧 commit」；要与 gate 结论关联，仍须完整 D / S / E 与复算。默认不允许拿旧报告做回溯裁决；若 owner 日后开例，建的也是**新的** adjudication 记录（旧字节不变），不是把旧字段改名。
- **只有少数旧源能成为定义或新记录**：原生模块 / 管线 / 资产 / 包定义可以成为 unit（P3）；suite 定义可以成为 gate（P3，逐条）；其余都是 claim / 投影 / 政策 / 协调 / 治理账。**不追求「每样旧数据都有六类归属」**；没有就是没有，UNKNOWN 是诚实答案。

## 5. 冻结、弃用与只读策略

### 5.1 三级冻结

| 级别 | 何时 | 做什么 | 不做什么 |
|---|---|---|---|
| **F0 语义冻结** | 从接受本报告 / P0 起立即（无需代码改动） | 所有旧状态只作为 legacy claim 只读显示；不能作为 canonical was、new eligibility 或新门禁判定；统一带 legacy-claim/1 的 claim 类型、来源与原始主体 | 不需要让现有原生工具停摆；原生 CI / verify / gates 仍按它自己的旧机制运行，但不得被称作 canonical was；不改旧文件。 |
| **F1 停用为决定输入** | 某 slice 的 P2 cutover 时 | 该 slice 的旧输出（如 GATES / SELF_AUDIT 的 freshness 头 / head 一致性）不再进入任何决定；可继续由原生生成器产出供人查看，但标明 legacy claim；停用所有并行的旧 freshness 判定 | 不是必须立刻停写文件；不是删除；不是改生成器；不是把旧结果改成 FAIL / UNKNOWN。 |
| **F2 权威退役 / 归档** | 该 slice 完成 / P4 | 旧权威归档只读；消费者只读 canonical；旧文件字节保留、可追溯；文档 / 显示入口标明 legacy claim；失去「当前判定」身份 | 不删除历史；不清理旧报告；不把旧文件改成新 schema；不让旧 claim 复活。 |

要点：**冻结的是「权威 / 语义」，不是文件的生命。** GATES / SELF_AUDIT 仍可由 `run_gates.py` 正常生成，只是不再作为 canonical 判定输入；registry 继续原生登记用途（只是不做 canonical Unit）；risk 继续治理账；baseline 继续棘轮。每个切片都要在迁移矩阵中写明 F0 / F1 / F2 状态与日期。

### 5.2 各源弃用去向（摘要）

| 源 | 去向 |
|---|---|
| 三份蓝图、核验清单、Timeline / tasks、文档数字（含旧数字） | 永久非 canonical（F2 只读叙述 / 协调 claim）；不得删除；只读引用须带 legacy 标签；不进入 ledger。 |
| GATES / SELF_AUDIT 的 current-head / freshness 主张 | 首个 slice 在 P2 被 canonical freshness 取代（F1 → F2）；其它条目在各自 slice 前仍 F0 claim。文件本身继续原生生成 / 保留。 |
| GATES 的 40 条 check 定义、verify 的 57 checks、conformance、assertions | 仍为原生定义 / 报告；逐条由 suite owner 版本化后才成 Gate；未注册前是 definition_candidate，不是 canonical gate。 |
| registry / 02 登记 | 保持原生登记投影用途；不作为 canonical Unit；P3 只读 Unit 索引只从原生定义抽取。 |
| risk / DEBT_LEDGER / REMEDIATION（旧账本） | 保持原生治理账（非六类）；不吸收进 ledger；accepted 不豁免；fixed 不是 was。 |
| baseline / 其它质量数字 | 保持原生棘轮；不因迁移改数字；不改 baseline 假绿。 |
| audit / receipts / ai-ledger / job-ledger | 保持各自原生历史 / 证据；不迁移为 `nf-evidence-ledger/1`。 |
| release manifests / RC / RELEASE_GATE | 保持候选 / 观察；没有具名 release owner 前不生成 canonical Release。 |

### 5.3 冻结清单（archive manifest）的提案形状 [P]

每条（只作展示 / 派生，不是权威）：

    legacy_id, source{path, pointer}, source_schema, captured_at,
    raw_sha256(实际存储文件字节), byte_length,
    legacy_head / legacy_date（如有）, raw_value / raw_claim,
    claim_type, producer_reported=true,
    canonical_state: "UNKNOWN" | 引用已有 canonical 查询（分开显示）,
    subject_relation: "matches | differs | unknown",
    disposition: "F0_claim | F1_not_decision_input | F2_archived_readonly | permanently_noncanonical",
    owner

- 摘要用**实际字节 raw SHA-256**；不是重新排版的 canonical JSON，不改原件。旧文件被并行会话修改了就按新快照另记一条，不覆盖旧条。可另存只读副本并记 ev id（可选）。
- manifest 的作用是冻结「当时看到什么」，不是新真源；任何人都不能拿它去替换 ledger 状态。
- 至少覆盖 §4 列出的所有源；**含旧 body 的 text 指针与原始主体**；对没有对象 / schema 的 Timeline 记 unknown 而不是省略。

### 5.4 不回滚、保历史的操作规则

1. **旧字节不删不改**；想纠正就追加：新版本、新定义、新 attempt、新证据、`adjudication.revoked` / `evidence.withdrawn` / `release.revoked`，旧记录保持可读。
2. **不退回 legacy 权威**：一旦某消费者已切到 canonical，即使发现新链路 bug 也不回退到旧 claim 作决定；先阻断（UNKNOWN / CONFLICT），修好后追加新记录 / 新版本。迁移停滞也停在 F0 claim 阶段；要放行只能走新的 ledger 记录，不能复活旧状态。
3. **不回滚历史**：不以 git reset / checkout / 删除记录的方式清掉迁移产物或旧失败；修订只向前追加。若 ledger 损坏，按 ON-04 fail-closed，去查根因，不静默截断重写。
4. **不重标旧结论**：旧 claim 永远保留它的旧主体与旧口径；新谓词版本下的新裁决是新记录，不改变旧记录 meaning。
5. **不同数据类型用各自轴**：治理处置（risk）、协调（Timeline）、质量棘轮（baseline）、登记（registry）继续留在各自轴，不被拿来当 was / 豁免 / PASS。

### 5.5 不造假绿：红线表

| 禁止动作 | 为什么不行 | 正确做法 |
|---|---|---|
| 手改 GATES.json / SELF_AUDIT.json 的 head 或 status，或删行 | 伪造报告 / 改证据字节；同 id 异字节是完整性失败 | 新的真实 run → 新证据 → 新裁决；旧文件保留 |
| 只跑 `run_gates.py` 刷新 head 后声称质量已修 | 刷新只表示一次新运行；结果可能仍红；freshness PASS 也不等于 QA 全通过 | 接受新主体的真实结果；该红就红；另开修复任务 |
| 改 baseline 数字 / 阈值 / ratchet 口径 / tests 使 --check 过 | 违反 A7；旧谓词被偷换；历史不可比 | 只在真实改进后经原生 ratchet 流程 `--write`；口径变＝新 gate 版本 / 新 digest |
| 旧口径与新口径的直接比较（如 async_void 44→0） | 口径改成了白名单（本次核对 ratchet 脚本 `_count_async_void_non_event` 只计非事件签名 async void；核验清单早已指出） | 当两个不同谓词 / 两个 gate 版本；各自带原定义摘要与时间；旧观察不改名 |
| 用 risk accepted / Timeline done / 旧 audit 100 / 旧蓝图 implemented 豁免 gate fail | 这些是治理 / 协调 / 历史 claim，不是 was，也不自动是 policy 豁免 | 只有 policy 明示、具名、有证据的豁免规则可放行；FAIL 裁决仍保留 |
| 把旧 GATES 的 38 PASS 拿来抵销 freshness FAIL | 不同 subject、不同谓词、无裁决；不能投票 / 平均 / OR | canonical 当前主体 FAIL 阻断；旧绿只读显示并标 relation |
| 删测试 / 改测试期望来绿 | 测试清单与结果都是证据，不可为迁移改 | 修复真实缺陷；新增测试走正常流程；不改旧证据 |
| 迁移完成标准写成「GATES 全绿」 | 把迁移（权威切换）与产品质量混淆 | 按 §9 DoD；产品质量 gate 各自独立，可能仍是 FAIL |

## 6. 双真源窗口（Dual-Source Window）

### 6.1 定义与边界

- 一个 slice 的窗口**开始**于「该 slice 的 canonical 状态第一次被某个消费方用于决定」；在此之前是 shadow（P1：状态可算、可选择，但没有消费者依赖它，故还不算窗口）。
- 窗口**结束**于该 slice 的 cutover manifest 上所有消费者都只读 canonical，并经审计证明。
- 切换中的消费者各自只有一个模式：`native_legacy` 或 `canonical`；不能同时。清单外消费者尚未切，不算已切；其仍按原生旧机制工作，但不得被列为 canonical，也不得被当作本 slice 已完成。
- 过渡期是**有界、有清单、具名、可审计**的；不是「永远两套并存、哪边绿用哪边」。

### 6.2 规则 D1–D10

| # | 规则 |
|---|---|
| D1 | 每个消费者只选一个决定源；一旦切到 canonical，不再回切 legacy。 |
| D2 | **无 fallback**：canonical 账本缺失 / 校验失败 / 无裁决 / UNKNOWN / CONFLICT / STALE → 该决定阻断或 withheld、fail-closed；不得回退 legacy claim 当通过依据。 |
| D3 | **不合并**：不得 OR / max / 取最新时间戳 / 平均 legacy 与 canonical；两种模态并列显示，不共同决定。 |
| D4 | legacy claim 显示必须带：来源 path + pointer、原值、claim_type、legacy_head / 日期、producer_reported=true、read_only=true、subject_relation=matches / differs / unknown、canonical_state 另列（常为 UNKNOWN 或引用 canonical 查询）。不许出现一个混合的绿 / 总分。 |
| D5 | canonical 是（已切）决定的唯一依据；它不删除 legacy 的 claim 身份。二者不一致记为 legacy claim finding（显示 / 报告层），不是 ledger 的 CONFLICT；只有 canonical 输入互相冲突才是 CONFLICT。 |
| D6 | 每个 canonical 结果必须带 basis：gate_ref（id, version, definition_digest）、typed subject、ledger_id、seq、ledger_digest、evidence_set_digest、adjudication_ids、reason_code。没有 basis 的「状态」不许当 canonical 结果。 |
| D7 | subject 在查询时按定义的捕获口径重算；旧主体裁决只有在其本身仍有效、可准入且同一 D 下存在时，对当前主体查询才给 STALE；否则 UNKNOWN。新主体需新 run / 新裁决。legacy 的 head 差异只作 display relation。 |
| D8 | 窗口有具名开始与结束记录（cutover 完成证据）。至多一个活动窗口；上一片未关不开下一片。窗口拖长期间继续阻断，不回滚。 |
| D9 | 窗口期内不得新产「decision-grade」的 legacy 状态：旧生成器可继续为显示 / 兼容输出，但必须标明 legacy claim；不能新增字段 / 新脚本绕开 ledger 写权威状态。 |
| D10 | 迁移期不改任何 gate 语义；若要改定义 / 阈值 / 口径，那是新 gate 版本 + 新 digest 的另案（新观察 / 新裁决），不借窗口 / cutover 生效，不影响旧记录。 |

### 6.3 冲突处理矩阵

| 情形 | legacy claim | canonical（某切片） | 决定用谁 / 处理 |
|---|---|---|---|
| 旧绿 vs canonical FAIL（常见：旧 head 旧绿，新主体 freshness FAIL） | PASS（旧） | FAIL | canonical FAIL 阻断；旧 PASS 只读显示；不得用旧绿翻盘或抵销。 |
| 旧 PASS，canonical UNKNOWN（未建账 / 无裁决 / 证据不可用） | PASS | UNKNOWN | 阻断；不把 claim 当 fallback；等授权 / 新执行。 |
| 旧 PASS，canonical PASS（新主体新裁决） | PASS | PASS | 以 canonical 为准；不重复计票；legacy 仍只是 claim。 |
| 旧 FAIL，canonical PASS（新主体、真实新 run + 新裁决） | FAIL（旧） | PASS | canonical PASS 生效；旧 FAIL 留作旧主体历史；要可复核证明是新证据 / 新主体，不是改旧。 |
| 旧 FAIL，canonical UNKNOWN | FAIL | UNKNOWN | 阻断；旧红也不是 was；缺证据既不等于 pass 也不等于 fail。 |
| ledger 不可用 / 校验失败 / 多 active / 证据哈希不符 | 任意 | CONFLICT 或 UNKNOWN | 阻断，不回退 legacy；修实现 / 数据后追加新记录。 |
| 两个旧源数字矛盾（如蓝图 v3 44 vs baseline 0） | 各是 claim | — | 不投票；各自带口径与日期显示；不进 ledger；按原生生成器 / 新测量另说。 |

### 6.4 窗口关闭判据

1. cutover manifest 上每个消费者都切成 canonical-only，且用测试 / CI / 代码检索证明没有 in-scope 路径读 legacy 作决定；
2. canonical 结果带 basis，故障时 fail-closed，不 fallback；
3. 旧输出已按 F1 降级为 legacy claim（可继续生成 / 显示，但不再供决定）；
4. 具名 owner 记录窗口关闭（时间、subject / ledger seq / checkpoint、证据）；关闭后没有「同一决定再看旧字段」的路径；
5. 上一片关闭后才允许开下一片。

## 7. 分阶段迁移路线（P0–P4）

| 阶段 | 目标 | ledger / canonical 状态 | 旧源状态 | 退出里程碑 |
|---|---|---|---|---|
| **P0** 冻结与清点 | 语义冻结（F0）、清单、claim 视图、决策登记 | 无 ledger 条目；canonical 全 UNKNOWN | 全部 claim，只读 | 清单 + 决策登记 + owner 签收；无一条显示成 was |
| **P1** G-06 建账、首裁（shadow） | 首次启用新账本；freshness 一条 gate 完整链；状态可复算但消费者未切 | 新 ledger genesis → evidence.recorded → run.closed → adjudication.recorded（可选 release withheld）；derive 出 FAIL / 合法 UNKNOWN | F0 claim；与 canonical 并列显示 | 前缀校验 / 证据哈希 / 裁决复算一致；shadow 被 owner 接受；anchor 已记录 |
| **P2** G-06 cutover | 消费者切换、关闭双真源窗口、旧 freshness 权威退役 | canonical 为 freshness 唯一决定源 | freshness 旧主张 F1 → F2；其它仍 F0 | 清单内消费者 canonical-only；窗口关闭记录；无 fallback |
| **P3** 逐类扩容（一次一片） | 其余 gate / verify / conformance / unit / 合同 / release 按同一模式逐片接 | 每片新增：定义 → run → evidence → adjudication → 消费者 | 已切片 F1 / F2；未切片 F0 claim | 每片各自 P1 + P2 式退出；无半切换；上一片关窗才开下一片 |
| **P4** 旧权威退役与完成审计 | 归档只读、最终矩阵、完成审计与签收 | 声明 scope 内全 canonical | 声明 scope 内 F2；scope 外明确 claim / 未开始 | §9 DoD 全部满足；具名签收；残余风险列明 |

### P0 — 冻结与清点（Legacy inventory；F0 语义冻结）

**前提**

- lead / owner 接受 §0 的两条硬规则与 §1 公理；指定迁移 owner（具名角色即可）与决策登记方式；
- 选一个工作区相对静止的时点做只读快照：记录 captured_at、HEAD、各文件实际字节 SHA-256。当前实测并行会话已改动 GATES / SELF_AUDIT，baseline 也在变，所以清点必须带捕获时间并接受漂移；
- 不需要新 schema 或代码；不改任何原件；如需要副本，只新增文件。

**交付**

- **L0 旧源清点表**：每条含 source path + pointer + schema、captured_at、raw SHA-256、legacy_head / date（如有）、claim_type、目标处置、归属 owner。须覆盖：三份蓝图 + 核验清单；Timeline / tasks 引用（仅消息级，标 unknown）；GATES / SELF_AUDIT / gates.json / dimensions.json；verify.sh + verification_report；conformance_report；risk / DEBT_LEDGER / REMEDIATION；文档数字（README、app/windows README、VERSION-MATRIX、CHANGELOG、蓝图数字等）；registry / 02 / capability 等投影；质量 baseline；audit；receipts / ai-ledger / job-ledger；release manifests；nf-object-address 等。
- **L1 冻结清单 / archive manifest**：§5.3 形状；raw sha256 按实际字节；不改原件；可另存只读副本并记 ev id；manifest 自身不是权威。
- **L2 legacy-claim/1 只读视图**（按 ON-04 §9）：至少覆盖 GATES / SELF_AUDIT 每行、verify items、conformance verdict、risk items、蓝图 checklist 状态、Timeline tasks、registry 状态、文档数字。字段：legacy_id、source、raw_claim、claim_type、producer_reported=true、read_only=true、legacy_head / date、subject_relation、canonical_state=UNKNOWN。
- **L3 决策登记（待 owner）**：D-01 ledger 作用域 / id；D-02 schema / 域标签是否冻结；D-03 首 slice SubjectRef 粒度与 worktree 捕获；D-04 gate 名 / 版本 / definition_digest / evidence_policy；D-05 writer / auditor / release owner 的授权与分离；D-06 checkpoint 锚定；D-07 legacy 回溯默认否；D-08 首 slice 消费者清单。每条记 owner、决定、日期、依据。
- **L4 G-06 slice 范围声明**：引用 ON-01 §4 与现有脚本；只有一条 gate；不改判据、不改 GATES、不刷新（本阶段只声明）。

**退出标准**

- §4 每个源都有 claim_type + disposition + owner；legacy 视图里没有任何一条显示为 canonical was / PASS / FAIL；canonical_state 一律 UNKNOWN 或「未入账」；
- 清点文件的摘要可复算，且本阶段未修改任何被清点文件（迁移自身零改动；并行会话的改动要记明非本任务、按新快照另记）；
- 决策登记中 D-01 / D-03 / D-04 / D-05 / D-06 已有 owner 答复或明确标为阻塞（阻塞不阻止 P0 完成，但阻止 P1 写入）；
- 迁移 owner / owner 签收 P0 清单与 G-06 slice 范围。

**风险**

- **并行会话改写 old state**：本快照已有 M GATES / SELF_AUDIT，baseline head 86d6532… 与 GATES head a119… 不同；如果追「最新」会永远漂。缓解：固定 captured_at + sha256、只记快照、不改原件；每个快照只是 claim。
- **把清点 / 冻结清单做成新真源**：清单只能派生显示，不能替代 ledger 或 GATES；发现有人在清单上手改「当前状态」→ 立刻按越权处理。
- **Timeline 不可核**：无 schema / 导出；只能记 coordination_claim / unknown，不得编造字段或当证据。
- **借「以后要迁移」提前改旧文件 / 补 digest / 改 schema**：违反 F0 与 A7；不允许。
- **误以为 F0 要求现有 CI 停摆**：不需要；原生工具照常工作（它自己是原生机制），只是其输出不是 canonical was，也不能用于新 slice 的决定；别把「原有绿」当 canonical 绿。
- **双真源窗口尚未开始**：P0 无 canonical ledger 状态，不存在两个决定源并行的窗口；全部旧源仍仅 claim。若有人把清点清单 / legacy 视图当作第二个决定源 → 越权，按 F0 处理。

### P1 — G-06 freshness slice：建账与首个裁决（shadow，不切消费者）

**前提**

- P0 退出；owner 已就以下的至少这些做出答复（或明确接受本报告 [P] 首版建议为实施选择，写进决策登记）：ledger_id / 权威域（建议首版一权威域一条账本；跨账本 UNKNOWN）；`nf-evidence-ledger/1` schema 名、域分隔公式、canonical JSON 冻结 + golden 向量；ON-04 §6.4 的六条收紧；writer / registered auditor / ingress 的授权与（如可）主体分离；checkpoint 外部锚定方式；
- SubjectRef：按 ON-06 §2.1 选定 slice-local typed `g06-freshness-input/1`：manifest 仅含完整 HEAD（oid）+ 实际被脚本读取的三份输入（`app/gates/gates.json`、`app/results/GATES.json`、`app/results/SELF_AUDIT.json`）原始字节的 sha256，按 path 升序；digest 按 ON-05 的 H 域分隔规则计算。它不谎称覆盖通用 git-worktree（ON-05 的 `git-worktree/1` 捕获仍未实现 [?]），也不只用 HEAD；通用 SubjectRef 由 owner 之后裁；
- Gate 定义：suite owner 从既有 `windows_gates_freshness.py` 建立起一条 gate 定义（采用 ON-06 选定的 slice-local `gate:windows-iade:g06-freshness`，version 1，suite windows-iade；不把 blueprints G-06 工单当 gate）。body 含：规则 / 阈值 = 脚本 `evaluate()` 的**全部既有检查项**（schema 标识、GATES.head / SELF_AUDIT.head / git HEAD 三头一致、GATES 与 SELF_AUDIT 的 self_audit / dimensions / open_items 同源、GATES.gates 由 results 重算一致、QA0–QA8 齐全不缺失、open_items 有 owner；不是只比三个 head——ON-01 §4 的概括较窄，以脚本为准）；evaluator = 脚本 + 内容摘要 + 调用 argv；verdict 映射（ON-06 §3.2：exit 0 且 ok=true→pass；exit 1 且 ok=false→fail；exit 2→error；JSON 损坏 / exit 与 ok 矛盾等不能由审计改判，读侧 UNKNOWN / CONFLICT；无 warn 映射）；applicable subject kind = g06-freshness-input/1；evidence_policy = g06-case-v1（同一 (D,S) 只有唯一一份 case bundle；多于一份→CONFLICT 不取最新；没有→UNKNOWN）；lifecycle slice-active；definition_digest = H("nf-gate/1:definition", canon(body)) [P]、version 整数 [P]；evaluator 须 pin 脚本 raw_sha256 与 argv。不得为 slice 改脚本 / 规则；
- 新账本实现（未来新增）：须支持 seq / prev / entry_digest / GENESIS / idempotency_key+intent / 前缀校验 / checkpoint；这是新物，不替换旧文件。

**交付**

- **E0 启用记录**：owner 具名签发的启用决定（governance evidence），含 ledger_id、权威域、首版配置摘要、角色与授权、anchoring 方式；在此之前无 canonical 条目。这一刻标记「新账本首次启用」；此前 legacy 仅 claim，之后 legacy 仍 claim。
- **G1 Gate 定义（定义层，不是结果）**：`gate:windows-iade:g06-freshness`，version 1 + 完整 definition_digest（ON-06 slice-local）；body 冻结成 evidence 字节（含 evaluator digest、evidence_policy 等）。ON-06 尚未创建 D_body 的物理定义，故不得伪造其 definition_digest。
- **R1 新 attempt**：在钉住的 S 上显式执行 `python scripts/windows_gates_freshness.py --check --json`（不要用仅供 self-test 的 `--head` 覆盖；脚本 raw_sha256 必须等于 D 的 evaluator pin）、记录 argv / cwd / executor {name, version, digest} / started_at / ended_at / exit 1 / termination=completed（exit≠0 仍是完成的尝试，≠ gate FAIL；gate verdict 由 adjudication 裁）。attempt_id 新生成、永不复用；ON-06 形态 `run:on06-run:<attempt_id>`；不得用旧 stdout / 日志反推或补写这次 run。
- **E1 原始 Evidence**：按 ON-06 §4.2 冻结一份 case bundle（schema=nf-on06-g06-case/1：gate_ref、subject、inputs 三文件原始 bytes 的 base64、evaluator raw_sha256、observed stdout/stderr b64 + exit_code）的**确切存储字节**算 raw SHA-256 → `ev:sha256:<hex>`（不是拼输入摘要、也不是再 H）；about=[S]（typed SubjectRef）；run_id=R1；producer、captured_at、byte_length、media_type、native_refs；写入 `evidence.recorded`（幂等 key=evidence:ev:…）。bundle 不含 attempt_id / 时间戳 / 临时路径。
- **A1 审计裁决**：registered auditor 做准入：证据 id 解析、raw SHA-256 相符、about 含 S、evidence_set 有序去重并算 digest、procedure 与 gate 定义 D 一致、adjudicator 授权、重算 `evaluate()` 结果与记录一致（ON-06 §4.3：由另一被授权 auditor 重放，不能由 runner 自裁）。然后 `adjudication.recorded`：adjudication_id / digest、gate_ref{id,version,definition_digest}、subject=S、evidence_set=[E1]、evidence_set_digest、procedure / evaluator、outcome=fail（native_verdict 保留脚本原词 ok=false / exit 1 等）、adjudicator、observed_at、derivation。若任一前提不满足 → 不写 adjudication，派生为合法 UNKNOWN / CONFLICT（带 reason），绝不写 pass。
- **V1 派生视图**：`derive(G, current S, L)` 返回 state=FAIL（或合法 UNKNOWN / CONFLICT + reason）、gate_ref、subject、basis {`ledger_id, seq, ledger_digest`}、evidence_set_digest、adjudication_ids。完成合法裁决后当前快照预期 FAIL；尚未裁决或前提不全则 UNKNOWN(NO_ADJUDICATION) —— 不是 FAIL、不是 PASS。绝不会因为旧 GATES 的 38 PASS 而 PASS。
- **V2 可选 Release 决定**：仅当存在具名 release owner 且 policy 已定 scope / eligibility 时，追加 ON-06 的演练决定 `release:on06-g06-rehearsal:1`，`decision=withheld`（引用 A1 与同 subject 证据、policy_ref、reason=freshness FAIL）；否则没有 Release（unknown，不可放行）。自动化 / auditor 不能自宣 released；该演练决定不得被产品发布消费。
- **X0 旧源未动**：GATES / SELF_AUDIT / verify / conformance / risk / 蓝图 / baseline 内容与 P0 快照一致（并行会话改动另记）；旧 claim 视图仍只读；旧 GATES 的 38 PASS / 2 FAIL 只能并列显示，不能抵销 / 替代 A1。

**退出标准**

- 账本前缀全部校验通过（seq 1..N、prev、entry_digest、GENESIS、ledger_digest；幂等重试 already=true、不新增 seq）；
- 证据字节可读且 raw SHA-256 与 ev id 一致、about 含 S；裁决可由独立复核按 gate 定义 D 重算得到同一 outcome；不一致 → CONFLICT，不是 pass；
- shadow 派生返回确定结果（本快照预期 FAIL；前提不全则 UNKNOWN）并带 basis；无消费者依赖此状态做决定；
- 旧文件字节相对 P0 快照未改（并行改动已记录）；G-06 legacy claim 与 canonical 并列显示，relation=differs_from_current_head；
- checkpoint 已按 owner 选定方式锚定并记录证据；owner 审阅接受进入 P2；
- 「首次启用」已完成：E0 + 首条合法前缀 + checkpoint。此后 canonical 只由 ledger 派生；legacy 仍然只是 claim。

**风险**

- **定义面不齐**（stable_name / version / definition_digest / evidence_policy 未定）→ Gate 无法注册；正确结果是 UNKNOWN / 不写；不能先写 adjudication 再补定义。
- **subject 覆盖不实**：脚本读工作树三份文件（当前 GATES / SELF_AUDIT 还被并行会话改动），只用 git HEAD 会漏掉实际判据读取的字节 → ON-06 用 slice-local `g06-freshness-input/1`（HEAD + 三份文件原始字节）如实覆盖；它不等于通用 git-worktree/1，也不应声称覆盖其它 worktree 文件。
- **现有脚本不持久化 canonical run** → 必须新增执行器 / 封装产生 attempt + 原始字节（将来实施）；旧 stdout / 日志不是 run；旧 verify / conformance 也不能声称有 canonical run。
- **把首个 FAIL 当迁移失败去刷新 GATES** → 严禁；FAIL 是正确裁决；迁移成功标准是有效可复算，不是绿。
- **自审自裁 / 授权缺失** → 不写 adjudication；登记为阻塞，或由 owner 明确接受的残余风险（要有记录与证据），不能默认放行。
- **哈希链无外部锚定** → 只能防局部改，不能防整链重写 / 截断；owner 未选锚定方式前不做「防篡改」宣称；锚定是 P1 退出条件之一。
- **slice 范围膨胀** → 不解析其它 QA 行、不给 40 条都建 gate、不改脚本；只此一条既有谓词。
- **schema / 域标签 / 公式未冻结** → 先冻结 golden 向量再写第一条，避免边写边改；实现细节与存储（不可变节文件 / JSONL / 物化）留给实施阶段，但已接受条目规范字节不可改。
- **双真源窗口（shadow）**：P1 只有可展示的 canonical 派生状态，尚无消费者依赖 → 不算开窗；但 legacy claim 与 canonical 状态已并列，必须同时标两者，shadow 结果不得用于任何决定。只有 P2 消费者第一次用它做决定，窗口才开始并受 §6 规则约束。

### P2 — G-06 cutover：消费者切换、旧 freshness 权威退役（双真源窗口）

**前提**

- P1 退出且 shadow 状态经 owner 审阅；owner 批准 cutover 并指定**消费者清单**（哪些决定 / 检查读取「GATES / SELF_AUDIT 新鲜 / 一致」：例如 CI 的 blocking 检查、发布资格检查、相关脚本 / 报告）；
- 存在只读 canonical 查询适配器（返回 state + basis）；消费方接受在 UNKNOWN / CONFLICT / STALE / ledger 不可用时 fail-closed；
- 窗口开始 / 结束的记录方式确定，owner 具名。

**交付**

- **C1 cutover manifest**：逐消费者记录 before（原生旧机制或 legacy claim）→ after（只从 canonical derive 取状态）、owner、生效主体 / ledger seq、生效时间。不在清单内的消费者不得被宣称已切。
- **C2 消费者切换（未来实施）**：清单内所有决定路径只读 canonical derive；ledger 不可用 / 校验失败 / 非 PASS（或政策不允许的 WARN 等）→ 阻断，不回退 legacy；输出带 basis（gate_ref、subject、ledger prefix、evidence_set_digest、adjudication_ids）。
- **C3 窗口开启 / 关闭记录（append）**：具名 owner 记开始与结束（时间、subject、ledger seq / checkpoint、证据）。示例决定：当前 S 的 freshness canonical FAIL → release eligibility blocked / withheld；旧 GATES 的 38 PASS 不参与。
- **C4 旧 freshness 权威降级（F1 → F2）**：GATES / SELF_AUDIT 可继续由原生流程生成供查看，但显示 / 文档 / 查询把其 head 一致性与结果标为 legacy claim，不再进入任何决定；不再并存一个平行的旧 freshness 判定。原文件不改。
- **C5 验证证据**：测试 / 审计证明旧 claim 的 PASS 不能改变 canonical FAIL、不能使 release eligibility 变 eligible；canonical 不可用时不会读旧字段；窗口关闭后清单内无消费者读 legacy 作决定。

**退出标准**

- cutover manifest 中所有消费者 = canonical-only，有测试 / CI / 代码检索证明；无隐式 legacy fallback；
- canonical derive 对当前 subject 给出唯一状态并带 basis（UNKNOWN / CONFLICT 阻断）；
- 窗口关闭记录已入档（具名 owner、时间、ledger seq / checkpoint）；关闭后同一决定不再查看旧字段；
- 没有为切换或变绿去修改 GATES / SELF_AUDIT / baseline / tests；旧文件仍在原路径可读；旧 claim 仍带 legacy 标签；
- owner 签收「此 slice 完成」；之后才可开 P3 / 下一片。

**风险**

- **双真源窗口核心风险**：旧 GATES 仍是「38 PASS / 2 FAIL」的旧主体状态；任何还读 GATES.head 的消费者会得到与 canonical FAIL 相反的结论。缓解：清单穷尽消费者、单一适配器 / 单入口、旧值显示为 legacy claim + differs；绝不允许旧绿通过 release。
- **用「回滚旧判定」处理 FAIL 阻断** → 禁止；实现缺陷→阻断 + 新版本 / 新记录修复；窗口不因压力提前关。
- **窗口拖长 / 多片并行** → D8 至多一个活动窗口；拖延继续阻断，不回滚。
- **head 在窗口内移动**：canonical 对旧主体的裁决只对旧主体有效，当前查询为 STALE（同 D 有旧主体有效裁决时）或 UNKNOWN；需新 run / 新裁决，不能把旧 PASS 复制到新 head；旧 FAIL 留作旧主体历史。
- **隐性消费者未切**（报告、脚本、人工习惯）→ 仍把旧 claim 当 canonical；审计需扫代码 / 文档引用；文档只描述 canonical 结果并标 claim。
- **误读 freshness PASS＝QA 全绿**：本 gate 只判新鲜 / 一致；release eligibility 还需 policy 要求的其它 gate 的 was；不得用此 slice 的 PASS 宣布整体可发布。

### P3 — 逐类扩容：同一模式逐片接入（一次一片）

**前提**

- P2 退出；owner 批准下一片及其范围 / 容量；每片对应待裁问题已有答复：
  - **windows-qa 其它 check**：先解决 q0-schema-json 在 QA0 内两条同名不同 rule 的命名冲突，定 stable_name / version / definition_digest / evidence_policy / 生命周期；QA0–QA8 是族不是 gate；40 条不是 40 个 gate id 的现成值；逐条注册、逐条取证；
  - **verify / conformance**：需给它们新的持久化 attempt（否则没有 canonical run 可挂，ON-02 R6）；verify 的 32 条样本与 57 道期望不可互替；conformance 是另一个 suite；gate 定义 / evaluator / 适用范围须 suite owner 确认；
  - **unit**：各 kind 原生源 + 版本化抽取口径（module 全文？asset 条目 canonical JSON？package protocol.yaml？pipeline 文件？未定）；只有 module 有 lifecycle 状态位（缺省 active / deprecated / retired），其它 kind 报 unknown 不默认 active；asset 子条目首版不单列；machine_contract.conformance 只是信任档，不是 lifecycle / verdict；
  - **contract**：只有 owner 解决 ON-02 Q-01（draft 的 acceptance 必填 vs lifecycle acceptance_required=false）/ Q-02（状态迁移是否 bump version）等，才有真实 `nf-contract/1` 实例；当前无生产实例；
  - **release**：owner 定 scope 词表 / 版本轴 / 具名决定人 / policy 豁免规则；没有具名 release owner 就无 canonical Release，不自动生成；
- 不得跳过完整 slice 闭环直接批量导入旧状态。

**交付**

- **S1 每片 charter**：范围、gate 定义、SubjectRef 类型、evidence_policy、消费者、退出标准、owner；然后按 P1 / P2 同款产出（gate 定义 → 新 attempt / run → evidence → adjudication → derive → consumer 切换 → 窗口关闭）。
- **S2 扩展映射**：把 04 / 03 / 05 / community 的原生定义整理成**只读 Unit 索引**（id=unit:<kind>:<native_id>、authority_ref、content_digest、可选 native_version、lifecycle 可 unknown），不把 registry / capability-* 当 Unit；registry 保持登记投影用途。其它 GATES checks / verify / conformance 逐条由 owner 注册 gate（命名去重、per-gate version + definition_digest）。
- **S3 旧源处置更新**：已切片的 legacy 权威逐项 F1 / F2；未切仍 F0 claim；永久非 canonical（蓝图 / checklist / Timeline / 文档数字 / risk / baseline / audit 等）标注清楚。
- **S4 更新迁移状态矩阵**（派生展示，不是权威）。

**退出标准**

- 每片单独特满足 P1 + P2 式退出（可复算裁决、消费者 cutover、窗口关闭）；片间不共享半切换状态；
- 上一片窗口关闭后才开下一片；所有 in-scope 消费者 canonical-only；
- Unit 索引只从原生源抽取并可复算 content_digest；未决 lifecycle 报 unknown；registry 未被写成 canonical Unit；
- 没有把 machine_contract 当 Contract、把 blueprint implemented / partial 当 was、把 risk accepted 当豁免、把 Timeline done 当 PASS、把 registry active 当验收；如发现视为未完成。

**风险**

- **范围膨胀 / 大爆炸**：一次注册 40 checks、全仓 unit、verify / conformance / contract / release 齐上 → 失去可验收性。一片一谓词一族，owner 签收才开下一片。
- **双真源窗口相乘**：多个并行窗口互相矛盾；硬性至多一个活动窗口，其余停 shadow 或 claim。
- **口径漂移伪装成迁移**（参考 async_void 白名单）：迁移期不顺手改规则；必须改则单独发新 gate version + digest，旧观察保留、旧红不重标，新版本重新取证 / 裁决。
- **定义 / 证据缺口**：verify / conformance / audit 无 canonical Run → 只有 claim；要么新增持久化 attempt，要么接受当前 UNKNOWN；不得从报告反推 run。
- **把关系当成判定**：已注册 / 已挂载 / conformance 等级、generated docs 数字、registry 计数都不是 was；必须分开。
- **Contract / Release 政策缺失就提前上线** → 生成看似有效的 Release；未决就停在不写。
- **并行会话 / HEAD 不断移动**：每片使用明确 subject 快照；需要时新 attempt；旧裁决成 STALE，不是改旧。

### P4 — 旧权威退役、归档与迁移完成审计

**前提**

- 声明的 scope 内所有切片按 P1–P3 完成且窗口关闭；owner 指定被授权的迁移审计角色 / 具名签收人；
- 所有旧源 disposition 完整；无未决阻塞（有则列为例外，不得称完成）。

**交付**

- **T1 最终权威切换矩阵**：每一旧源 / 每一判定：现在 decision source（canonical ledger_id + gate_ref）还是 retired；F0 / F1 / F2 状态；owner。
- **T2 归档（只读）**：legacy 原件留原路径 + archive manifest（raw sha256、captured_at、pointer）；副本只作 evidence；文档 / 显示入口标明 legacy claim、不再作决定依据；不删除历史报告。
- **T3 完成审计证据（入账、可复算）**：独立复核 ledger 前缀 / 证据哈希 / 裁决重算；消费者扫描证明 in-scope 无 legacy 决定读取；确认迁移没改 baseline / GATES / tests（或改动均来自原生真实流程且有据）；列出已接受残余风险（如未锚定、未决项）。
- **T4 owner 签收记录**：具名、日期、scope、basis（ledger 前缀、commit / 状态、例外清单），作为 evidence 入账 / 可查。
- **T5 持续规则**：此后新增判定 / 状态须经 ledger；不得引入新的 decision-grade legacy 字段 / 并行判定；旧 claim 只读永久保留。

**退出标准（＝§9 全局 DoD）**

- §9 的 D1–D8 全部满足；审计证据 / 签收可查；
- 声明 scope 之外明确列 out-of-scope，并保持 claim / unknown，不隐含为已迁移。

**风险**

- **还有消费者 / 脚本读旧 GATES.head 却宣布完成** → 审计按代码 / 调用 / CI 扫描，不凭口头；发现即未完成。
- **「退役」被理解成删除旧文件 / 清理历史** → 禁止；只撤权威，保字节。
- **新报告又绕开 ledger 写状态** → 政策：新的 decision-grade 状态必须入账；旧字段只作历史，不新增同类字段。
- **baseline 被顺手更新到最新让数字好看** → 违反 A7；baseline 只由原生 ratchet 真实改进后改；迁移审计需 diff 证据。
- **残余风险未记录**（无 anchor、未决 Q、人工角色兼任）→ 在签收中明示；不宣称超出已证范围。
- **旧绿文档 / 截图继续传播** → 文档更新走原生流程；本报告不改它们，但完成审计要检查对外口径。
- **双真源窗口收尾风险**：若仍有消费者停在 native_legacy 模式，窗口未关不能签收完成；P4 必须确认所有窗口都已按 §6.4 关闭（清单 + 审计证据）。

## 8. 第一条 slice 走查：G-06 freshness

### 8.1 为什么先做它

- **范围最小**：一条已存在的只读判据（脚本已在仓内、有 self-test），不需要新建 gate 语义，不改代码 / 阈值 / GATES；
- **真冲突**：旧 GATES 的 38 PASS / 2 FAIL 是自称 a119… 的旧 claim，当前 HEAD c682… 的 freshness 检查是 exit 1；它立刻演示「旧 claim 不能盖当前 STALE / FAIL」；
- **覆盖全链**：Gate 定义 → 新 Run → Evidence → 审计 adjudication → 派生状态 → 消费者 / Release 阻断；一次演练 typed SubjectRef、definition_digest、evidence_policy、双真源窗口、基线红线与授权缺口；
- **可验收**：结果只有 ok / not ok 一类，容易独立复算；同时自然引出外部锚定、角色授权这些必答题；且不依赖尚未定案的 Contract / Release / Unit。

### 8.2 范围（In / Out）

- **In**：既有 `scripts/windows_gates_freshness.py --check --json` 的既有 `evaluate()` 判定；最小账本切片（genesis + evidence.recorded + run.closed + adjudication.recorded，可选 release.decided=withheld）；对钉住 subject 的一次或多次新 attempt；一个派生查询；清单内消费者的切换。
- **Out**：修 GATES / SELF_AUDIT / QA0 / QA1 的失败；为变绿跑 `run_gates.py`；改 gates.json / dimensions / 阈值 / 测试；全量 verify / conformance / audit；Unit / registry 索引；真实 Contract 实例；Release released；把 40 条 QA 都纳入；把 G-06 工单的 implemented 当 gate PASS。

### 8.3 记录链（形态是 [P]，不是已写入）

| 步骤 | 未来记录 / 动作 | 关键绑定 | 不是 |
|---|---|---|---|
| Gate 定义 | `gate:windows-iade:g06-freshness`，version 1（ON-06 选定，slice-local）+ 完整 definition_digest | 规则 / 阈值、evaluator（脚本 digest + argv）、verdict 映射、evidence_policy、applicable subject kind；version 由套件 owner 整数修订 [P] | 不是 QA0–QA8 族；不是蓝图 G-06 工单；不含 verdict / status 字段；不是「完整质量」谓词 |
| Run | `run:on06-run:<attempt_id>`（ON-06 形态）；一次显式执行；本次读取 exit 1；termination=completed | subject S；executor {name,version,digest}；argv（不加 `--head`）；started / ended；native_refs（脚本 digest，stdout 证据） | 不是旧日志 / 报告反推；不是 `nf-run/1` 检查点；exit 1 ≠ termination failed |
| Evidence | `ev:sha256:<raw bytes SHA-256 of nf-on06-g06-case/1 bundle>` | bundle 含 inputs 原始 bytes b64（三文件 + HEAD）、evaluator raw_sha256、observed stdout/stderr b64 + exit_code；about=[S]；run_id；producer；captured_at；native_refs；byte_length / media_type；追加写 | 不是 was；不是 PASS；只证「当时输出了这些字节」；本体无 valid / passed 状态 |
| Adjudication | `adj:sha256:…`；outcome=fail；native_verdict 保留 ok=false / exit 1 等原词 [P 映射] | gate_ref（id, version, definition_digest）；subject=S；evidence_set=[E] + evidence_set_digest；procedure / evaluator；adjudicator 授权；observed_at；derivation；准入全部通过 | 不是 PASS；不是新 evidence 本身；不许手写 outcome 不经复算；旧 GATES 行不是裁决 |
| Derive | {state: FAIL, reason_code, gate_ref, subject, basis{ledger_id, seq, ledger_digest}, evidence_set_digest, adjudication_ids} | 查询时 S；active D；有效裁决 outcome 集合唯一且与复算一致 | 不是存储字段；不是 38 PASS / 2 FAIL 总分；不是 release eligibility 全貌 |
| Release | 可选 `release:on06-g06-rehearsal:1`（ON-06 演练 scope；`release.decided=withheld`，具名 human） | policy_ref；subject S；同 subject 的 adjudication / evidence 引用；reason | 不是审计 / 自动化可写；不是 released；本 slice 失败不能 released |
| Legacy | GATES / SELF_AUDIT legacy-claim/1 行；head a119…；relation differs | source pointer、raw value、legacy_head、read_only=true；canonical_state 另列 FAIL / UNKNOWN | 不是 was；不投票、不抵销；不删、不改 |

### 8.4 当前快照下的预期第一裁决

- **S**：按 ON-06 §2.1 的 slice-local typed `g06-freshness-input/1`：manifest 只含完整 HEAD + `app/gates/gates.json`、`app/results/GATES.json`、`app/results/SELF_AUDIT.json` 三份文件原始字节的 sha256（按 path 升序），digest 按 ON-05 的 H 域分隔规则计算；ON-06 §2.3 给出本次快照的 S0 向量 `sha256:700f20d4e216c74e66d42c6ee10ff76c7fd8a7009242fd8ae5935ba5175e9bc3`（[S/E] 组合，不是已入账的 SubjectRef）。它既不谎称覆盖通用 worktree，也不只用 HEAD；任何 HEAD / 文件字节变化都得到新 S；本报告不把它写入账本。
- **R**：一次新的显式 `--check --json`；本报告只读调用本次输出 ok=false / exit 1——这只是快照事实，不是本报告产生的 canonical run。入账的 run 必须是入账时的新 attempt。
- **A**：evaluator 返回 fail（ok=false 不可作为满足）；native_verdict 保留脚本原词；旧 GATES 的 38 PASS 行不是同一 gate 的 adjudication，不影响 A。
- **derive**：完成合法裁决后 state=FAIL（未裁决则 UNKNOWN(NO_ADJUDICATION)）；若 release policy 要求此 gate → eligibility blocked / withheld；不是 PASS，也不是「整体质量」。
- 若此刻入账前提未满足（无授权、无 Gate 定义、无锚定、无合法审计角色）→ 不写 adjudication，canonical=UNKNOWN（no canonical adjudication），同样阻断。两种情况都不是绿色。

### 8.5 可选的 Contract 边界

- ON-01 §4 把「GATES / SELF_AUDIT 必须属于同一 HEAD，否则阻断」当作 slice 内的**候选 Contract**（约束描述），不是已批准 `nf-contract/1` 实例。
- ON-06 已把该约束物化为 slice-local should C0 `should:on06:g06-required-pass@1` + policy `policy:on06:g06-blocking@1`（eligible ⇔ state=PASS，无豁免）；它是切片内 [S] 定义，不是已批准 nf-contract/1 active 实例。
- 首 slice 不依赖建立 Contract 记录：`nf-contract/1` 仅有夹具实例，Q-01 / Q-02 未决；约束写在 gate 定义 / should C0 的语义中即可（should 的叙述不是 was）。
- 若 owner 日后要建 Contract：须走 `nf-contract/1` active 规则（issuer / 批准 / 应有 digest 的引用等），本报告不预建。

### 8.6 什么算「G-06 slice 完成」

- P1 退出 + P2 退出：canonical 状态可复算、消费者已切、窗口关闭、owner 签收。**不是** G-06 工单标 implemented，也**不是** freshness 变 ok。
- 若以后 HEAD 移动、经真实新执行得到 freshness ok=true 并在新主体上裁决 PASS，那是新的合法结果；旧 FAIL 仍是旧主体的历史（当前查询为 STALE / 新裁决）。PASS 也仍只代表这一个 freshness 谓词，不代表 QA 全绿或可发布。

## 9. 迁移完成定义（DoD）

**按声明 scope 成立（至少包含 freshness slice；全库完成需所有 in-scope 切片都满足）**：

| # | 完成必要条件 | 可验收证据 |
|---|---|---|
| D1 | 决定源唯一：scope 内所有决定消费者只读 canonical derive（ledger 前缀 + active D + 当前 typed subject），带 basis | cutover manifest + 代码 / CI 检索 / 测试证明没有 in-scope 路径读 legacy 作决定 |
| D2 | 账本完整：seq / prev / entry_digest / GENESIS / ledger_digest 校验通过；幂等一致；与 anchor 匹配；evidence raw SHA-256 可验；adjudication 复算=记录 outcome；无未处理 CONFLICT | ledger 校验输出、锚定证据、独立复算记录 |
| D3 | 旧源处置完整：§4 每个源都有 disposition（永久非 canonical / 已退休 / 原生用途保留但不作 canonical 输入）；旧文件仍在、字节保历史；显示带 legacy claim；非法豁免 / 旧绿不参与决定 | 最终迁移矩阵 + 归档清单 + legacy 视图抽查 |
| D4 | 不造假绿：baseline / GATES / SELF_AUDIT / tests / 阈值 / gate 定义未被迁移改动以作弊；数字变化来自真实改进的原生流程；定义变更=新版本 + 新 digest | 迁移审计 diff / 证据；原生 generator 记录 |
| D5 | 角色与签收：owner / auditor / release owner 的授权有记录；具名 owner 签收（时间、scope、证据）；残余风险 / 例外列明并阻断相关范围 | 授权记录、签收记录、审计证据（均可入账） |
| D6 | 不变量：旧状态不自动升格为 was；新账本首次启用前 legacy 仅 claim；启用后旧 claim 仍非 was；STALE / UNKNOWN / CONFLICT 不放行；无回滚到 legacy 权威的路径 | 政策 / 实现检查、测试（旧 PASS 不能过、无 fallback） |
| D7 | 范围诚实：未完成部分明确 out-of-scope；没有真实 Contract 实例就不建 Contract；没有具名 release owner 就不建 Release；不把「六类填满」当完成 | 范围清单、例外清单 |
| D8 | 持续机制：此后新增判定 / 状态走 ledger；旧载体只读展示；规则 / 阈值 / 口径变更走新 gate 版本 | 政策记录 + 后续审计 |

**仅以下列任一项都不等于完成**：账本第一条已写入 / schema 已写 / 所有 legacy 文件哈希已清点 / 「GATES 全绿」/「freshness ok」/「baseline --check ok」/「pytest 全过」/「Timeline done」/「audit 100」/ 旧文件已删或改名 / registry 全迁成 Unit / 六类都有例子。

## 10. 待 owner 裁决（按阻塞阶段）

下表搬运 ON-02..05 的未决项并加上本迁移路线的阻塞阶段；「本报告默认」全是 [P] 提案，不是已批准。

| 决策（上游编号） | 说明 | 本报告默认提案 | 阻塞 |
|---|---|---|---|
| ledger 作用域 / id / 数量（ON-04 §11.1） | 全仓一条还是按权威域多条；跨账本合并 | 首版一权威域一条（ON-06 slice 选定 ldg:on06-g06），跨账本 UNKNOWN；ledger_id 稳定 | P1 |
| schema 名 / 字段 / 域分隔公式 / golden 向量（ON-04 §11.2） | `nf-evidence-ledger/1` 与 H(domain,bytes)、sha256: 前缀、canonical JSON | 接受 ON-04 / ON-05 草案并在首次写入前冻结 golden 向量 | P1 |
| derive 收紧六条（ON-04 §11.3） | 有效裁决须同 outcome 否则 CONFLICT；重算不等→CONFLICT；STALE 仅旧 subject 等 | 接受 ON-04 §6.4 六条 | P1 |
| writer / auditor / release owner 授权与认证、是否分离 / 双签（ON-04 §11.4；ON-03 §10.1） | 无统一角色层；consent 字段不是身份证明 | 必须具名角色；至少授权范围入档；不能分离就记录为显式残余风险 | P1 |
| gate 命名 / 版本 / definition_digest / evidence_policy / lifecycle（ON-02 Q-03；ON-05 §10.3） | QA0 q0-schema-json 同名两条先改；per-gate version 无 | freshness 先（ON-06 slice-local 已选 `gate:windows-iade:g06-freshness@1`，suite windows-iade）；整数 version + 完整 digest；定义覆盖 rules + evaluator + verdict map + policy + subject kind | P1（其余 P3） |
| Subject 粒度 / worktree capture（ON-05 §10.1、§2） | tracked / untracked / ignore / symlink / repo_id 等 | 首 slice 按 ON-06 用 slice-local `g06-freshness-input/1`（HEAD + 三份输入原始字节）；通用 `git-worktree/1` / `git-commit/1` 与 release 用 bundle 仍 [?]，由 P3 前裁 | P1 |
| Run attempt / 持久化；是否要求 run_ref 才能裁决（ON-02 Q-04；ON-03 §10.6） | 旧 verify / conformance / audit 无 canonical Run；resume / rollback 语义 | 新 attempt；旧报告无法反推 run；无 run 就标 unknown / 不假造 | P1 |
| Evidence 身份与元数据（ON-02 Q-05） | exact bytes raw sha256 vs 规范化摘要 | 取 exact bytes `ev:sha256:<hex>`（ON-05）；about typed SubjectRef | P1 |
| 撤回 / evidence.withdrawn 授权（ON-04 §11.8） | 谁能撤回，是否需证据门槛 | owner 定；不由 producer 自撤 FAIL；一律追加不改旧 | P1 / P4 |
| 外部锚定（ON-04 §11.10） | checkpoint 放哪；链不能防整链重写 | 首次启用前选定并记录（受保护 git commit / tag、签名日志或第三方见证之一） | P1 退出 |
| legacy 回溯裁决是否允许（ON-04 §11.11；ON-03 §10.5） | 能否用旧 GATES / verify 等补裁决 | 默认不允许；若允许也是新的 adjudication，旧字节不改，不得改旧字段 | P0 / P1 |
| Contract Q-01 / Q-02（draft acceptance、状态迁移 bump、ref digest 可选） | schema 与 lifecycle 矛盾 | 首 slice 不依赖 Contract；P3 前必须选边 | P3 |
| Release scope / version / 权限 / 豁免（ON-02 Q-06；ON-05 §10.6） | 谁决定、豁免规则、scope 词表 | P1 仅在已具名 owner + policy 时 withheld；不生成 released；P3 前定全 | P2（可选）/ P3 |
| Unit lifecycle / content_digest 抽取（ON-02 Q-07；ON-05 §3.1） | 只有 module 有状态位；各 kind 抽取口径未定 | lifecycle 未知报 unknown 不默认 active；registry 保持投影 | P3 |
| 多账本 / nf-ai-ledger 迁移（ON-04 §11.9；ON-05 §10.9） | 旧 AI ledger 是否迁入 | 不迁入；只作相邻先例 / native_refs；首版一域一账本 | P1 / P3 |
| 时间语义 / TTL（ON-04 §11.12） | captured_at / recorded_at 信任；是否过期 | 无隐式 TTL；只按 subject pin 相等；若要 TTL 进 gate 定义 / policy | P1 |

上表是搬运上游未决项；未决前不得实施相关写入；本报告不代替作者裁决。

## 11. 本次做了 / 遗留 / 设计偏差

### 做了

- 全文阅读 ON-01..ON-06（ON-06 slice-spec 用于对齐首条 slice 的 slice-local 名 / 主体 / 四类事件）；只读核对关键真源：git HEAD / status、GATES / SELF_AUDIT、verification_report、conformance_report、risk.json、quality baseline、gates.json、freshness 脚本、registry.json、三份蓝图首部与 v3 G-06、核验清单摘要、ratchet 脚本中 async_void 白名单相关实现；运行只读 `python scripts/windows_gates_freshness.py --check --json`（exit 1，输出见 §3）。
- 新增本报告为唯一落盘文件。

### 遗留

- 未实现任何 ledger / schema / 工具 / 适配器；未改代码 / schema / GATES / baseline / tests；未 commit、未 reset；未跑 verify.sh / pytest / MSBuild / run_gates；未刷新 GATES / SELF_AUDIT；未做任何 canonical adjudication。
- 未自行计算或入账 subject digest（ON-06 §2.3 的 S0 向量本报告只引用）；未建 P0 清单 / 冻结副本（属未来工作）；未验证 Timeline 原始对象（仓库内无可查对象）。
- 上游未决项全部保留（§10）。

### 设计偏差 / 本报告新增（相对 ON-01..05）

1. 首 slice 的 gate 谓词按现有脚本的**完整 evaluate()** 描述，而非只「三个 head 相等」；ON-01 §4 的概括较窄，以实际脚本为准且不改脚本。
2. 按 ON-06，首 slice 不用通用 `git-worktree/1`（ON-05 的捕获未实现）也不用裸 `git-commit/1` 冒充覆盖，而用 slice-local `g06-freshness-input/1`（HEAD + 三份输入原始字节）。通用 worktree/commit 粒度仍是后续 P3 的问题。[E] 已对齐 ON-06 §2.3 的 S0 向量，但不把它当已入账。
3. 新增迁移公理 / 阶段 / DoD / 窗口规则（ON-01..05 未给迁移程序）；相对 ON-04 §9 的 legacy 显示，本报告分别写死「首次启用前 legacy 仅 claim」与「启用后旧数据仍仅 claim」。
4. 收紧默认：不允许 legacy 回溯裁决（与 ON-04 §11.11 默认一致）；不回滚到 legacy 权威；G-06 slice 的 Contract 不是必需项（ON-01 §4 的 candidate Contract 保持可选描述）；一活动窗口、一次一片。
5. 本报告不修改 ON-01..05 的任何结论；如冲突，以作者已批准裁决为准，以本报告为迁移补充提案。

### 来源、快照与限制

- 来源 [E]：ON-01..06 全文（ON-06 为对齐参照）；git status / HEAD；`app/results/GATES.json`、`SELF_AUDIT.json`；`protocol/verification_report.json`、`protocol/conformance_report.json`；`results/app/WINDOWS_IADE_AUDIT-2026-12-21/risk.json`；`results/app/WINDOWS_IADE_QUALITY_BASELINE-2026-12-23.json`；`scripts/windows_gates_freshness.py`；`scripts/windows_internal_quality_ratchet.py`（`_count_async_void_non_event` 白名单）；`app/gates/gates.json`；`desktop/src/core/registry.json`；三份蓝图首部与 v3 G-06；`THREE_BLUEPRINT_CHECKLIST-2026-12-24.md`（摘要与 async_void 口径注记）；`app/schema/order-timeline/nf-order-timeline.schema.json`（确认 `nf-order-timeline/1` 与 DSH Timeline 无关）；`app/docs/CONTRACT.md` §2 等上游已引证据。
- 快照：2026-12-25 00:36–00:42 +08，HEAD `c6827fb10514074388f40038d67cf593482d9dd7`；工作区 `M app/results/GATES.json`、`M app/results/SELF_AUDIT.json`；GATES / SELF_AUDIT head 均 `a1194815…`；freshness 只读调用 exit 1。并行会话可继续改动，本报告数字只是该快照测量，不是当前权威。
- 限制：未完整重读所有代码；部分计数 / 数值取自 JSON 即时读取（如 registry 计数、baseline metrics）；Timeline 原始对象不可得；全部新字段 / 公式 / 名称均未冻结，以上游和作者裁决为准；本报告未运行任何会写状态的命令。
