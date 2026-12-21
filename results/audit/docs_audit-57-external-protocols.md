---
id: AUD-0009
title: 外部协议清单吸收波（162 条 → 逐条实证 → 净吸收 15 条归并 10 项机制）——编码卫生 / 互操作导出 / 文档命令面 / JSON-RPC 结构约束
date: 2026-09-21
scope: 作者指示的七项任务（NF 深析 / 外部协议清单 ≥100 条 / 逐条与 NF 对比 / 转成可吸收项 / 直接执行吸收 / 每条抽象可相似点 / 连续运行）；本件只对本波落地的四项门禁新面与清单判定分布作实证建档
verdict: pass
auditor: 本轮执行者
subjects:
  - verify.sh:8dddf11624034d151534249bf2abc6d7a52a21ceff961370b1f83c2949faa1e3
  - .gitattributes:0212407994f68355cbc22cd17dbf4175b9a5361ccd806309c9c3b2abfdd29e97
  - desktop/src/core/text_hygiene.py:5da00761a21a6c1519e16ab7309124d0f4a0e7f3f3581b8fb248952c1e568be3
  - desktop/src/core/interop_export.py:1fb3738e2a778ac355b9948ada14fbfa4d6a16cd7123e5aa0724cc93d77f2b28
  - desktop/src/core/mcp_runtime.py:1607e78cbe2fad159fef346c91f7ab20d500b995e9e2528d0deca829e75786a9
  - desktop/src/core/prose_lint.py:b60db23dcbed9f936f5db256c3855bbdfd55dfa9910cce579714b65a42ec5868
  - desktop/src/core/license_gate.py:a5c59479537e3a2e09a2cf7b9386ab937e8fb9558e1aa119ede05092ab083428
  - desktop/src/core/doc_hygiene.py:003d654e87dd2d0e65a6140416c080243a3a5bca38088170d5d89f508461a171
  - desktop/src/core/endpoint.py:118113277f5a325434470516507fd932e28188c52610d340f667745163265e6f
  - desktop/src/core/purity_scan.py:8cc7b51c240760eddbd8094085f379e972d8773942bde152c68e566b25d695a7
  - scripts/nf.py:3421923b138461f14a487eeade399a5a0cf8a46e9452150320bd89278f78116e
  - scripts/check_external_links.py:1cbee65ba19a83fbcdf333e35b8d99c2e45f3b400f3a025860357baf7a806b02
  - scripts/check_interop_schemas.py:f9c1add0ee80fb23a3913e32482027e9a4049c5ce70cb35b2b1be4afa075d091
  - results/interop-schema-validation.md:e2546c6407416b61912ac351d14d20c171167e36be4d4d3461f6c2fceb56c0c9
  - docs/interop.md:103aaae0520c8bd4911e11200c7f1f64a3d39946af5f933d9e6c7586fea04120
  - docs/text-hygiene.md:5acf8a8a65384d7441b776341c42e9f75063ffc2e4e9ec5f50519c827ffe9a81
  - docs/endpoint.md:918c27e8f27b7479e173d57c4d0b2fac2664ff6b33d5f181000448ff1a344d10
  - docs/mcp.md:50e25f8f55dd31c32c1997e7015461689dedc731c39e248a77a7d90e24cb73a3
  - llms.txt:c5b248b88e620ab9a2eb7ea597ac3cd51488a05d7df44b99b4e00e90a43152c6

---
> 重审（2026-12-21）：第十八轮全量收口重审：波次10（3-5 required bounded扫描得1真实写 clarification-box-ask，registry855/write232/PY_OPS287）并重生成 llms.txt 等视图后被审对象摘要漂移；按 audit rebind 更新 subjects digest，不改原审计结论

> 重审（2026-12-21）：第十七轮全量收口重审：波次9（通用多required首扫+8真实V7 op，registry854/read623/write231/PY_OPS286）并重生成 llms.txt 等视图后被审对象摘要漂移；按 audit rebind 更新 subjects digest，不改原审计结论

> 重审（2026-12-21）：第十六轮全量收口重审：波次8（补齐路径占位真实写op ai-retry-start/context-budget-plan，registry846/write228/PY_OPS278）并重生成 llms.txt 等视图后被审对象摘要漂移；按 audit rebind 更新 subjects digest，不改原审计结论

> 重审（2026-12-21）：第十五轮全量收口重审：波次7（自动写发现+12真实V7写op registry844/write226/PY_OPS276真实golden、DOCX嵌入TTF字体/批注线程/修订/书签）并重生成 llms.txt 等视图后被审对象摘要漂移；按 audit rebind 更新 subjects digest，不改原审计结论

> 重审（2026-12-21）：第十四轮全量收口重审：波次6（127 auto只读op 125安全optional flags typed schema/argv映射、真实插件代码执行沙箱与59 fixtures/44 tests）并重生成 llms.txt 等视图后被审对象摘要漂移；按 audit rebind 更新 subjects digest，不改原审计结论

> 重审（2026-12-21）：第十三轮全量收口重审：波次5（+2真实写op registry832/write214/PY_OPS264、file_lock guard竞态修复、V7-51 archive写锁事务）并重生成 llms.txt 等视图后被审对象摘要漂移；按 audit rebind 更新 subjects digest，不改原审计结论

> 重审（2026-12-21）：第十二轮全量收口重审：波次4（再+12 seeded只读op registry830/read618/PY_OPS262、V7-51/80/43可选Ed25519 .sig验签、build_receipt锁事务崩溃恢复）并重生成 llms.txt 等视图后被审对象摘要漂移；按 audit rebind 更新 subjects digest，不改原审计结论

> 重审（2026-12-21）：第十一轮全量收口重审：波次3（再+5只读/4写op registry818、DOCX富块/PDF/EPUB richer、V7-52 checksum锁事务签名WORM、V7-24 shared_block锁事务崩溃恢复）并重生成 llms.txt 等视图后被审对象摘要漂移；按 audit rebind 更新 subjects digest，不改原审计结论

> 重审（2026-12-21）：第十轮全量收口重审：波次2（51 seeded只读op/registry809、provider-http/integrity/extension HTTP CLI、docs149/150）与 gate9 软导入/text_hygiene 修复后被审对象摘要漂移；按 audit rebind 更新 subjects digest，不改原审计结论

> 重审（2026-12-20）：第八轮全量收口重审：Phase2写能力pilot（saved-view-create/pin、cost-limit-raise、watch-add 4个真实V7写op，registry694/write208/PY_OPS126、protocol/capabilities与write-examples等视图重生成）后被审对象摘要漂移；按 audit rebind 更新 subjects digest，不改原审计结论

> 重审（2026-12-20）：第六轮全量收口重审：Phase1 batch5 100只读op/registry690、metrics 组合模块拆分与最后4条减债、real docx MVP 导出实现后重生成 llms.txt 等视图，被审对象摘要漂移；本波为拆分后的 combo/domain_pack sink 站点补 SINK_ALLOW 同源理由并重算派生件；按 audit rebind 更新 subjects digest，不改原审计结论

> 重审（2026-12-20）：第五轮全量收口重审：Phase1 batch4 24只读op/registry666、micro3 三缺口及 metrics 减债拆分（prose_lint/text_hygiene/mcp_ops/nf.py 等）后被审对象摘要漂移；本波补 nf_capabilities_schema.py 的 nf_app 软导入守卫并重算派生件；按 audit rebind 更新 subjects digest，不改原审计结论

> 重审（2026-12-20）：第四轮全量收口重审：Phase1 第三批 24 个只读 V7 能力入 registry642/PY_OPS74 与 micro2 的 i18n/manifest/schema-gen/adapter 局部缺口补齐后重生成 llms.txt 等视图，被审对象摘要漂移；按 audit rebind 更新 subjects digest，不改原审计结论

> 重审（2026-12-20）：第三轮全量收口重审：Phase1 第二批 20 个只读 V7 能力入 registry618 与 6 项 CLI 局部缺口补齐后重生成 llms.txt 等视图，被审对象摘要漂移；按 audit rebind 更新 subjects digest，不改原审计结论

> 重审（2026-12-20）：第二轮全量收口重审：Phase1 八项只读 V7 能力入 registry598 并重生成 llms.txt 等视图后被审对象摘要漂移；本波补 v7_readonly_ops.py 的 nf_app 软导入守卫并重算派生件；按 audit rebind 更新 subjects digest，不改原审计结论

> 重审（2026-12-20）：全量收口重审：Phase0.3 入口转发与文本卫生修复后被审对象摘要漂移；本波补 prose_lint 对转发 app 顶层命令的识别、终端策展 plan-token 并重生成 tui/_surface.py；按 audit rebind 机制更新 subjects digest，不改原审计结论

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

> 重审（2026-12-14）：U-019：trust CRLF 归一 + 并发基线/报告刷新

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

> 重审（2026-12-14）：check38 出口六子扫描迁入；stats/FDE/变更记录类型校正

> 重审（2026-12-14）：check11 改为 Python 台账对账（全 community，无题材硬编码）

> 重审（2026-12-13）：去小说化 W1-W3：删包/语料替换/文档与 CLI 中性化；payload 死注册与 TUI 投影修复；判据行为未变

> 重审（2026-12-13）：去叙事样本包：文档与门禁脚本改动后机械重绑

> 重审（2026-12-13）：去叙事样本包后受影响面重审（README.en / nf.py demo 改为 P01 域中立）

> 重审（2026-12-13）：check7/9/10 改读 protocol/legacy_acl.json（覆盖等价，PASS 计数不变）；新增台账与只读检查脚本

> 重审（2026-12-13）：verify.sh 头注 42→57；馆藏检索探针 雨天→仲裁（按当前语料）；判据语义未变

> 重审（2026-12-13）：nf asset verify 增列无台账货架报告（只读输出）；判据行为未变

> 重审（2026-12-13）：文档计数与链接修正（verify.sh 注释 42→57、01/02 接口与判据映射、README/docs 死链）；判据行为未变

> 重审（2026-11-30）：2026-11-30 编码卫生门禁新增第 ⑤ 面：外部平台名混入产品面即判红（作者裁决：底座不绑定任何外部平台）；同批 products 命名收敛到交付形态。判据新增后按审计件要求重绑摘要

> 重审（2026-12-12）：`.gitattributes` 新增 IADE 测试密钥二进制声明与 receipts `eol=lf`（commit bc870bb86）；主纪律不变，仅对象摘要同步

> 重审（2026-11-29）：0.4 P0/P1 落地（graph/2 与 plan/2 契约、assemble-run/resume/rollback/inspect 执行器、MCP ops 面）后机械重审；判据未改，仅对象摘要变化

> 重审（2026-11-28）：编码卫生按 .gitattributes 放行显式 eol=crlf（批处理），不改变 LF 主纪律

> 重审（2026-11-28）：0.3.7-preview.1 直装发布：合并 origin/main 后对象字节变化，机械重绑

> 重审（2026-11-15）：NF-Final WP-52：新增 protocol/keywords.json、core/keywords.py、docs/keywords.md、test_keywords_contract.py、nf keywords check（命令 80/索引 215）；verify.sh check57 + quality_baseline 57 条/PASS=107；check12 预算 2185→2195（+1.4s CLI 烟测，容量调整）

> 重审（2026-11-15）：NF-Final WP-51 收尾：crosscheck.py unlink 为 temp 夹具删除，登记 purity SINK_ALLOW（含理由）；派生面重算

> 重审（2026-11-15）：NF-Final WP-51：新增 protocol/crosscheck.json、core/crosscheck.py、results/crosscheck/report.json、test_crosscheck_contract.py；verify.sh check56 + quality_baseline 56 条/PASS=105；assembly_runtime 计划/轨迹对齐加固（D-05 修复驱动）

> 重审（2026-11-15）：NF-Final WP-50：新增 protocol/self_scan.json、core/self_scan.py、results/self_audit/S0-S15.json、test_self_scan_contract.py；verify.sh check55 + quality_baseline 55 条/PASS=103；派生面重生成

> 重审（2026-11-15）：NF-Final WP-54 收尾：check54 增补棘轮/基线两条真实断言（total ok 与 PASS=101 对齐）

> 重审（2026-11-15）：NF-Final WP-54：新增 protocol/cq6.json、core/cq6_scorecard.py、results/cq/{cq6_scorecard,cq6_baseline}.json、test_cq6_scorecard.py；verify.sh check54 + quality_baseline 54 条/PASS=101；docs CQ_REPORT CQ6 评分卡 + QUALITY_DEBT QD-09..11；派生面重生成

> 重审（2026-11-15）：NF-Final WP-50 收尾：check53 增加「报告新鲜」断言（total ok 与 PASS=97 对齐）

> 重审（2026-11-15）：NF-Final WP-50：新增 protocol/docs_claims.json、core/docs_claims.py、results/docs_claims_report.json、test_docs_claims_contract.py；verify.sh check53 + quality_baseline 53 条/PASS=97；派生面重生成；CONFORMANCE 过期 PASS=83 修正

> 重审（2026-11-15）：NF-Final WP-44：verify.sh check52（G4 AI 信任面）+ quality_baseline 52 条/PASS=95；派生面全量重生成（验证卡/llms/repo_stats/CONFORMANCE/SELF_AUDIT/interop/README 三语/CHANGELOG/VERSION-MATRIX/能力索引）

> 重审（2026-11-15）：NF-Final WP-33：新增 core/governance_report.py、results/governance/{report,audit}.json、test_governance_report_contract.py；verify.sh check51 + quality_baseline 51 条/PASS=93；派生面重生成

> 重审（2026-11-15）：NF-Final WP-24：新增 core/production_metrics.py、results/production/metrics.json、test_production_metrics_contract.py；verify.sh check50 + quality_baseline 50 条/PASS=91；派生面重生成；independence 注册

> 重审（2026-11-15）：NF-Final WP-23：新增 core/delivery.py、results/delivery/*（包+报告）、docs/delivery.md、test_delivery_contract.py；nf agent run --deliver/--sidecar；assertions/data_contracts/independence/code_metrics/check12 更新

> 重审（2026-11-14）：NF-Final WP-21：新增 core/assembly_runtime.py、results/assembly/sample-document.assembly.json、docs/assembly-runtime.md、test_assembly_runtime_contract.py；nf agent run --assembly；assertions/data_contracts/independence/code_metrics/check12 更新

> 重审（2026-11-14）：NF-Final WP-20：新增 core/agent_adapter.py、nf agent CLI、results/adapter/adapter-report.json、docs/agent-adapter.md、test_agent_adapter_contract.py；终端族/表面/文档计数/译件更新，audit 重绑

> 重审（2026-11-14）：NF-Final WP-13：verify.sh 新增 check43/44（Wiki/Spec），quality_baseline 常数 49/PASS=89、CHECK_LABEL；README/CHANGELOG/VERSION-MATRIX/CONFORMANCE/verification-cards/llms/repo_stats/SELF_AUDIT/interop 重新生成

> 重审（2026-11-14）：NF-Final WP-12：新增 core/context_packer.py、docs/context-packer.md、test_context_packer_contract.py；nf wiki context --role 接入；independence/code_metrics/check12 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final WP-11：新增 core/spec_compiler.py、spec/intents/sample-document.json、docs/spec-compiler.md、test_spec_compiler_contract.py、nf spec compile；assertions/data_contracts/independence/code_metrics/check12 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final WP-10：新增 wiki/ 生成区、core/wiki_compiler.py、docs/wiki.md、test_wiki_compiler_contract.py、nf wiki CLI；assertions/data_contracts/independence/code_metrics/check12 更新，被审对象变更后机械重绑

> 重审（2026-11-14）：NF-Final WP-02 双平面边界 check49：verify.sh 新增 check49（段 D）+ quality_baseline v2.35（47 check / PASS=85），被审对象变更后机械重绑

> 重审（2026-11-14）：WP-15 check45 接线与 G1 收口（机械重绑）

> 重审（2026-11-14）：WP-11 trust bundle 入仓（机械重绑）

> 重审（2026-11-13）：文本卫生文档顶尖化（补漏记的第 5 条 SemVer 规则 / 4399 文本·1240 JSON·269070 键·111 版本 + 现状对照 / 复现）+ 契约判据 test_text_hygiene_doc_contract。

> 重审（2026-11-13）：MCP 接入文档顶尖化（能力表工具 7→12 全列 / 1 prompt / dual-era / 8MiB / 现状对照 / 复现；en·ja 译件同步后重签）+ 契约判据 test_mcp_doc_contract；权重增量重测。本轮为机械重绑。

> 重审（2026-11-13）：互操作总览顶尖化（12 种类/入仓 12 面/外部校验逐面 14 行 6-7-1 / 现状对照 / 复现）+ 契约判据 test_interop_doc_contract；权重增量重测。本轮为机械重绑。

> 重审（2026-11-13）：端点点契约文档顶尖化（补 11 端点/6 conventions/1 幂等例外/1 SSE 现状 + 边界不变 / 现状对照 / 复现）+ 契约判据 test_endpoint_doc_contract；权重增量重测。本轮为机械重绑。

> 重审（2026-11-12）：llms.txt 机器入口清单顶尖化（按任务选入口七行 / 入口面覆盖 34 件 / 补 WORLD_MODEL·LAYERS·NFA-L·域包协议 / 事实描述同源 / fail-closed）+ 契约判据补入口覆盖；check12 权重增量实测。本轮为机械重绑。

> 重审（2026-11-11）：L3 收官：llms.txt 卡册生成器死指针 + conformance 计数漂移修复 + 机器入口契约判据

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

> 重审（2026-11-08）：快照锁 + sink 登记（lock 自清）

> 重审（2026-11-08）：claim-check 直吃作业单（免手抄 evidence）

> 重审（2026-11-08）：主张→证据作业单（每个 required 一条 unknown 槽）

> 重审（2026-11-08）：快照红修复：job 描述/面信封/权重/耦合面

> 重审（2026-11-08）：全量门禁收口：json_doc/atomic_write/面判别键/dead-code/静默跳过/路径旗标/ingress 接线

> 重审（2026-11-08）：Ingress 网关（认证/白名单/限流/同意/回执）

> 重审（2026-11-08）：K1 作业账本 + K4 事件流 + K8 启动自检（P6 第二件）

> 重审（2026-11-08）：双核桥（commitment + 回灌 + 闭环）

> 重审（2026-11-08）：判据注册表 + 主张编译（证据义务清单/三态核对）

> 重审（2026-11-08）：元算子层（11 ops + 触发引擎 + 双 trace + 反仪式化）

> 重审（2026-11-08）：认知工作台 L0（discourse/15 moves/records/replay + nf cog）

> 重审（2026-11-08）：密钥透明目录 v0（版本根/追加链/包含证明/分叉见证）

> 重审（2026-11-08）：纯度：numpy/PIL 软导入登记

> 重审（2026-11-07）：方法包 v0 收尾（风格/度量重冻）

> 重审（2026-11-07）：方法包 v0（3 个领域包 + 组合 + 研究计划接线）

> 重审（2026-11-07）：认知核研究层：方法库 + 切片计划器 + CLI（切片检索词/方法论路径/证据台账）

> 重审（2026-11-07）：命令树拆分（production 321→117 行 + 新组 evidence_face 207 行）

> 重审（2026-11-07）：门禁修：silent-skip 理由 / 两个文本参数登记 / --mode 复核

> 重审（2026-11-07）：cc_check 文本层：法规原文→意图草稿（规则抽取，四张账）

> 重审（2026-11-07）：吊销公钥信任锚（钉根 + 有界委派 + 过期/scope/链深判据）

> 重审（2026-11-07）：载体层：WebP/MP4/PDF 附加块 + PNG 像素水印；Pillow 软依赖登记

> 重审（2026-11-07）：载体层：WebP/MP4/PDF 附加块 + PNG 像素水印（判据含 JPEG 不扛的期望行为）

> 重审（2026-11-07）：RFC 3161 可信时间戳（timestamp 模块 + CLI + 证据复验时间锚）

> 重审（2026-11-07）：revocations_seed 进二进制豁免 + 两份文档项数同步（62→65 / 34→43）

> 重审（2026-11-07）：ed25519 吊销签名（非对称：验证方只持公钥）+ 回归判据

> 重审（2026-11-07）：batch_target 登记修正（位置参数进文本面，不进旗标名单）

> 重审（2026-11-07）：nf evidence batch（目录逐件复验，整批不可用即失败）

> 重审（2026-11-06）：机器面 NF_HOME 可移植（nf.py 变更）

> 重审（2026-11-06）：CLI 命令树拆分 + 旗标字面读取（nf.py 变更）

> 重审（2026-11-06）：task-27 吊销新鲜度：revocations/evidence/nf.py 变更，重绑被审对象

> 重审（2026-11-06）：快照门禁清理进纯度放行表（临时目录自清）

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

> 重审（2026-11-04）：文档可达性修复：cc_label 段不再引用不存在路径；endpoint 文档引用本地面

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

> 重审（2026-10-25）：决策/交接/复盘外置：公开面只留模板（ADR-0000）

> 重审（2026-10-25）：跨平台收口：真实路径归一、守护状态读写锁、autostart 原子标记与机器路径短名脱敏

> 重审（2026-10-24）：夜间收口：Rust worker 安全、投稿配额、元数据、schema 与 postmortem 跨平台回执路径修复后按新输入重绑

> 重审（2026-10-24）：CI 并发锁、Gitee 诊断与 ADR-0008 改变 verify/脚本字节；重审理由：相应测试与冻结链已同步

> 重审（2026-10-23）：OTLP ID 判据与合作一致性稳定性修正：traceId/spanId 定长 hex，缺失真源诊断去 OS errno

> 重审（2026-10-23）：I/O/内存/IPC 审计整改：RepoIndex、缓存新鲜度、ISO/信任/协议防护

> 重审（2026-10-23）：Rust 快线加速收口：新增常驻 worker / PyO3 原语 / Rayon 解析并行与 code_metrics 接线；被审判据语义未变，digest 随实现同步

> 重审（2026-10-22）：CI 三刀合入后重绑（诊断目录绝对化/fetch-tags/wasm skip）

> 重审（2026-10-22）：H1：nf verify 仓库信任门（重冻）

> 重审（2026-10-22）：S1：scratch GC 只删 nf-<12hex> + 根标记（重冻）

> 重审（2026-10-22）：R2：MCP 内部错误脱敏（重冻·修订）

> 重审（2026-10-22）：R2：MCP 内部错误脱敏（重冻）

> 重审（2026-10-22）：测试执行器、进程原子与 Windows shell 解析修复后重算代码度量基线与角色投影；既有审计结论不变

> 重审（2026-10-21）：1.0.5 收口 1

> 重审（2026-10-20）：release 1.0.4 1

> 重审（2026-10-20）：repo hygiene: junk dirs removed, LF normalized

> 重审（2026-10-20）：version governance + daemon leak fix

> 重审（2026-10-20）：D 盘迁移：跨盘 relpath 修复（nf.py 展示面 + trust_boundary 用例）

> 重审（2026-10-19）：check39 挂载五分钟入口判据（docs/quickstart.md ↔ scripts/quickstart_check.sh），verify.sh 结构性新增子判据

> 重审（2026-10-19）：CRLF 归一后派生面重算：被审承重件 digest 校准，审计结论未变

> 重审（2026-10-19）：verify.sh 恢复并补 _NF_BG_TESTS_PID 声明

> 重审（2026-10-19）：verify.sh 补 _NF_BG_TESTS_PID 声明（set -u 下 pre-push 钩子炸点）

> 重审（2026-10-19）：nf.py 会话落点放行 .rivet（受限环境唯一可写临时区）

> 重审（2026-10-19）：EOL 归一 + 译件重签

> 重审（2026-10-19）：verify.sh 诊断目录/临时变量修复后重绑

> 重审（2026-10-19）：诊断目录兜底：TMPDIR/仓库内 .rivet/tmp

> 重审（2026-10-19）：full 重叠回退（实测更慢且内容面互扰）

> 重审（2026-10-19）：full 档也重叠 + 单分片内层线程按核数

> 重审（2026-10-19）：knowledge_order_read 去 annotation 重叠，补 filtered-order/count；tdqs 两次 4.9、全部工具 >=4.9

> 重审（2026-10-18）：工具名归一：6 个旧名 -> _list/_search/_read；旧名 alias；官方 tdqs 4.9 两次

> 重审（2026-10-18）：动态队列 + 常驻集收敛 + 分片上限 16

> 重审（2026-10-18）：重叠范围收窄到 quick

> 重审（2026-10-18）：TDQS 最终 4.8-4.9：补 local-only/no-auth、no offset、exact package、no pagination；12 工具均 >=4.8

> 重审（2026-10-18）：knowledge_order：分段 + no auth/network/rate/writes；本地 v4-pro 4.8

> 重审（2026-10-18）：quick 档测试与静态 check 重叠执行

> 重审（2026-10-18）：asset_read：删除 outputSchema 的 found（无匹配为错误），2 参数 schema 一致；本地 TDQS 4.8/4.9

> 重审（2026-10-18）：矩阵化落地后重绑一致性面

> 重审（2026-10-18）：CI 门禁矩阵化（32 片）

> 重审（2026-10-18）：TDQS lint：修复 4 个 titleIsMeaningful=false；asset_read 100 词标准版

> 重审（2026-10-18）：asset_read 第五轮：按 TDQS 50-100 词上限压到 100，保留 5 段与输出/参数/限制

> 重审（2026-10-18）：asset_read 第四轮：109 词 5 段 + 输出形状 + package 交互

> 重审（2026-10-18）：asset_read：补 package 只缩文件集不改 key 匹配（参数交互）

> 重审（2026-10-18）：asset_read 第四轮：恢复段落结构（5 段），目标 Conciseness 5

> 重审（2026-10-18）：asset_read 第三轮：84→74 词，压缩替代方案括号

> 重审（2026-10-18）：P3：缓存写走 atomic_write（脚本面纪律）

> 重审（2026-10-18）：asset_read 目标 5：再压到约 91 词，补 no glob/regex/fuzzy + package directory 语义

> 重审（2026-10-18）：asset_read 描述再压缩：去示例、缩短匹配句中句

> 重审（2026-10-18）：Glama 逐工具精修：asset_read 明确 key/package 意图与 when-not-use，去重只读尾句

> 重审（2026-10-18）：P3：缓存脚本去掉删除面（保 Rust 快线 purity 口径一致）

> 重审（2026-10-18）：Glama TDQS：删除 12 工具重复只读尾句，改显式 when-not-use；保留错误/空结果/扫描行为

> 重审（2026-10-18）：P2：分片数按核数自适应

> 重审（2026-10-18）：Glama coherence：新增 pattern_ls/asset_ls；asset_read 兼容别名；同步 12 工具面

> 重审（2026-10-18）：Glama coherence：asset_read 兼容别名说明（中/英/日）

> 重审（2026-10-18）：Glama coherence：asset_get→asset_read（旧名兼容别名）+ 协议边界描述；行尾规范为 LF

> 重审（2026-10-18）：Glama coherence：MCP 面 asset_get→asset_read（旧名保留兼容别名）；spec_ls/registry_query 描述边界

> 重审（2026-10-18）：Glama coherence：收紧 spec_ls/registry_query 描述边界；asset_get 说明为协议资产五接口规范名

> 重审（2026-10-18）：P3：判定缓存 + 分层档位（sink 登记）

> 重审（2026-10-18）：P3：分层档位 + 判定缓存 + 受影响测试选择

> 重审（2026-10-18）：P2：check12 分片并行（verify_tests 执行器 + 权重基线）

> 重审（2026-10-17）：步骤5：在场/关键词组收敛到 _decl_check（等价性 15 例逐字节一致）

> 重审（2026-10-17）：步骤4 收口：attest --selfcheck 接线 + 站点/覆盖率分母同步

> 重审（2026-10-17）：步骤4：新增 check41/42（构建隔离 + 不可伪造 provenance）与对应判据模块

> 重审（2026-10-17）：拆聚合门：check32/33/35/36 失败逐条透出（只动 bash 呈现层）

> 重审（2026-10-17）：能力面挂账：assertions.json 增 capability_vocabulary/index + 每条断言 capability

> 重审（2026-10-17）：整批毫秒路径深入：nf verify 增 --jobs（每 check 独立子进程跑 --only N --json，按 check 号排序合并）；机器面增 messages 使并行结果可重放文案；实测 18.6s→6.4s（2.9x）且人读面/机器面与串行逐字节一致；新增 test_verify_parallel_checks 4 条判据（等价+排序+fail-closed）

> 重审（2026-10-17）：门禁提速收口：check39 剪枝定为 target/obj（刻意不剪 bin——实测零收益且可能承载入库脚本）；check39 7.15s→4.06s，差分 6/6

> 重审（2026-10-17）：门禁提速：check39 遍历再剪构建产物目录（target/bin/obj）——engine/rust/target 一处 22454 目录（gitignore），只含产物不含源；实测目录 24712→1949、遍历 4.36s→0.28s（15.5×），判定逐项等价（禁名命中与 desktop/src/ui 在场性一致），差分 6/6 通过；nf verify 冷跑 17.8s→16.3s

> 重审（2026-10-16）：门禁提速（收口）：修 check30 批量化引入的两处路径归一缺陷（git quotepath 非ASCII转义 + Windows glob 反斜杠）——被 test_check30_bump 当场抓出；另打破 gate_engine↔subcheck_cache 模块环（依赖倒置，只回稳定字段字典），并补两处静默兜底理由

> 重审（2026-10-16）：门禁提速：check30 的 127 次 git diff 合并为一次全量调用后按块取（实测 2.016s→0.196s，42 件逐字节等价）；连同 check39 遍历优化，22 条已迁入合计 30.6s→19.1s、nf verify 冷跑 28.7s→17.8s

> 重审（2026-10-16）：门禁提速：check39 遍历由 os.walk 换单遍 os.scandir（同层剪枝 + follow_symlinks=False，省掉每条目一次 lstat 与整棵被排除子树）；实测 10.34s→6.70s，结果集逐字段一致（24712 目录/7221 py），差分 6/6 通过

> 重审（2026-10-16）：子 check 缓存（步骤①）：新增 core/subcheck_cache.py（观测读面+目录项快照+内容寻址，fail-closed）+ gate_faces 增目录列举收集器；实测审计：观测开销 1.4–2.2x，大树遍历 check 命中收益被快照成本吃掉

> 重审（2026-10-16）：L-D 并行结论：默认保持串行（并行结论不稳定：共享守护单例 + 派生面可写），verify_parallel.py 保留为开发侧工具；verify.sh 字节已变，重绑 digest

> 重审（2026-10-16）：L-D 并行收尾：check12 默认按核数并行（上限 16）+ 守护卫生；相关派生面重冻后重绑

> 重审（2026-10-16）：L-D 并行接线：check12 改走 scripts/verify_parallel.py（模块级并行，8 路实测 1255→409 s）+ 守护卫生（只收本次拉起的）；verify.sh 字节已变，重绑 digest

> 重审（2026-10-16）：门禁提速批（续）：拆 gate_native 让引擎回到行数闸门内 + check37 走 runpy 进程内执行，gate_inproc 增 run_script；被审对象字节已变，按本仓流程重绑 digest

> 重审（2026-10-15）：门禁提速批：测试面进程内化（check12 热点）+ 新增 gate_engine/gate_labels 单进程门禁引擎 + 派生基线重冻；被审对象字节已变，按本仓 rebind 流程重绑 digest

> 重审（2026-10-14）：引入 nf audit rebind 命令（core/audit.py + CLI + 顺序纪律 + 两处面收敛）

> 重审（2026-10-14）：引入 nf audit rebind（core/audit.py + CLI + 顺序纪律）：重审并更新 digest 机器化

> 重审（2026-10-14）：引入 nf audit rebind（core/audit.py + CLI）：重审并更新 digest 口径机器化，替换手搓脚本

> 重审（2026-10-14 · 数字资产契约 S 档：包自述对账 / Frictionless 导出 / 可移植 schema）：被审对象随本波改动（组合包 INDEX 补登 SYSTEM_CARD 契约 / receipts 锚定面续扩 / CHANGELOG 条目），subjects 依「重审并更新 digest」机械重绑；既有结论不变，不主张新的语义审计。


> 重审（2026-10-14 · 核心文档改名/路径迁移）：被审对象随本波改名或引用替换而变，subjects 依「重审并更新 digest」机械重绑；本轮不主张新的语义审计。

> 重审（2026-10-13 · 投稿面整体架构对齐）：被审对象随本轮改动（issue 模板 / INDEX 须知 / intake.json submission 段 / verify.sh check34 接线）而变，subjects 依「重审并更新 digest」处置。本次为**机械重绑**（同 §15 约定）——本轮不主张新的语义审计，只把既有结论重新绑定到新对象。

> 重审（2026-10-13 · 核心语义通用化）：被审对象 verify.sh 随本波改动（check4/check5 判据键集由「认知/白描」泛化为「可见性/profile」），subjects 依「重审并更新 digest」处置；本轮为**机械重绑**，不主张新的语义审计，既有结论不变。

> 重审（2026-10-13 · 投稿面整体架构对齐）：被审对象随本轮改动（issue 模板 / INDEX 须知 / intake.json submission 段 / verify.sh check34 接线）而变，subjects 依「重审并更新 digest」处置。本次为**机械重绑**（同 §15 约定）——本轮不主张新的语义审计，只把既有结论重新绑定到新对象。

> 重审（2026-10-11 · §15 审计修复波）：被审对象随修复波改动，subjects 依「重审并更新 digest」处置。本次为**机械重绑**（作者裁定 A）：修复波本身带判据与全量测试证据（doctor 17/17、四棘轮与基线相等、分块全量测试除本项外全绿），非新的语义审计。

> 签收位：本件**未填 `accepted_by`/`accepted_at`**——验收签收属作者动作，执行者不自签。
> subjects = 本波承重件十九件（门禁 / EOL 声明 / 编码卫生 / 互操作导出 / MCP 硬化与帧纪律 / 文档命令面 / 许可表达式门 / 文档分类表 / 端点幂等判据 / sink 登记自洽 / CLI 入口 / 外链巡检重试面 / **外部 schema 校验工具与其取证报告** / 四份对外文档 / 机器入口）；任一件再改，本件结论即失效须重审。

## 一、开工依据（内部差距实证，不含外部论据）

按 STRATEGY §3.3（立项理由不得引用外部、质量论证不得引用外部背书），本波四条开项理由**全部来自仓内实证**（探针脚本 `.rivet/scratch/probe57*.py`，只读）：

1. **承载编码无判据**：全仓文本件/JSON 件此前无 BOM、行尾、键唯一、标识面同形四项检查——实测工作区 6 件被 Windows 侧写成 CRLF（`.gitignore` / `05_资产库/provenance.json` / 两件用户自定义资产 / 两件 E1 外部验证样本），而 `git hash-object` 与 `git rev-parse HEAD:` 逐件比对显示 **git 侧 blob 全为 LF**（漂移只在工作区）；另实测 `protocol/**` 存在重复键的可能性无法被任何门禁看见（无判据即为盲区）。
2. **声明面厚、导出面缺**：8 条服务端点契约 + 43 条事件载荷 + 48 条协议层回执 + 依赖登记面（hard/soft import）都是 NF 形状的 JSON，**无一条能直接喂给 OpenAPI/AsyncAPI/in-toto/SPDX 工具链**（外部读者只能读 NF 自述形状）。
3. **文档命令面无判据**：`driver.json` 只锚住三个指令档；README / ROUTES / 07 导航 / `docs/**` 里写的 `nf <子命令>` 写错时，门禁一条都不会红。
4. **协议边角条款无判据**：JSON-RPC 2.0 §4.2（params 必须结构化）与 §5（id 可判定须回显）在 MCP 运行时**静默放行**——实测 `params="raw"`、`params=[1]`、`id={...}` 三种请求全部按成功返回（错误请求被当成合法请求）。

## 二、清单与判定（162 条）

采集面 = GitHub 标准/规范仓与 awesome 索引 + 搜索引擎检索 + 标准组织公开目录（IETF / W3C / OASIS / ISO-IEC / Unicode / OpenSSF / SPDX / in-toto / CloudEvents 等）。**纪律声明**：外部标准不构成立项理由（禁令一），判定只认仓内实证；逐条台账（含每条的可相似点抽象）留内部档案 `57`，公开侧只落结果。

| 判定 | 条数 | 处置 |
|---|---|---|
| 已具备（不重做） | 74 | 写出 NF 侧实证件（协议件 / core 模块 / check 号），零改动 |
| 部分覆盖 | 18 | 主干已覆盖、边角未落；其中 23 条转成本波吸收 |
| 净吸收已落地 | 26 | 归并 20 项机制（第一轮 10 + 第二轮 4 + 第三轮 2 + 第四轮 4，见 §三） |
| 挂账候选 | 6 | 逐条写明触发条件（透明日志 / CycloneDX / VC 凭证 / C2PA / CID 寻址 / 内容分级——**幂等键、CWE、A2A 已分别由第二/三轮收掉**） |
| 不适面剔除 | 38 | 需运行时、网络服务或模型通道，或与「不产没人消费的东西」冲突（含以外部框架作判据的条目） |

## 三、本波交付（四项机制 + 一个入口 + 两份文档）

| 类 | 件 | 要点 |
|---|---|---|
| 机制 | `core/text_hygiene.py` + check33 第 9 面 | RFC 3629 / RFC 8259 §4 / RFC 7493 / UAX #15 / UTS #39 五条判据一次落地：UTF-8 严格可解码、无 BOM、行尾 LF、JSON 键唯一、标识面 NFC + 字符集（ASCII + CJK 汉字 + `$` 保留键前缀）；每条违规带修复指引 |
| 机制 | 仓库根 `.gitattributes` | `* text=auto eol=lf` + 二进制面显式声明（属性优先于 `core.autocrlf`，任何平台检出即 LF）；同门判据「声明在位」——EOL 纪律须有落点 |
| 机制 | `core/interop_export.py` + check33 第 10 面 | 纯派生四件：OpenAPI 3.1（8 端点 + NfError + RFC 9457 映射）、AsyncAPI 3.0（43 通道 + CloudEvents 属性）、in-toto Statement v1（48 subject + sha256）、SPDX 2.3 SBOM（4 包）；门禁判覆盖完整 + 形状合法 + 两次渲染逐字节一致 + 真源缺失 fail-closed |
| 机制 | `prose_lint.command_face` + check33 第 12 面 | 文档命令面 ↔ CLI 注册表 / MCP `TOOL_DEFS` 一致性；只判「当作命令呈现」的片段（行内代码 + 围栏块），不误伤散文 |
| 机制 | `core/mcp_runtime.py` 硬化 + check33 第 11 面 | JSON-RPC 2.0 §4.2：params 原始类型 → `-32600`、数组 → `-32602`；§4：id 须字符串/数字/null；§5：id 可判定则回显（`_err_at`） |
| 入口 | `scripts/nf.py interop`（`--list/--check/--kind/--out`） | 四种导出形状统一入口；`--check` 走门禁 |
| 文档 | `docs/interop.md`（how-to）· `docs/text-hygiene.md`（reference） | 入 `doc_hygiene` 三表（DOC_KINDS / REQUIRED_DOCS / INSTRUCTION_DOCS），头部标记与「最后更新」位齐 |
| 机制（第二轮） | `mcp_runtime.encode_message` + check33 第 13 面 | stdio 帧纪律（NDJSON 口径）：一条消息一行 + `U+2028`/`U+2029`/`U+0085` 行边界陷阱转义 + 通知不写行 |
| 机制（第二轮） | `protocol/endpoint_contract.json` 幂等面 + `endpoint.scan` 判据 | RFC 9110 §9.2.2：默认幂等 + `idempotency_exceptions`（`bench.evaluate` → 幂等键 required）；未声明幂等语义即 FAIL；派生面 `x-nf-idempotency` |
| 机制（第二轮） | `purity_scan` R6 自洽面 | 每条 sink 带 CWE 对齐（CWE-78/95/470/502）+ `SINK_ALLOW` 放行键须指向已登记 sink |
| 机制（第二轮） | `scripts/check_external_links.py` 退避重试 | `is_transient` / `retry_after_seconds` / `probe_with_retry`（只对瞬态重试、退避翻倍、尊重 Retry-After、4xx 一次定性）+ `--retries/--backoff` |
| 机制（第三轮） | `interop_export.slsa_provenance`（`nf interop --kind slsa`） | SLSA Provenance v1：本地门禁口径（`buildType` 自定义型别 + 版本头/基线句作外部参数 + 48 subject）；**「不构成 SLSA 等级声明」注记为门禁判据** |

> **自审发现并当场修掉的真缺陷（记档）**：SLSA 派生面首版把基线句读自 `protocol/score_baseline.json`——
> 该文件只有 `score/signals/metrics`，**没有 check 数 / PASS 数**，于是产出 `check1-0 PASS=0` 的
> 假基线（"看起来有条目、其实是 0"）。根因 = 参数源选错（拿了分数台账当基线真源）。
> 修法：改用 `core.quality_baseline.EXPECTED_CHECKS/EXPECTED_PASS`（基线句真源），
> 并新增门禁判据——基线句非法、为 0、或与 `quality_baseline` 期望值不一致即 FAIL。
> 实测修正后为 `check1-37 PASS=61`；`test_interop_export` 增断言钉住两处同源。
| 机制（第三轮） | `interop_export.a2a_agent_card`（`nf interop --kind a2a`） | A2A Agent Card：skills = 端点契约投影（8 条），`streaming` 由契约推出，未实装须显式注记 |
| 机制（第三轮） | `mcp_runtime.uri_template_issue` / `template_matches` + check33 第 13 面扩 | RFC 6570 一级子集 + **模板⇄真实 uri 覆盖**（5 模板合法、390 条真实 uri 零未覆盖） |
| 机制（第四轮） | `license_gate.expression_issue` | SPDX 许可表达式词法判定（AND/OR/WITH/括号/`+`/LicenseRef + 运算符位置与缺操作数） |
| 机制（第四轮） | `text_hygiene.semver_issue` + 域包 version 面 | SemVer 2.0.0 词法（前导零 / 缺段 / 空预发布段），7 个域包版本位在扫；资产自由槽版本边界写明 |
| 机制（第四轮） | `text_hygiene.VALUE_SOURCES` + `_resolve` | 标识**值**面词法（registry / vocabularies / provenance，95 个值）——堵「键查值不查」的同形后门 |
| 机制（第四轮） | `interop_export.prov_document`（`nf interop --kind prov`） | PROV-O 图：59 节点（53 实体 / 3 活动 / 3 代理），空面如实为空；门禁判节点唯一 + 关系在册 + 资产全覆盖 |
| 机制（第四轮收口） | `scripts/check_interop_schemas.py` + `results/interop-schema-validation.md` | **外部权威校验**（非门禁·联网）：openapi / asyncapi / sbom 三面过官方 meta-schema；slsa / intoto / a2a 官方无 JSON Schema → `no-schema` 如实记；prov 本机取不到 → `unavailable`。**外部校验抓出两处真缺陷并修复**：SBOM `created` 缺失（SPDX 2.3 必填）→ 取仓内声明日期最大值（非墙钟）；`documentComment` 不在词表 → 根级 `comment` |
| 测试 | 单测新增 59 例（总 940 例全绿） | 编码卫生 14 / 互操作 18 / 许可表达式 3 / 外部校验工具 5 / JSON-RPC 结构与帧纪律 7 / 文档命令面 3 / 端点幂等 1 / CWE 自洽 3 / 退避重试 3 / 资源模板 2 |

## 四、门禁与验收（实测）

| 判据 | 结果 |
|---|---|
| `bash verify.sh` | **PASS=61 · WARN=0 · FAIL=0**（check1-37 不变——语义全部并入 check33，符合 ADR-0002「门禁不注水」） |
| `python -m unittest discover -s desktop/tests -q` | **940 例全绿**（本波新增 59 例，分布见 §三末行） |
| 本波新模块覆盖率（`coverage` 实测） | `interop_export` 90% · `text_hygiene` 95% · `license_gate` 95%（合计 92%） |
| `python -m ruff check .` · `python -m compileall -q desktop/src scripts` | 零违规（All checks passed） |
| `nf doctor` | 16/16 通过（含「基线自描述一致 v2.27 · check1-37 PASS=61」） |
| `nf conformance` | conformant 27/27（报告已重写并重签） |
| `nf receipts` | 48 件逐条折叠到根，根与实时重算一致（`protocol/RECEIPTS.json` 重签） |
| `nf approve --verify` | 内容绑定批准有效（`protocol/approvals/protocol__conformance_report.json.json` 重批准） |
| `nf interop --check` | 绿（7 面：8 端点 / 43 通道 / 48 subject / 4 包 / 48 SLSA subject / 8 skills / 59 PROV 节点） |
| 编码卫生 | 580 文本件 / 65 JSON / 6634 键 · BOM 0 · CRLF 0 · 违规 0 |
| 文档命令面 | 64 文档 / 167 处命令提及 · 漂移 0（文档面含本波新增的两份对外文档） |

## 五、遗留与不宣称

1. **挂账 6 条**（透明日志 / CycloneDX / W3C VC / C2PA / CID 寻址 / 内容分级）——每条写明触发条件，不排期、不预设；幂等键、CWE 编码、A2A 卡片三条已分别由第二 / 第三轮收掉。
2. **导出面不入仓**：`nf interop` 输出走 stdout 或 `--out`，**不在 `protocol/generated/` 落盘**——落盘会扩张 `protocol/` 登记面（normative / 回执覆盖面）而无消费方；需要归档时由使用者显式 `--out`。
3. **行尾整改只做声明与判据**：未改任何文件内容（逐件 blob 哈希核验）；工作区漂移由 `.gitattributes` 属性在检出层消除。
4. **JSON-RPC 批量请求面**：仍按 `-32600` 拒绝（MCP 不要求批量；本运行时只做单消息），属**已知边界**而非缺口——若将来需要，按 §4 补数组应答语义。
5. **外部实测线仍封存**（STRATEGY §四封闭式发育期）：本波不含任何外部实测；E1/E2/E3 与 B1 通道维持发布后回填口径。
6. **清单数字以内部台账为准**：162 条逐条台账（含每条可相似点）留 `.rivet/private_archive/57_*`，公开仓只承载本件的判定分布与机制结论。
7. **采集面如实记档**：GitHub API 元数据（24 仓）+ RFC Editor 官方索引（8995 条解析，逐编号核对 28 条 RFC 标题）+ 规范原文取样落 `.rivet/private_archive/57_采集回执_GitHub与检索.md`；本轮**检索通道**（DuckDuckGo HTML/Lite、Wikipedia API）在本机网络口径下超时，标准在场性改由 GitHub 元数据与 RFC 原文回执承担——**不把「搜不到」当「不存在」**（见采集回执 §三口径说明）。
8. **退避重试仍是「非门禁工具面」**：外链巡检不进 verify 基线（STRATEGY 的静态可复现红线），重试只提升巡检的定性准确度，不改变门禁口径。
9. **本机网络口径实测（如实记）**：外链巡检 `--fetch` 在**本机**探测 20 条取样 → 失败 11 条，失败集中在 `github.com` / `raw.githubusercontent.com`（`URLError` / `TimeoutError`），而 `api.github.com` 与 `spec.openapis.org` / `rfc-editor.org` 可达——即**本机出口对部分 GitHub 域名不通**，不是链接死了（同一批 URL 在 CI 侧由 weekly workflow 复核）。附带一条自曝：**默认重试（2 次）会让不可达域的探测最坏耗时 ≈ 单条 34s**（10s 超时 ×3 + 退避 1.5/3s），30 条取样本机跑了 9 分钟仍未收口——受限网络下建议 `--retries 0 --timeout 4`（已实测 20 条 77s 收口）。这条写在这里而不是写进工具默认值：**重试是给瞬态故障的**，把默认值调小会削弱它对抖动的价值；取舍交给调用方。
