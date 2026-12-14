---
id: AUD-0019
title: 可扩展标准目录（126 条 / 65 机构）+ 100 包 × 1200 细分逐条绑定（覆盖率 100%）+ 概念密度门槛 + 决策模型裁决
date: 2026-09-23
scope: 作者指令「先搜集所有可扩展标准；把所有域包在概念密度与数据真实性上对齐，且质量纵深发展；默认可用决策模型与检索资料」——本件记录：标准目录与可达性实证、逐条绑定规则与实测、概念图标准分支（密度）、门禁四判据、决策模型裁决、本波修掉的问题
verdict: pass
auditor: 本轮执行者
subjects:
  - desktop/src/core/domain_pack.py:9f5a34acf3ba5089b379bdf168f0f0355df1ef3dd414ca5d4c86b8955f3f31a7
  - desktop/src/core/asset_density.py:5899962b943ab05cfd98893dd0e072eac061bab973a196549c0c1a3c88a0bd3a
  - docs/domain-packs.md:a48788e747d3b7e2c83abcedaebeb968e6444339ecd960b0a172488b1114c8ce
  - protocol/data_contracts.json:e2babf2aa7090e1019fdea7dc48ff03fb12a567d0095393f4b02504838a0db75
---
> 重审（2026-12-14）：2026-12-14 并发改动后重绑对象摘要

> 重审（2026-11-28）：0.3.7-preview.1 直装发布：合并 origin/main 后对象字节变化，机械重绑

> 重审（2026-11-15）：NF-Final §19.1 补件：新增 core/layer_reports.py、results/{wiki-report,spec-report}.json、results/qa/{layers.json,README.md}、docs/qa/README.md、examples/{README,core-only,governance}/README.md、test_layer_reports.py；assertions/data_contracts/independence/code_metrics/check12 更新

> 重审（2026-11-15）：NF-Final WP-52：新增 protocol/keywords.json、core/keywords.py、docs/keywords.md、test_keywords_contract.py、nf keywords check（命令 80/索引 215）；verify.sh check57 + quality_baseline 57 条/PASS=107；check12 预算 2185→2195（+1.4s CLI 烟测，容量调整）

> 重审（2026-11-15）：NF-Final WP-51：新增 protocol/crosscheck.json、core/crosscheck.py、results/crosscheck/report.json、test_crosscheck_contract.py；verify.sh check56 + quality_baseline 56 条/PASS=105；assembly_runtime 计划/轨迹对齐加固（D-05 修复驱动）

> 重审（2026-11-15）：NF-Final WP-50：新增 protocol/self_scan.json、core/self_scan.py、results/self_audit/S0-S15.json、test_self_scan_contract.py；verify.sh check55 + quality_baseline 55 条/PASS=103；派生面重生成

> 重审（2026-11-15）：NF-Final WP-54：新增 protocol/cq6.json、core/cq6_scorecard.py、results/cq/{cq6_scorecard,cq6_baseline}.json、test_cq6_scorecard.py；verify.sh check54 + quality_baseline 54 条/PASS=101；docs CQ_REPORT CQ6 评分卡 + QUALITY_DEBT QD-09..11；派生面重生成

> 重审（2026-11-15）：NF-Final WP-52：新增 results/{FINAL_DOD.md,final_dod.json}、test_final_dod.py；assertions/data_contracts/check12/code_metrics 更新；收口件证据在场

> 重审（2026-11-15）：NF-Final WP-51：新增 protocol/stability.json、core/stability.py、results/stability/report.json、docs/stability.md、test_stability_contract.py；assertions/data_contracts/independence/code_metrics/check12 更新

> 重审（2026-11-15）：NF-Final WP-50：新增 protocol/docs_claims.json、core/docs_claims.py、results/docs_claims_report.json、test_docs_claims_contract.py；verify.sh check53 + quality_baseline 53 条/PASS=97；派生面重生成；CONFORMANCE 过期 PASS=83 修正

> 重审（2026-11-15）：NF-Final G4 收口：新增 results/{G4_DOD.md,g4_dod.json}、test_g4_dod.py；assertions/data_contracts/check12/code_metrics 更新

> 重审（2026-11-15）：NF-Final WP-43：新增 protocol/aigc_labeling.json、core/aigc_labeling.py、results/ai/aigc-label.json、docs/aigc-labeling.md、test_aigc_labeling_contract.py；assertions/data_contracts/independence/code_metrics/check12 更新

> 重审（2026-11-15）：NF-Final WP-42：新增 protocol/policy_rules.json、core/policy_engine.py、docs/policy-engine.md、test_policy_engine_contract.py；assertions/data_contracts/independence/code_metrics/check12 更新

> 重审（2026-11-15）：NF-Final WP-41：新增 protocol/aibom.json、core/aibom_export.py、results/ai/aibom.*、docs/aibom.md、test_aibom_contract.py；assertions/data_contracts/independence/code_metrics/check12 更新

> 重审（2026-11-15）：NF-Final WP-40：新增 protocol/ai_evidence.json、core/ai_evidence.py、results/ai/*、docs/ai-evidence.md、test_ai_evidence_contract.py；assertions/data_contracts/independence/code_metrics/check12 更新

> 重审（2026-11-15）：NF-Final G3 收口：新增 results/{G3_DOD.md,g3_dod.json}、docs/governance-report.md、test_g3_dod.py；assertions/data_contracts/check12/code_metrics 更新

> 重审（2026-11-15）：NF-Final WP-33：新增 core/governance_report.py、results/governance/{report,audit}.json、test_governance_report_contract.py；verify.sh check51 + quality_baseline 51 条/PASS=93；派生面重生成

> 重审（2026-11-15）：NF-Final WP-32：新增 protocol/attachment.json、core/attachment.py、docs/attachment.md、test_attachment_contract.py；assertions/data_contracts/independence/code_metrics/check12 更新

> 重审（2026-11-15）：NF-Final WP-31：新增 protocol/governance_adapters.json、core/governance_adapters.py、docs/governance-adapters.md、test_governance_adapters_contract.py；assertions/data_contracts/independence/code_metrics/check12 更新

> 重审（2026-11-15）：NF-Final WP-30：新增 protocol/contract_lifecycle.json、core/contract_lifecycle.py、docs/contract-lifecycle.md、test_contract_lifecycle_contract.py；assertions/data_contracts/independence/code_metrics/check12 更新

> 重审（2026-11-15）：NF-Final G2 收口：新增 results/{G2_DOD.md,g2_dod.json}、test_g2_dod.py；assertions/data_contracts/check12/code_metrics 更新

> 重审（2026-11-15）：NF-Final WP-23：新增 core/delivery.py、results/delivery/*（包+报告）、docs/delivery.md、test_delivery_contract.py；nf agent run --deliver/--sidecar；assertions/data_contracts/independence/code_metrics/check12 更新

> 重审（2026-11-14）：NF-Final WP-22：新增 core/output_validation.py、results/output/output-report.json、docs/output-validation.md、test_output_validation_contract.py；assembly K-002 复用本模块；assertions/data_contracts/independence/code_metrics/check12 更新

> 重审（2026-11-14）：NF-Final WP-21：新增 core/assembly_runtime.py、results/assembly/sample-document.assembly.json、docs/assembly-runtime.md、test_assembly_runtime_contract.py；nf agent run --assembly；assertions/data_contracts/independence/code_metrics/check12 更新

> 重审（2026-11-14）：NF-Final WP-20：新增 core/agent_adapter.py、nf agent CLI、results/adapter/adapter-report.json、docs/agent-adapter.md、test_agent_adapter_contract.py；终端族/表面/文档计数/译件更新，audit 重绑

> 重审（2026-11-14）：NF-Final G1 收口：新增 results/{G1_DOD.md,g1_dod.json}、test_g1_dod.py；assertions/data_contracts/check12/code_metrics 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final WP-11：新增 core/spec_compiler.py、spec/intents/sample-document.json、docs/spec-compiler.md、test_spec_compiler_contract.py、nf spec compile；assertions/data_contracts/independence/code_metrics/check12 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final WP-10：新增 wiki/ 生成区、core/wiki_compiler.py、docs/wiki.md、test_wiki_compiler_contract.py、nf wiki CLI；assertions/data_contracts/independence/code_metrics/check12 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final G0 收口审计：新增 results/{G0_DOD.md,g0_dod.json}、test_g0_dod.py；assertions/data_contracts/check12 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final R6 不变量：新增 results/reverse/{INVARIANTS.md,invariants.json}、test_reverse_invariants.py；assertions/data_contracts/check12 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final R5 同行差分：新增 results/reverse/{PEER_DIFF.md,peers.json}、test_reverse_peers.py；assertions/data_contracts/check12 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final R4 失败考古：新增 results/reverse/{FAILURE_ARCHAEOLOGY.md,failures.json}、test_reverse_failures.py；assertions/data_contracts/check12 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final R3 耦合/重复：新增 results/reverse/{COUPLING.md,coupling.json}、test_reverse_coupling.py；assertions/data_contracts/check12 权重与预算（2150→2175 容量调整）更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final R2 行为重建：新增 results/reverse/{BEHAVIOR.md,behavior.json}、test_reverse_behavior.py；assertions/data_contracts/check12 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final R1 契约提取：新增 results/reverse/{CONTRACT_MAP.md,contracts.json}、test_reverse_contracts.py；assertions/data_contracts/check12 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final WP-0A：新增 protocol/product.json、core/product.py、docs/product/{PRFAQ,GTM,INTERVIEWS}.md；assertions/data_contracts/independence/code_metrics/check12 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final WP-0H：新增 results/cq/*、core/cq_scan.py、scripts/cq_scan.py、docs/{CQ_REPORT,QUALITY_DEBT,REVIEW_CHECKLIST}.md；assertions/data_contracts/independence/code_metrics/check12 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final WP-0G：新增 results/assurance/CLAIMS.json、protocol/raid.json、core/assurance.py、docs/{assurance/ASSURANCE_CASE,RAID,ETHICS}；assertions/data_contracts/independence/code_metrics/check12 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final WP-0E：新增 protocol/{accessibility,i18n}.json、core/{accessibility,i18n_checks}.py、A11Y.md、I18N.md、docs/{a11y,i18n} QA；assertions/data_contracts/independence/code_metrics/check12 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final WP-0C：新增 protocol/legal.json、core/legal.py、scripts/legal_audit.py、LEGAL.md、GOVERNANCE.md、docs/legal 三件；assertions/data_contracts/independence/code_metrics/check12 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final WP-0F：新增 protocol/{ai_governance,eval_validity}.json、core/{ai_governance,eval_validity}.py、docs/ai 与 docs/eval、results/eval/interrater_sample.json；assertions/data_contracts/independence/code_metrics/check12 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final WP-0D：新增 protocol/ops.json + vendors.json + core/ops.py + scripts/ops_drill.py + 演练报告 results/ops/drills.json + 文档四件；assertions/data_contracts/code_metrics/check12 权重更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final WP-0B：assertion:privacy-registry 接线（protocol/assertions.json）与 data_contracts quality_rule 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final WP-0B：新增 protocol/privacy.json（数据契约登记）、core/privacy_scan.py、PRIVACY.md 与 docs/privacy/*、docs/qa/PRIVACY_QA.md；code_metrics 376 件、check12 权重 +1.6s；被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final WP-01：protocol/LAYERS.json（写例外登记）与 data_contracts.json（independence-report 契约）变更，被审对象变更后机械重绑

> 重审（2026-11-13）：域包文档顶尖化（修可达 332/不可达 38/绑定 1200 记录 2400 锚位 + 空壳 73·36·2628 + specs 可见性说明 / 现状对照 / 复现）+ 契约判据 test_domain_packs_doc_contract；权重增量重测。本轮为机械重绑。

> 重审（2026-10-23）：I/O/内存/IPC 审计整改：RepoIndex、缓存新鲜度、ISO/信任/协议防护

> 重审（2026-10-18）：工具名归一：6 个旧名 -> _list/_search/_read；旧名 alias；官方 tdqs 4.9 两次

> 重审（2026-10-14 · 数字资产契约 S 档：包自述对账 / Frictionless 导出 / 可移植 schema）：被审对象随本波改动（组合包 INDEX 补登 SYSTEM_CARD 契约 / receipts 锚定面续扩 / CHANGELOG 条目），subjects 依「重审并更新 digest」机械重绑；既有结论不变，不主张新的语义审计。

> 重审（2026-10-14 · ADR-0006 职能坐标）：被审对象随本波改动（protocol/LAYERS.json 增 roles 段 / core/layer_model.py 由 nf layers --write 联动刷新职能投影 / code_metrics 基线重冻），subjects 依「重审并更新 digest」机械重绑；既有结论不变，不主张新的语义审计。


> 重审（2026-10-11 · §15 审计修复波）：被审对象随修复波改动，subjects 依「重审并更新 digest」处置。本次为**机械重绑**（作者裁定 A）：修复波本身带判据与全量测试证据（doctor 17/17、四棘轮与基线相等、分块全量测试除本项外全绿），非新的语义审计。

> 签收位：本件**未填 `accepted_by`/`accepted_at`**——验收签收属作者动作，执行者不自签。
> subjects = 4 件（工厂、资产密度度量、公开文档、数据契约登记）；**不含派生物**
> 重审（2026-09-29 · 他证修复波）：`asset_density.py::usage_scan` 的键提取改锚 `root`（同 AUD-0004 的重审说明）——**结论复核不变**，subjects 依「重审并更新 digest」处置。
> （`protocol/standards_catalog.json` 与 `protocol/standards_binding.json` 由脚本/工厂可复算，
> 是**证据与投影**而非源——按口径不入审计绑定）。

## 一、内部差距（开工依据）

1. 100 个域包虽已结构完整，但**每条细分只挂一个外部锚**（URL），没有「这条细分依据哪条**可扩展
   标准**的哪个扩展点」这一层——外部标准与包内容之间缺一条可机检的绑定层。
2. **概念密度**没有口径、也没有门槛：概念图 12 节点 / 9 边，边/节点 = 0.75，低于「一张图至少
   要连得起来」的常识线。
3. **数据真实性**只有锚可达性一条链；缺第二条独立链（标准绑定），也没有「引用是否在册」的判据。

## 二、可扩展标准目录（外部检索 + 逐条实证）

`protocol/standards_catalog.json`：**126 条**标准 / **65 家机构** / **115 条本机可达 200**，
按层分布 data 38 · gov 38 · iface 29 · form 13 · eng 8。每条登记：
`body`（机构）/ `title` / `url` / **`ext_points`（扩展机制：扩展点、扩展注册表、profile、
命名空间、版本化槽位）** / `layer` / `evidence`（本机状态 + 取样标题 + sha256 + 探针日期与方法）。

不可达 11 条如实记（eur-lex 202 反爬 / iso.org 403 / iso20022 403 / autosar 0），**不假装可达**；
绑定规则优先选可达条目（实测每条细分的 `standard_ref` 都命中可达或已被目录登记的条目）。

## 三、逐条绑定（100 包 × 12 细分 = 1200 条，覆盖率 100%）

`protocol/standards_binding.json`：每条 = `subdivision` + `standard` + `rationale`
（关键词命中 / 域码专属 / 段默认轮换 / **多样性补位**）+ 标准机构与 URL。

规则优先级（写在 `core/domain_pack.py`，可复算）：
1. **关键词**（≈60 条规则：许可→CC、隐私→GDPR、安全→OWASP-LLM、医疗→FHIR、影像→DICOM、
   食品→Codex、金融→GIPS、车机→COVESA VSS、机器人→EU 机械条例、OTA→Uptane、地理→OGC、
   术语→SKOS、溯源→PROV-O、契约→JSON Schema、表格→CSVW、评测→MLPerf、可观测→OTel、
   接口→OpenAPI、事件→CloudEvents、工具调用→MCP、多智能体→A2A、模型→ONNX、图表→Vega-Lite…）；
2. **域码专属**（26 条覆盖，如 C11→K8s CRD+OTLP、C18→OTel+Prometheus+OpenMetrics、D04→GIPS+MIC）；
3. **段默认轮换**（A/B/C/D/E/F 各 3 条池，按细分序轮换）；
4. **多样性补位**：若整包被关键词挤到 <3 条标准，按段池改绑直到 ≥3 条。

## 四、概念密度与门禁四判据（check32 `domain_packs`）

概念图新增 **standards 分支**：节点 `STD-<标准 id>`（层位 P80、溯源键 `std-catalog`），
边为「概念 → 其依据的标准」；分支、别名、溯源图例同步扩展（图健康六判据仍零 issue）。

| 判据 | 门槛 | 实测 |
|---|---|---|
| 每条细分有 `standard_ref` | 覆盖率 100% | **1.0000** |
| 引用 id 在标准目录在册 | 全在册 | **1200/1200** |
| 每包不同标准数 | ≥3 | **最小 3** |
| 概念密度（边/节点） | ≥1.0 | **最小 1.0476**（节点 12→15–20，边 9→21–24） |

## 五、决策模型（Laya 热路径 + Jev 契约冷链路；非门禁）

真模型（本地 `laya-multilingual`）在**绑定最弱**的 8 个包里选下一步深化对象 →
**C01 数据采集与清洗域包**（不同标准 3），`worth deepening p=0.9229`；
冷链路三步对本波两条断言（目录可达性为实测 / 绑定覆盖率 100%）给出真伪可判定结论与归属意见。
记录：`.rivet/private_archive/ai_packs/decision_standards.json`。

## 六、本波修掉的三处真问题

1. **生成器读标准目录用了硬编码 `"."`**（cwd 依赖）——单测在 `desktop/` 下运行时读不到目录，
   生成内容不同 → `domain verify` 报漂移。修法：生成函数全部接收 `root`（`plan(root, spec)` 透传）。
2. **多样性不足**：关键词规则会把某些包 12 条细分全挤到 1–2 条标准 → 加「多样性补位」后处理，
   门槛 ≥3 条不同标准。
3. **批量写盘偶发 EINVAL(22)**（Windows 杀软/句柄扫描）：工厂全部落盘改走**退避重试**
   （`_write_text_retry`），并把 registry 投影收进 build（此前实测漏跑 register 导致四处红）。

## 七、边界与不宣称

- 标准目录是**入口与可达性实证**，未做规范全文比对；绑定是**口径与机制参照**，不作质量背书。
- 74 个派生档（derived）包的领域细则仍待作者补全（包内三处显式标注）；绑定层不改变该事实。
- 概念密度门槛 1.0 是**下限**，不代表图已完备；标准节点是「依据」不是「从属」。
