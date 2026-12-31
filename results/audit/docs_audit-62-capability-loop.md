---
id: AUD-0014
title: 决策模型驱动「扩展 / 深化 / 创新」——能力缺口候选池 + 真模型选 innovatie 项落地（决策面接入互操作导出）
date: 2026-09-22
scope: 作者指令「利用决策模型来进行 NF 项目内目前已有的功能的扩展深化创新等」——把能力缺口机械派生为第三类候选源，让真模型在 extend/deepen/innovate 三族里选择，并落笔其选定项；本件只记录可复现事实
verdict: pass
auditor: 本轮执行者
subjects:
  - desktop/src/core/workloop.py:2f399772dfcf886ea1d54b7dccd8463afa834ae6a7d6eb99fbacc0bc0d0afc3c
  - desktop/src/core/interop_export.py:b8caee12a4f8a2b9a8312b19ec7d567574f62209b3c94b9a1f20f1a191a49ec7
  - scripts/nf.py:543fcf46b2ecbad02bf958970f99cd1e8efc2b9d07d2da6538328856054a3915
  - scripts/check_interop_schemas.py:f9c1add0ee80fb23a3913e32482027e9a4049c5ce70cb35b2b1be4afa075d091
  - docs/interop.md:103aaae0520c8bd4911e11200c7f1f64a3d39946af5f933d9e6c7586fea04120
  - desktop/tests/test_interop_export.py:2308d682b075fef25982c6577c67d41714980c94db1f4f538fee26ec7239a847
  - desktop/tests/test_decision_layer.py:91e6fb67f0d8cbd6bd03ca021492f7fe4e657628d6cdb208b300e758d9b1bba4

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

> 重审（2026-12-13）：文档计数与链接修正（verify.sh 注释 42→57、01/02 接口与判据映射、README/docs 死链）；判据行为未变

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

> 重审（2026-11-13）：互操作总览顶尖化（12 种类/入仓 12 面/外部校验逐面 14 行 6-7-1 / 现状对照 / 复现）+ 契约判据 test_interop_doc_contract；权重增量重测。本轮为机械重绑。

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

> 重审（2026-10-11 · §15 审计修复波）：被审对象随修复波改动，subjects 依「重审并更新 digest」处置。本次为**机械重绑**（作者裁定 A）：修复波本身带判据与全量测试证据（doctor 17/17、四棘轮与基线相等、分块全量测试除本项外全绿），非新的语义审计。

> 签收位：本件**未填 `accepted_by`/`accepted_at`**——验收签收属作者动作，执行者不自签。
> subjects = 七件（回路模块 / 导出模块 / CLI / 外部校验工具 / 对外文档 / 两份单测）。
> **口径**：subjects **不含派生物**——`results/interop/*.json` 每次重生成都会变（本次 AUD-0014 初稿
> 曾误把它列作被审对象并因此假失效，已按既有口径移除）；派生物由 check33 入仓面逐字节断言自证。

## 一、把「扩展/深化/创新」变成**可核验的候选**（不靠想象）

新增第三种待办源 `capability-gaps`（`core/workloop.py`），三族候选**全部机械派生**：

| 族 | 判据（机械派生） | 本波实测候选 |
|---|---|---|
| **extend** | 已有只读面未接 MCP（CLI 只读治理面 24 个 vs MCP 工具 10 个） | `CAP-EXTEND-MCP-READONLY`（19 个未接） |
| **deepen** | 同一事实两处声明却无一致性判据 | `CAP-DEEPEN-DECL-CONSISTENCY`（实测抓到：CLI `--kind` 缺 `a2a`、`c2pa`） |
| **innovate** | 两个既有面之间尚未接线 | `CAP-INNOVATE-DECISION-INTEROP`（决策层 ⇄ 互操作导出未接） |

**关键设计**：候选**随状态自动撤单**——缺口被补掉，候选即消失（不是静态待办清单）。
本波实测：修掉 CLI 漏同步后 deepen 候选消失；决策面接好后 innovate 候选消失 → 池中只剩 extend 一条。

## 二、真模型的选择（Laya multilingual · 本地 HTTP）

`nf workloop --adapter systemone-http --source capability-gaps --top 3`（真模型跑在本地 8791）：

| 项 | 值 |
|---|---|
| 选定 | **`CAP-INNOVATE-DECISION-INTEROP`**（p=**0.5769**） |
| 风险 | 期望 **2.2065**（probs [0.006, 0.781, 0.213] → 押「中」） |
| gate_safe | **0.4464** —— 它正确识别出这项会碰回执锚定面（低） |

## 三、落笔（worker）与结果

1. **新增导出面 `decisions`（决策面）**：纯派生自 `protocol/decision_layer.json` + `results/audit/*.md`
   frontmatter → 外部工具链可读到「原语 / 应答契约 / 适配器（含是否在门禁路径、是否校准）/
   候选模型（含拉取状态与本地证据）/ 边界 / workloop 四条不可协商 / **公开裁决索引**（13 条）」；
   并**显式声明逐次工单不入公开面**（`STRATEGY §四` 计划内部消化，门禁判该声明在位）。
   互操作面 **11 → 12**；`results/interop/decisions.json` 入仓，check33 逐字节断言一致。
2. **顺带修掉侦察抓到的真 bug**：CLI `--kind` 手工列表**第二次**漏同步（缺 `a2a`、`c2pa`）→
   改为**派生自 `interop_export.KINDS`**（构造上消除该类错误）；并新增单测
   **逐个声明面实跑**（此前漏同步时 `--kind c2pa` 会直接报错）。
3. **外部校验口径登记**：`decisions` 面在 `check_interop_schemas` 记 `no-schema` 并写明理由
   （NF 自有形状，判据落本仓 check33）→ 外部核验面 **13 → 14**，全绿。

## 四、门禁与验收

| 判据 | 结果 |
|---|---|
| `bash verify.sh` | **PASS=61 · WARN=0 · FAIL=0**（check1-37 不变；决策面并入既有 check33 入仓面断言） |
| `python -m unittest discover -s desktop/tests -q` | **983 例全绿**（+2：CLI 派生逐面实跑 / 决策面内部边界） |
| `nf conformance` | **27/27 conformant** |
| `scripts/check_interop_schemas.py --fetch` | **14 面**：官方 schema 通过 5 + 上游源码字面量通过 1 + `no-schema` 7 + `unavailable` 1 |
| 回路收口 | `.rivet/private_archive/work_orders/WO-140e9166e433.close.json`（landed · PASS=61 · 27/27） |
| 候选池自收敛 | capability-gaps 由 3 → **1**（deepen/innovate 因缺口已补而撤单） |

## 五、遗留与不宣称

1. **extend 未做**：`CAP-EXTEND-MCP-READONLY`（19 个只读治理面未接 MCP）仍在池中——真模型本轮选了 innovate，
   按"模型定选"的约定不擅自扩大；下一轮可让模型在 extend 上选（或缩小到最有价值的 3–5 个面）。
2. **MCP 工具面仍只读**：任何新增工具必须保持只读（无写路径），该约束由 check33 与 `protocol/mcp_package.json` 共同守着。
3. **不做质量宣称**：决策面只证明"决策能力与公开裁决可被外部读"，不宣称模型决策质量；
   模型的置信度与概率已随面导出，但校准性未在自有留出集复核。
4. **候选池判据是"机械派生"而非"创意生成"**：三族候选只反映**可核验缺口**；真正的创新仍由 worker 落笔，
   模型负责挑与排序（这也是本轮回路的固定分工）。
