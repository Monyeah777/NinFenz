---
id: AUD-0017
title: 产出形态层（116 条形态逐条外部实证）+ 两域包机验产出面（数据/图表/图示/契约 + T4 可复算）+ 决策模型热冷裁决
date: 2026-09-22
scope: 作者指令「两个域包产出几乎都是文本…产出没有功能性；要求数据（所有形态）/图表（所有形态）/结构/专业规范/接口全形态支持，缺则从零构建；质量由功能完备程度与可机验率决定；用决策模型（Laya 热路径 / Jev 冷链路）升级」——本件记录：外部检索与逐条实证、从零构建的机制、两包落地、门禁接入、决策模型裁决与**未落地项的如实边界**
verdict: pass
auditor: 本轮执行者
subjects:
  - desktop/src/core/output_forms.py:e8595aaf48e9136aaf3fbaac25a2d981583858a765978b72f4c820e04558bb43
  - desktop/src/core/quant_metrics.py:d00d5976b048078e843d2ef03efd5c4eafe9494281ca3f991c9f705628deb639
  - desktop/src/core/quality_depth_scan.py:563059e8a929bbbba16d5d15a9c77d1f362f9518351860b5ca0682aeb07a23f9
  - desktop/src/core/doc_hygiene.py:003d654e87dd2d0e65a6140416c080243a3a5bca38088170d5d89f508461a171
  - scripts/nf.py:543fcf46b2ecbad02bf958970f99cd1e8efc2b9d07d2da6538328856054a3915
  - protocol/output_forms.json:aff71eccf1cd0b57c51a86681c613580e79d346bb6e5dfdd97a873a2436943e9
  - community/量化金融域包/outputs/INDEX.json:cfe9272a362e138f9cb6d15615176cbb348716336d31b372bf411645f74a7bb6
  - community/AI系统域包/outputs/INDEX.json:95103926c6736571fb38e5c95f8234b76dddf26ee286270e3bdbdf3fd4c33a99
  - docs/output-forms.md:12773b8a39735eee7d8d433afd1f8ce8744758b886dc63c8f69d782a3f67b1c0
  - desktop/tests/test_output_forms.py:a6eaac40a06ba5b5b3ffcd7e0f36d3baa4381f052d1d031b9a196ae3a99e53e7
  - desktop/tests/test_quant_metrics.py:d9caa12d2afcfc6652d5a67b05fe5172028676f1af0e59b4010f79eaccaf6286

---
> 重审（2026-12-31）：CI 门禁收口：风格/导入整理后重绑（2026-12-31）

> 重审（2026-12-31）：CI 门禁收口：命令迁出/原子写/权重基线后重绑（2026-12-31）

> 重审（2026-12-31）：CI 门禁收口：纯度 raise 指引/风格换行后重算重绑（2026-12-31）

> 重审（2026-12-31）：CI 门禁收口：trust 默认根/纯度扫描/CLI 源面重构后重算重绑（2026-12-31）

> 重审（2026-12-31）：CI 门禁收口：编码卫生与纯度审计整改后重算代码度量并重绑被审对象（text_hygiene.py/prose_lint.py）

> 重审（2026-12-15）：2026-12-15 plan_token 接写盘路径：delivery.write_pack 与 assemble --build 强制消费 nf-plan-token/1

> 重审（2026-12-14）：U-090：README 与契约收口；design_audit run(args, root)

> 重审（2026-12-14）：U-089：shell 注入 main 后重算

> 重审（2026-12-14）：U-089：抽出 shell 命令到 nf_commands

> 重审（2026-12-14）：U-088：抽出 cog 命令到 nf_commands

> 重审（2026-12-14）：U-087：抽出 evidence 命令族到 nf_commands

> 重审（2026-12-14）：U-086：抽出 revocations 命令族到 nf_commands

> 重审（2026-12-14）：U-085：抽出 nfal 命令到 nf_commands

> 重审（2026-12-14）：U-084：抽出 label 命令族到 nf_commands

> 重审（2026-12-14）：U-083：抽出 help 命令到 nf_commands

> 重审（2026-12-14）：U-082：抽出 explain 命令到 nf_commands

> 重审（2026-12-14）：U-081：抽出 diff 命令到 nf_commands

> 重审（2026-12-14）：U-080：抽出 lsp 命令到 nf_commands

> 重审（2026-12-14）：U-079：抽出 verify 命令到 nf_commands

> 重审（2026-12-14）：U-078：抽出 library 命令到 nf_commands

> 重审（2026-12-14）：U-077：抽出 assemble 命令到 nf_commands

> 重审（2026-12-14）：U-076：抽出 daemon 命令到 nf_commands

> 重审（2026-12-14）：U-075：抽出 knowledge 命令到 nf_commands

> 重审（2026-12-14）：U-074：抽出 cognition 命令到 nf_commands

> 重审（2026-12-14）：U-073：抽出 preset 命令到 nf_commands

> 重审（2026-12-14）：U-072：抽出 combine 命令到 nf_commands

> 重审（2026-12-14）：U-071：抽出 domain 命令到 nf_commands

> 重审（2026-12-14）：U-070：抽出 attest 命令到 nf_commands

> 重审（2026-12-14）：U-069：抽出 output 命令到 nf_commands

> 重审（2026-12-14）：U-068：抽出 release 命令到 nf_commands

> 重审（2026-12-14）：U-067：抽出 market 命令到 nf_commands

> 重审（2026-12-14）：U-066：抽出 import 命令到 nf_commands

> 重审（2026-12-14）：U-065：抽出 completion 命令到 nf_commands

> 重审（2026-12-14）：U-064：抽出 agent 命令到 nf_commands

> 重审（2026-12-14）：U-063：抽出 wiki 命令到 nf_commands（改用 root 而非 cwd）

> 重审（2026-12-14）：U-062：抽出 audit 命令到 nf_commands

> 重审（2026-12-14）：U-061：抽出 lint 命令到 nf_commands

> 重审（2026-12-14）：U-060：抽出 score 命令到 nf_commands

> 重审（2026-12-14）：U-059：抽出 worldmodel 命令到 nf_commands

> 重审（2026-12-14）：U-058：抽出 toolface 命令到 nf_commands

> 重审（2026-12-14）：U-057：抽出 license 命令到 nf_commands

> 重审（2026-12-14）：U-056：抽出 register 命令到 nf_commands

> 重审（2026-12-14）：U-055：抽出 design_audit 命令到 nf_commands

> 重审（2026-12-14）：U-054：抽出 design 命令到 nf_commands

> 重审（2026-12-14）：U-053：抽出 state_front 命令到 nf_commands

> 重审（2026-12-14）：U-052：抽出 st_validate 命令到 nf_commands

> 重审（2026-12-14）：U-051：抽出 handover 命令到 nf_commands

> 重审（2026-12-14）：U-050：抽出 postmortem 命令到 nf_commands

> 重审（2026-12-14）：U-049：抽出 decisions 命令到 nf_commands

> 重审（2026-12-14）：U-048：抽出 receipts 命令到 nf_commands

> 重审（2026-12-14）：U-047：抽出 spec 命令到 nf_commands

> 重审（2026-12-14）：U-046：抽出 approve 命令到 nf_commands

> 重审（2026-12-14）：U-045：抽出 check 命令到 nf_commands

> 重审（2026-12-14）：U-044：抽出 rename 命令到 nf_commands

> 重审（2026-12-14）：U-043：抽出 sig 命令到 nf_commands

> 重审（2026-12-14）：U-042：抽出 related 命令到 nf_commands

> 重审（2026-12-14）：U-041：抽出 impact 命令到 nf_commands

> 重审（2026-12-14）：U-040：抽出 who_refers 命令到 nf_commands

> 重审（2026-12-14）：U-039：抽出 model 命令到 nf_commands

> 重审（2026-12-14）：U-038：receipts 后重绑

> 重审（2026-12-14）：U-038：抽出 events 命令到 nf_commands

> 重审（2026-12-14）：U-037：抽出 changelog 命令到 nf_commands

> 重审（2026-12-14）：U-036：抽出 telemetry 命令到 nf_commands

> 重审（2026-12-14）：U-035：抽出 assertions 命令到 nf_commands

> 重审（2026-12-14）：U-034：抽出 resolve 命令到 nf_commands

> 重审（2026-12-14）：U-033：抽出 keywords 命令到 nf_commands（改用 root 而非 cwd）

> 重审（2026-12-14）：U-032：抽出 locales 命令到 nf_commands

> 重审（2026-12-14）：U-030：抽出 serve 命令到 nf_commands

> 重审（2026-12-14）：U-029：抽出 render 命令到 nf_commands

> 重审（2026-12-14）：U-028：抽出 demo 命令到 nf_commands

> 重审（2026-12-14）：U-027：抽出 pipeline 命令到 nf_commands

> 重审（2026-12-14）：U-026：抽出 module 命令到 nf_commands

> 重审（2026-12-14）：U-025：抽出 asset 命令到 nf_commands

> 重审（2026-12-14）：U-024：doctor 抽取后恢复 shell 常量

> 重审（2026-12-14）：U-024：抽出 doctor 命令到 nf_commands

> 重审（2026-12-14）：U-022：抽出 interop 命令到 nf_commands

> 重审（2026-12-14）：U-021：抽出 bench 命令到 nf_commands

> 重审（2026-12-14）：2026-12-14 收口重绑

> 重审（2026-12-14）：2026-12-14 并发改动后重绑对象摘要

> 重审（2026-12-14）：U-019：抽出 decide 命令到 nf_commands

> 重审（2026-12-14）：U-017：抽出 patterns 命令到 nf_commands

> 重审（2026-12-14）：U-014：workloop 抽出 + 自扫描/跨实现报告刷新

> 重审（2026-12-14）：U-014：抽出 workloop 命令到 nf_commands

> 重审（2026-12-14）：U-013：抽出 review 命令到 nf_commands

> 重审（2026-12-14）：U-012：抽出 driver 命令到 nf_commands

> 重审（2026-12-14）：U-011：抽出 endpoint 命令到 nf_commands

> 重审（2026-12-14）：U-008：抽出 stats 命令到 nf_commands

> 重审（2026-12-14）：U-006：抽出 layers 命令到 nf_commands（machine_fail 显式注入）

> 重审（2026-12-14）：U-005：抽出 transparency 命令到 nf_commands

> 重审（2026-12-14）：U-004：抽出 conformance 命令到 nf_commands

> 重审（2026-12-14）：U-003：CLI 子命令补 description，P03 退役测试改 skip

> 重审（2026-12-14）：U-002：抽出 rfc 命令到 scripts/nf_commands；purity 软导入登记

> 重审（2026-12-14）：nf verify 增加 CI 外部门禁状态（check12），不改判据

> 重审（2026-12-13）：去小说化 W1-W3：删包/语料替换/文档与 CLI 中性化；payload 死注册与 TUI 投影修复；判据行为未变

> 重审（2026-12-13）：去叙事样本包：文档与门禁脚本改动后机械重绑

> 重审（2026-12-13）：去叙事样本包后受影响面重审（README.en / nf.py demo 改为 P01 域中立）

> 重审（2026-12-13）：nf asset verify 增列无台账货架报告（只读输出）；判据行为未变

> 重审（2026-11-29）：0.4 P0/P1 落地（graph/2 与 plan/2 契约、assemble-run/resume/rollback/inspect 执行器、MCP ops 面）后机械重审；判据未改，仅对象摘要变化

> 重审（2026-11-28）：0.3.7-preview.1 直装发布：合并 origin/main 后对象字节变化，机械重绑

> 重审（2026-11-15）：NF-Final WP-52：新增 protocol/keywords.json、core/keywords.py、docs/keywords.md、test_keywords_contract.py、nf keywords check（命令 80/索引 215）；verify.sh check57 + quality_baseline 57 条/PASS=107；check12 预算 2185→2195（+1.4s CLI 烟测，容量调整）

> 重审（2026-11-15）：NF-Final WP-23：新增 core/delivery.py、results/delivery/*（包+报告）、docs/delivery.md、test_delivery_contract.py；nf agent run --deliver/--sidecar；assertions/data_contracts/independence/code_metrics/check12 更新

> 重审（2026-11-14）：NF-Final WP-21：新增 core/assembly_runtime.py、results/assembly/sample-document.assembly.json、docs/assembly-runtime.md、test_assembly_runtime_contract.py；nf agent run --assembly；assertions/data_contracts/independence/code_metrics/check12 更新

> 重审（2026-11-14）：NF-Final WP-20：新增 core/agent_adapter.py、nf agent CLI、results/adapter/adapter-report.json、docs/agent-adapter.md、test_agent_adapter_contract.py；终端族/表面/文档计数/译件更新，audit 重绑

> 重审（2026-11-14）：NF-Final WP-12：新增 core/context_packer.py、docs/context-packer.md、test_context_packer_contract.py；nf wiki context --role 接入；independence/code_metrics/check12 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final WP-11：新增 core/spec_compiler.py、spec/intents/sample-document.json、docs/spec-compiler.md、test_spec_compiler_contract.py、nf spec compile；assertions/data_contracts/independence/code_metrics/check12 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final WP-10：新增 wiki/ 生成区、core/wiki_compiler.py、docs/wiki.md、test_wiki_compiler_contract.py、nf wiki CLI；assertions/data_contracts/independence/code_metrics/check12 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final WP-02 双平面边界 check49：verify.sh 新增 check49（段 D）+ quality_baseline v2.35（47 check / PASS=85），被审对象变更后机械重绑

> 重审（2026-11-14）：WP-15 check45 接线与 G1 收口（机械重绑）

> 重审（2026-11-14）：WP-11 trust bundle 入仓（机械重绑）

> 重审（2026-11-13）：产出形态文档顶尖化（116 条/12 类别/六档状态分布/106 包/1050 件/机验率 0.7688/34 例 + 现状对照 / 复现）+ 契约判据 test_output_forms_doc_contract；权重增量重测。本轮为机械重绑。

> 重审（2026-11-09）：冻结链

> 重审（2026-11-09）：方法包声明可跑入口 runnable，清单与文档共用（含入口存在性判据）

> 重审（2026-11-09）：证人核对接入生产路径：session.step(root=) + CLI 传 ROOT

> 重审（2026-11-09）：快照25 两处红：--pack-checklist 进编码闸 + 矩阵判据支持裸模块名

> 重审（2026-11-09）：方法包可执行化：checklist 投影 + nf cognition --pack-checklist

> 重审（2026-11-08）：快照20 红修复：--pairs 入闸/json_doc/分组表接入探针/耦合重算

> 重审（2026-11-08）：口头置信触发策略（触发器非证据）+ CLI --threshold

> 重审（2026-11-08）：calibrate 文案收口

> 重审（2026-11-08）：cog calibrate CLI（可靠性表出口）

> 重审（2026-11-08）：Ingress 启动自检（四道闸探针，非空转判据）

> 重审（2026-11-08）：快照锁：json_doc/atomic_write/sink 登记/文档计数/编码闸门

> 重审（2026-11-08）：claim-check 直吃作业单（免手抄 evidence）

> 重审（2026-11-08）：主张→证据作业单（每个 required 一条 unknown 槽）

> 重审（2026-11-08）：快照红修复：job 描述/面信封/权重/耦合面

> 重审（2026-11-08）：全量门禁收口：json_doc/atomic_write/面判别键/dead-code/静默跳过/路径旗标/ingress 接线

> 重审（2026-11-08）：K1 作业账本 + K4 事件流 + K8 启动自检（P6 第二件）

> 重审（2026-11-08）：双核桥（commitment + 回灌 + 闭环）

> 重审（2026-11-08）：判据注册表 + 主张编译（证据义务清单/三态核对）

> 重审（2026-11-08）：元算子层（11 ops + 触发引擎 + 双 trace + 反仪式化）

> 重审（2026-11-08）：认知工作台 L0（discourse/15 moves/records/replay + nf cog）

> 重审（2026-11-08）：密钥透明目录 v0（版本根/追加链/包含证明/分叉见证）

> 重审（2026-11-07）：方法包 v0 收尾（风格/度量重冻）

> 重审（2026-11-07）：方法包 v0（3 个领域包 + 组合 + 研究计划接线）

> 重审（2026-11-07）：认知核研究层：方法库 + 切片计划器 + CLI（切片检索词/方法论路径/证据台账）

> 重审（2026-11-07）：命令树拆分（production 321→117 行 + 新组 evidence_face 207 行）

> 重审（2026-11-07）：门禁修：silent-skip 理由 / 两个文本参数登记 / --mode 复核

> 重审（2026-11-07）：cc_check 文本层：法规原文→意图草稿（规则抽取，四张账）

> 重审（2026-11-07）：吊销公钥信任锚（钉根 + 有界委派 + 过期/scope/链深判据）

> 重审（2026-11-07）：载体层：WebP/MP4/PDF 附加块 + PNG 像素水印（判据含 JPEG 不扛的期望行为）

> 重审（2026-11-07）：RFC 3161 可信时间戳（timestamp 模块 + CLI + 证据复验时间锚）

> 重审（2026-11-07）：revocations_seed 进二进制豁免 + 两份文档项数同步（62→65 / 34→43）

> 重审（2026-11-07）：ed25519 吊销签名（非对称：验证方只持公钥）+ 回归判据

> 重审（2026-11-07）：batch_target 登记修正（位置参数进文本面，不进旗标名单）

> 重审（2026-11-07）：nf evidence batch（目录逐件复验，整批不可用即失败）

> 重审（2026-11-06）：机器面 NF_HOME 可移植（nf.py 变更）

> 重审（2026-11-06）：CLI 命令树拆分 + 旗标字面读取（nf.py 变更）

> 重审（2026-11-06）：task-27 吊销新鲜度：revocations/evidence/nf.py 变更，重绑被审对象

> 重审（2026-11-06）：JPEG 载体 P0 硬化（nf.py/CLI 文案变化）+ 口径清理，重绑被审对象

> 重审（2026-11-06）：JPEG APP15 载体（扫描数据不变）+ 真 PNG 夹具判据

> 重审（2026-11-06）：Q0-r2：evidence verify 增 --policy-digest 期望比对（nf.py 参数面变化），重绑被审对象

> 重审（2026-11-06）：耦合面重冻（载体模块行数变化后 metrics 面漂移）

> 重审（2026-11-06）：cc_label PNG iTXt 载体（可读回/不改像素/CRC 合法）

> 重审（2026-11-06）：注册 --decision 参数进编码/路径闸门（其提交遗漏）

> 重审（2026-11-05）：Q0 决策证据绑定：scripts/nf.py 增 --decision 入口、evidence/attest/nf_verify 增 decision 绑定，重绑被审对象摘要

> 重审（2026-11-05）：容器面加固：路径安全闸门 / 重名判死 / 解压上限（攻击矩阵 33→35）

> 重审（2026-11-05）：cc_label sidecar 回退（nf-label-sidecar/1，绑定对象摘要）

> 重审（2026-11-05）：--compile 参数登记进编码/路径闸门

> 重审（2026-11-05）：cc_check 编译面 v0：意图 → 封闭词表策略（不可表达逐条挂账）

> 重审（2026-11-05）：G2 吊销分发件（签名 feed：签发/校验/合并，防回滚）+ nf.py 导入块排序

> 重审（2026-11-05）：label 声明层补登记（编码闸门/路径旗标）+ 删零引用函数

> 重审（2026-11-05）：cc_label 声明层（nf-label/1 IR）+ 供应链核对进发布结论

> 重审（2026-11-05）：G1 外部锚点：证据包可声明并可核对（防整链截断），双实现同口径 + 攻击矩阵 33 条

> 重审（2026-11-04）：分片 1/8 抽检修复：编码闸门/路径旗标名单补全、删零引用常量与函数、耦合基线重冻

> 重审（2026-11-04）：证据线 fail-closed 加固：chain 段必填 / 吊销表坏件判 invalid（攻击矩阵 25→29）

> 重审（2026-11-04）：抽检第二个分片：原子写纪律（包/报告走 atomic_write，临时写例外登记）

> 重审（2026-11-04）：check12 修复波：JSON 面登记 / json_doc 收敛 / Rust 回执去重同步 / 基准 JSON 纯净

> 重审（2026-11-04）：本地 HTTP 面 v0（nf serve --http 三端点）落地 + 端点契约登记 local.*

> 重审（2026-11-04）：cc_resolve（契约面反查）+ 一条链复现脚本落地

> 重审（2026-11-04）：cc_replay 轨迹 + cc_check 单对象策略体检落地（新模块 check_policy）+ 回执去重

> 重审（2026-11-04）：证据复验器扩三种形态 + 攻击矩阵基准（26 项校验路径与基准落地）

> 重审（2026-11-04）：证据包缺省落点改到临时目录（不往仓库落盘）+ CCOS ABI v0 收口

> 重审（2026-11-04）：CCOS ABI v0 + 证据包校验器落地（scripts/nf.py 与 core/terminal.py 摘要变更；并修复本分支既有漂移）

> 重审（2026-10-30）：新增契约级 Git 演进时间线；结构化 Markdown YAML 字段与 JSON schema 差异纳入影响度

> 重审（2026-10-30）：全仓审计口径复核：显式 legacy 清单、subjects 根内解析、Path 参数闸门、惰性导入与 manifest 可复算

> 重审（2026-10-29）：CLI 命令树无损分组、meta-cockpit 接线与恢复分支全量验证后重绑；既有结论不变

> 重审（2026-10-29）：恢复分支全量验证：接线 meta-cockpit 公共模块、清理零引用、修复 ReDoS/CLI 闸门/公开文档路径后重绑；既有结论不变

> 重审（2026-10-25）：跨平台收口：真实路径归一、守护状态读写锁、autostart 原子标记与机器路径短名脱敏

> 重审（2026-10-24）：夜间收口：Rust worker 安全、投稿配额、元数据、schema 与 postmortem 跨平台回执路径修复后按新输入重绑

> 重审（2026-10-23）：I/O/内存/IPC 审计整改：RepoIndex、缓存新鲜度、ISO/信任/协议防护

> 重审（2026-10-23）：Rust 快线加速收口：新增常驻 worker / PyO3 原语 / Rayon 解析并行与 code_metrics 接线；被审判据语义未变，digest 随实现同步

> 重审（2026-10-22）：H1：nf verify 仓库信任门（重冻）

> 重审（2026-10-21）：1.0.5 收口 1

> 重审（2026-10-20）：release 1.0.4 1

> 重审（2026-10-20）：repo hygiene: junk dirs removed, LF normalized

> 重审（2026-10-20）：version governance + daemon leak fix

> 重审（2026-10-20）：D 盘迁移：跨盘 relpath 修复（nf.py 展示面 + trust_boundary 用例）

> 重审（2026-10-19）：nf.py 会话落点放行 .rivet（受限环境唯一可写临时区）

> 重审（2026-10-18）：Glama coherence：收紧 spec_ls/registry_query 描述边界；asset_get 说明为协议资产五接口规范名

> 重审（2026-10-17）：步骤4 收口：attest --selfcheck 接线 + 站点/覆盖率分母同步

> 重审（2026-10-17）：步骤4：新增 check41/42（构建隔离 + 不可伪造 provenance）与对应判据模块

> 重审（2026-10-17）：能力面挂账：assertions.json 增 capability_vocabulary/index + 每条断言 capability

> 重审（2026-10-17）：整批毫秒路径深入：nf verify 增 --jobs（每 check 独立子进程跑 --only N --json，按 check 号排序合并）；机器面增 messages 使并行结果可重放文案；实测 18.6s→6.4s（2.9x）且人读面/机器面与串行逐字节一致；新增 test_verify_parallel_checks 4 条判据（等价+排序+fail-closed）

> 重审（2026-10-16）：子 check 缓存（步骤①）：新增 core/subcheck_cache.py（观测读面+目录项快照+内容寻址，fail-closed）+ gate_faces 增目录列举收集器；实测审计：观测开销 1.4–2.2x，大树遍历 check 命中收益被快照成本吃掉

> 重审（2026-10-16）：门禁提速批（续）：拆 gate_native 让引擎回到行数闸门内 + check37 走 runpy 进程内执行，gate_inproc 增 run_script；被审对象字节已变，按本仓流程重绑 digest

> 重审（2026-10-15）：门禁提速批：测试面进程内化（check12 热点）+ 新增 gate_engine/gate_labels 单进程门禁引擎 + 派生基线重冻；被审对象字节已变，按本仓 rebind 流程重绑 digest

> 重审（2026-10-14）：引入 nf audit rebind 命令（core/audit.py + CLI + 顺序纪律 + 两处面收敛）

> 重审（2026-10-14）：引入 nf audit rebind（core/audit.py + CLI + 顺序纪律）：重审并更新 digest 机器化

> 重审（2026-10-14）：引入 nf audit rebind（core/audit.py + CLI）：重审并更新 digest 口径机器化，替换手搓脚本

> 重审（2026-10-14 · 数字资产契约 S 档：包自述对账 / Frictionless 导出 / 可移植 schema）：被审对象随本波改动（组合包 INDEX 补登 SYSTEM_CARD 契约 / receipts 锚定面续扩 / CHANGELOG 条目），subjects 依「重审并更新 digest」机械重绑；既有结论不变，不主张新的语义审计。


> 重审（2026-10-14 · 核心文档改名/路径迁移）：被审对象随本波改名或引用替换而变，subjects 依「重审并更新 digest」机械重绑；本轮不主张新的语义审计。

> 重审（2026-10-13 · 投稿面整体架构对齐）：被审对象随本轮改动（issue 模板 / INDEX 须知 / intake.json submission 段 / verify.sh check34 接线）而变，subjects 依「重审并更新 digest」处置。本次为**机械重绑**（同 §15 约定）——本轮不主张新的语义审计，只把既有结论重新绑定到新对象。

> 重审（2026-10-13 · 投稿面整体架构对齐）：被审对象随本轮改动（issue 模板 / INDEX 须知 / intake.json submission 段 / verify.sh check34 接线）而变，subjects 依「重审并更新 digest」处置。本次为**机械重绑**（同 §15 约定）——本轮不主张新的语义审计，只把既有结论重新绑定到新对象。

> 重审（2026-10-13 · 投稿面整体架构对齐）：被审对象随本轮改动（issue 模板 / INDEX 须知 / intake.json submission 段 / verify.sh check34 接线）而变，subjects 依「重审并更新 digest」处置。本次为**机械重绑**（同 §15 约定）——本轮不主张新的语义审计，只把既有结论重新绑定到新对象。

> 重审（2026-10-13 · 投稿面整体架构对齐）：被审对象随本轮改动（issue 模板 / INDEX 须知 / intake.json submission 段 / verify.sh check34 接线）而变，subjects 依「重审并更新 digest」处置。本次为**机械重绑**（同 §15 约定）——本轮不主张新的语义审计，只把既有结论重新绑定到新对象。

> 重审（2026-10-11 · §15 审计修复波）：被审对象随修复波改动，subjects 依「重审并更新 digest」处置。本次为**机械重绑**（作者裁定 A）：修复波本身带判据与全量测试证据（doctor 17/17、四棘轮与基线相等、分块全量测试除本项外全绿），非新的语义审计。

> 签收位：本件**未填 `accepted_by`/`accepted_at`**——验收签收属作者动作，执行者不自签。
> subjects = 12 件（本波新写/改动的机制、声明、文档与测试）；**不含派生物**（`protocol/generated/*`、`results/interop/*`、`protocol/RECEIPTS.json` 均不入 subjects——否则每次重生成都假失效）。

## 一、内部差距（开工依据）

两个非叙事域包（AI系统域包 / 量化金融域包）的**产出全是散文**：数据契约、指标口径、
策略规格、概念图**都是 Markdown 表格**——人能读，机器判不了形状、判不了单位、更复算不了数。
既有门禁能机检「资产键是否可寻址 / 图是否无环」，但**对产出形态本身零判据**：
没有任何一处断言「这份产出是数据、能被 schema 校验、能被重算」。

## 二、外部检索与逐条实证（只作形态入口 + 机制借鉴，不作质量背书）

本机 GET 实测 **116 条**形态（12 类别），**可达 110**、不可达 6（ISO 付费墙 403 / 限流 429 /
链接漂移 404——如实记 `evidence.reachable=false`）。GitHub API 元数据检索 4 组命中
（`topic:json-schema` 4207 · `topic:backtesting` 4658 · `topic:data-validation` 1750 ·
`topic:model-card` 60 仓），另 2 组撞限流（403）已记。逐条台账：
`.rivet/private_archive/59_产出形态清单_逐条实证.md`；采集与判定脚本在 `.rivet/scratch/output_forms/`。

## 三、从零构建的机制

| 件 | 作用 | 判据 |
|---|---|---|
| `protocol/output_forms.json` | 形态清单真源（116 条：类别 / 档位 / 状态 / 规范入口 / 可达性实证 sha256） | 结构自洽 + id 唯一 + 每条带可达性 |
| `core/output_forms.py` | 形态识别 + **自带 JSON Schema 2020-12 子集校验器** + 结构校验器 + 双源一致 + T4 复算 + 机验率 | 不支持的官方关键字**显式上报**，绝不静默通过 |
| `protocol/output_forms_baseline.json` | 机验率/功能面基线（可重签） | **回退即 FAIL**（口径同 check8 资产行基线） |
| `community/<包>/outputs/INDEX.json` | 包级产出面清单（路径 / 形态 / 档位 / 角色 / schema / 双源 / 复算） | 逐件形态与档位实测比对 |
| `nf output`（list / check / verify / render / meter） | 操作面 | 命令面自洽（`test_nf_cli` 全覆盖） |
| `docs/output-forms.md` | 使用者文档（含**未做项**边界） | doc_hygiene 四型覆盖 |

档位 = **本仓判定强度**（不是格式高低）：T0 散文 → T1 良构 → T2 形状 → T3 语义 → T4 **可复算**。

## 四、两包落地（功能性从零到有）

**量化金融域包（v1.0.0 → v1.1.0，8 件产出面）**：口径注册表（与资产 §2–§4 **双源一致**，
16 条键双向对齐；每个 `engine` 必须在 `core/quant_metrics.py` 真实存在）、**绩效报告（T4）**、
净值/回撤图（Vega-Lite，由数据生成）、口径声明依赖图（Mermaid）。`core/quant_metrics.py`
按该资产口径逐条实现：简单/对数收益、年化因子、年化波动、夏普、最大回撤、卡尔玛、换手、
IC（秩相关，含并列平均秩）、IR；输出四舍五入固定位 → 同输入逐字节一致（T4 复算前提）。
披露面显式写 **非 GIPS 合规**（不得靠外部标准背书）。

**AI系统域包（v1.1.0 → v1.2.0，6 件产出面）**：系统卡（用途/限制/数据/评测/人审/
NIST AI RMF 字段映射/**不宣称**清单）、**闭包产物（T4：由概念图重算 C42 闭包与全图装载序）**、
概念图两形态（Mermaid 按层分组 / GraphML，确定性派生）。概念图的**唯一机读真相仍是资产
§4 围栏块**——产出面是派生结果，不造第二真源。

机验率（机验面 /（机验面 + 散文资产））：**AI系统域包 0.8571**、**量化金融域包 0.6667**；
功能面（T4）各 1 件。

## 五、门禁接入（**不新增 check 序号**）

check32 增 `output_forms` 子扫描：形态清单自洽 + 包级产出面逐件校验（形态/档位/schema/
双源/T4 复算）+ 机验率基线不回落。两包 `package.version` additively bump，02 §9.5 落四步
迁移记录（check30）。实测：`bash verify.sh` **PASS=61 · WARN=0 · FAIL=0**；
`nf conformance` **27/27**；unittest **1013 例**全绿（含本波新增 30 例）；
ruff / flake8 / bandit（3 处 XML 面 nosec + 前置 DTD/ENTITY 守卫）/ vulture(≥80) 全零。

## 六、决策模型裁决（Laya 热路径 + Jev 契约冷链路；非门禁）

真模型（`laya-multilingual` 本地 `systemone-http`，2301 input tokens / 3250 ms）：

- **热路径**：在 10 个「已登记触发条件」的候选里选下一件吸收 → **`spdx3`（SPDX 3.0 含 AI profile）**
  `p=0.2325`（次高 `iso42001` `0.2259`）；**`confidence=0.0752`**（接近均匀分布 1/10 = 平坦，
  即模型**并不确信**）；风险期望 **2.157**（中高）；`worth_another_wave p=0.7449`。
- **处置（按本波预设判据）**：**本波不落地 `spdx3`**——判据是「改动面小 + 不触碰回执锚定件」，
  而升级 SPDX 3.0 必须动互操作导出面（RECEIPTS/conformance 锚定），且模型置信度仅 0.0752。
  故按机制登记为**下一波候选**（触发条件：需要外部 JSON Schema 核验 + 互操作面同步重签）。
  这与「决策模型只排序、不进修复清单必须有确定性证据」的既往纪律一致。
- **冷链路（真伪 → 类别 → 归属，每步答案进下一步 state）**：
  C1（vega-lite 可达 T3）真伪 `p=0.9948` → 类别 argmax「证据不可读」→ 归属「挂账待裁决」；
  C2（engine 宣称=实现）真伪 `p=0.9975` → 类别 argmax「**证据冲突**」→ 归属「**本波执行者**」；
  C3（基线能挡回退）真伪 `p=0.9979` → 类别「证据不可读」→ 归属「模块作者」。
  **对 C2 的归属裁决当场执行**：本波补齐「每个 engine 必须真实存在」的**双证据**——
  `_check_quant_metrics` 运行时检查 + `test_quant_engine_claim_covers_all_engines` 单测断言。
  C1/C3 的归属意见（挂账/模块作者）**如实记录不改判**：两处判据均已在门禁路径，无待办。
  记录：`.rivet/private_archive/59_output_forms_decision.json`。

## 七、本波自己引入又修掉的回归（如实记档）

1. **生成器写出 CRLF**：Windows 文本模式默认 `\n → \r\n`，产出面 10 件被 check33 编码卫生判 FAIL。
   根因：`write_text` 未显式 `newline="\n"`；且渲染比对用 `read_text`（自动归一化 EOL）→
   「内容相同」假象掩盖 EOL 漂移。修法：写入显式 LF + 比对改**逐字节**（EOL 属产物契约）。
2. **`nf output` 二级子命令缺 description**：被 `test_nf_cli` 命令面自洽矩阵拦下（5 处）→ 补齐。
3. **JSON Schema 子集与官方语义的两处坑**：`additionalProperties:false` 与 `$ref` 同层
   （benchmark `allOf` 写法导致必然失败）→ 改为自含 `$defs`；`type: number` 下 Python `bool`
   是 `int` 子类 → 显式排除并写单测。
4. **改声明件后未重签**：`scripts/nf.py` 改动使旧审计摘要失效（check12/conformance 红）→
   按标准循环重绑（reaudit → receipts → conformance → approve → receipts）。

## 八、未做 / 边界（不宣称）

- 形态清单 **61 planned / 11 deferred / 6 unfit** 是**明确未做**（每条写清触发条件或前置）；
  Parquet/Arrow/HDF5 前置是二进制依赖（与 core 零依赖红线冲突），OData/WSDL/容器镜像属不适面。
- 自带 schema 校验器是**子集**：`if/then/else`、`unevaluatedProperties`、`$dynamicRef`、
  远程 `$ref` 等显式报 unsupported。
- 6 条形态规范入口本机不可达（ISO 付费墙 403 四例 / 限流 429 一例 / 链接漂移 404 一例），
  按不可达记档（HDF5 与 Prometheus 出口经 URL 修正与补测转为可达，同样记档）。
- 机验率是**本仓口径的覆盖率**，不是内容质量分；它挡的是回退，不是「打磨完成」。
- 外部接触（客户端装载实测）仍按 STRATEGY 封存，本波零外部实测宣称。

## 九、推送阶段新暴露的两处（已修，同一波内收口）

本波在 `git push` 的 pre-push 体检（`nf release` = verify.sh + 逐模块覆盖率 ≥30%）里又抓到两处
**存量**缺口——都不是本波新写代码引入，但都由本波的推送动作暴露：

1. **工具临时件打断门禁**：`scripts/per_module_coverage.sh` 正常路径自删 `_cov_tmp.json`，
   一旦中断就留在仓库根；编码卫生把它当仓库件扫 → `check12` 单测与 `check33` 编码卫生双红、
   体检拦推。修法（根因面）：`core/text_hygiene.EXCLUDE_FILES` + `.gitignore` 补排除
   （与 `.mypy_cache`/`.pytest_cache` 同类处理——工具缓存不该进内容扫描）。
2. **逐模块覆盖率实测 `gap_review.py` = 0.0%**（AUD-0015 落地时无随行单测）→ 补
   `desktop/tests/test_gap_review.py` 6 例：候选筛法确定性 / 类别过滤 / 证据面 / **双轨纪律
   （无确定性证据的行不得进 `fixable`）** / stub shape 与 `limit` 语义。实测
   `files=109 below=0（min=30）`。

两处修完后的发布体检：**verify 全绿 + 逐模块覆盖率 ≥ min30 → pre-push 通过**；
双端推送后三处 ref 一致（本地 = GitHub = Gitee = `7a5637a`）。
