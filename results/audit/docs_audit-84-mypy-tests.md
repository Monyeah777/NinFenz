---
id: AUD-0036
title: 类型收敛扩面到 desktop/tests（66 条清零，27 文件）
date: 2026-10-05
scope: 作者指令「按 rivet 62 计划执行（除外部）」——62 计划 §三·①「存量复杂度/类型分批收敛」；承接 AUD-0034/0035。开工依据为内部实测（mypy desktop/tests 错误条数 66）。
verdict: pass
auditor: 本轮执行者
subjects:
  - desktop/tests/test_write_flag_gate.py:55914eb19cbb66d306847ed995113ecfa41e5fee39d74a1042d20ea6dd86ae8a
  - desktop/tests/test_verification_cards.py:f4486f2683676e0b9094eaad6a7a4d20c424c9e07bb101e3692a90b6d5828492
  - desktop/tests/test_serve_default.py:4a4d19c399ba06f70d8c7153a8d23dd29c3330466df1c0e86434b9500d00a65c
  - desktop/tests/test_selfcontained_rebuild.py:2f391dd03653abf90e291d2f49c6559f2ca83b99f17635fc21c019afd272c023
  - desktop/tests/test_rust_fastlane.py:923310da02f3431bec680d4c7d1d06317c15b1cc9a7a98da19b626b5ab44f831
  - desktop/tests/test_quant_domain_package.py:e11700ea8f52a9d2a3c39838923f9264a099aa0997ce5e6890a9a96e65bc1709
  - desktop/tests/test_mcp_write_freedom.py:1d9b81ece139cb54946d3466e07600e16ac772f91136c4feb51647efd2c9c92d
  - desktop/tests/test_mcp_runtime.py:57d52f160de6651f94d61014e2f3d027ea51ccfce04bcbf6b3982373003b62e9
  - desktop/tests/test_live_doc_counts.py:5559c486dcf34b148038202e1c1cb58107385444764ed7050fefb0ee1e53985d
  - desktop/tests/test_layer_model.py:8cea98de879a4bdf795f95afff9c8fa9a7675ebac227018b7b7694a158bfd69c
  - desktop/tests/test_knowledge_sig.py:a361079786e445b1bfa2679c66e2ba182b366e3642c81520f54f2d869c363347
  - desktop/tests/test_judgement_coverage.py:bb21510529d3b2f1e25e0ba35bfb9c6f1fe71fd5cb535b73880654b1d38866da
  - desktop/tests/test_judge_references.py:7c5fd95cc08ce931b5847c013f6b3f9022beaea3c8d36127f1824d5e80acbeea
  - desktop/tests/test_intake_gate.py:3e8194a591f8cc6a363ee6b8bd67e8fdd3fed1314d2ea156cc0e9e93321178f7
  - desktop/tests/test_import_injection.py:b576a9c4ade045b686a888f0dd5c3fd8b46788bbcf9fbdc71b195d983f50b84b
  - desktop/tests/test_gap_review.py:abd7d8b73356ac7da02c62ce6f0c2c51a20cd26755253e0817d93751eab845a0
  - desktop/tests/test_explain_coverage.py:015b68d9207bfe43ff9669a3ea488b070bce3cd10efc96de7ee0aa12796264d6
  - desktop/tests/test_doc_reachability.py:df3183d6b4973a3a4b817de4d5859d338b7a459878c1985aa075aae907849ded
  - desktop/tests/test_dead_code.py:7dea7cfecada1a601a49646ead05bdfab59665c8739c768fa3cbccf131fa494a
  - desktop/tests/test_daemon_parity.py:e22c8cd124901476720069544684962cc2e646c71e3ccb30f980bf26c586704c
  - desktop/tests/test_concept_graph_gate.py:2a44468a58648d05497f14e25b782d2e2e55143900b1b19e9ecb18a8e3335c57
  - desktop/tests/test_commit_msg.py:b4dda2ec6229fdad0e94a9473f07dfb4d7766e1f35f9495ee3e126be6b4c5fcc
  - desktop/tests/test_cli_json_face.py:ab83d023dd24854cab36ffd0589355a24504d26d3757ee3197d8535fd39eeeef
  - desktop/tests/test_ccv3_adapter.py:22242c4ff06220fe095802a2762773ba5a0545e71166d515c86ea3af5eaf2de2
  - desktop/tests/test_ai_domain_closure.py:f9ec87c5c53daa811f443ec207fe6190c48039f24228c8d7af1b9873d6805bba
  - desktop/tests/test_terminal.py:a78828866096bd59d832c97bdad74e37dce2b9e60168b25cba387cde6dcb9963
  - desktop/tests/test_nf_cli.py:e0038a34e4a716435c04b1ba53d830feed16e996da0abe3cad414f52324afcf6
---
> 重审（2027-01-02）：已批准对象逐字节迁移至 5242f207 基线；双快照迁移回放 46/46、专项 25/25，未执行真实外部模型实验。仅更新相同 SHA 对象，不签收发布。

> 重审（2027-01-02）：W0 基线收口：TSA 夹具/CQ shell 解析/覆盖补测后重绑（2027-01-01）

> 重审（2027-01-01）：门禁收口：rust parity/CQ 指纹修复后重绑（2027-01-01）

> 重审（2026-12-31）：CI 门禁收口：terminal 测试类结构恢复后重绑（2026-12-31）

> 重审（2026-12-31）：CI 门禁收口：terminal 判据取实际门面后重绑（2026-12-31）

> 重审（2026-12-31）：CI 门禁收口：terminal 判据 reload 修复后重绑（2026-12-31）

> 重审（2026-12-31）：CI 门禁收口：CQ 指纹稳定化/第三方声明/MCP 判据修复后重绑（2026-12-31）

> 重审（2026-12-31）：CI 门禁收口：契约测试与文档数字修复后重绑（2026-12-31）

> 重审（2026-12-31）：CI 门禁收口：风格/导入整理后重绑（2026-12-31）

> 重审（2026-12-31）：CI 门禁收口：命令迁出/原子写/权重基线后重绑（2026-12-31）

> 重审（2026-12-31）：CI 门禁收口：夹具 LF 修复后重绑（2026-12-31）

> 重审（2026-12-31）：CI 门禁收口：纯度 raise 指引/风格换行后重算重绑（2026-12-31）

> 重审（2026-12-31）：CI 门禁收口：trust 默认根/纯度扫描/CLI 源面重构后重算重绑（2026-12-31）

> 重审（2026-12-14）：U-017 收尾 R5c：dead-code 豁免登记与引擎重建后重绑

> 重审（2026-12-14）：2026-12-14 收口重绑

> 重审（2026-12-14）：2026-12-14 并发改动后重绑对象摘要

> 重审（2026-12-14）：U-019：decide 抽出；两个旗标判据均纳入 nf_commands

> 重审（2026-12-14）：U-013：review 抽出；nf_cli 旗标面纳入 nf_commands

> 重审（2026-12-14）：U-003：CLI 子命令补 description，P03 退役测试改 skip

> 重审（2026-12-13）：文档可达性清理：01 示例换真实路径、ai-menu 换馆藏样本、app 架构文档路径修正；退役 P03 历史文档登记豁免

> 重审（2026-12-13）：去小说化 W1-W3：删包/语料替换/文档与 CLI 中性化；payload 死注册与 TUI 投影修复；判据行为未变

> 重审（2026-12-13）：去叙事样本包：文档与门禁脚本改动后机械重绑

> 重审（2026-12-13）：契约/引擎/出口批：02 §8 包路径与管线、Rust 快线 allowlist 测试与文档计数、site 页面/工具计数；判据行为未变

> 重审（2026-12-13）：文档计数与链接修正（verify.sh 注释 42→57、01/02 接口与判据映射、README/docs 死链）；判据行为未变

> 重审（2026-11-29）：0.4 P0/P1 落地（graph/2 与 plan/2 契约、assemble-run/resume/rollback/inspect 执行器、MCP ops 面）后机械重审；判据未改，仅对象摘要变化

> 重审（2026-11-28）：0.3.7-preview.1 直装发布：合并 origin/main 后对象字节变化，机械重绑

> 重审（2026-11-09）：合并后重算生成物

> 重审（2026-11-09）：冻结链

> 重审（2026-11-08）：cog calibrate CLI（可靠性表出口）

> 重审（2026-11-08）：全量门禁收口：json_doc/atomic_write/面判别键/dead-code/静默跳过/路径旗标/ingress 接线

> 重审（2026-11-07）：门禁修：silent-skip 理由 / 两个文本参数登记 / --mode 复核

> 重审（2026-11-07）：nf evidence batch（目录逐件复验，整批不可用即失败）

> 重审（2026-11-06）：Rust 侧 SINK_ALLOW 同步 + 陈旧二进制守卫 + 漂移判据

> 重审（2026-11-06）：哨兵修复收口（重绑）

> 重审（2026-11-06）：快照内只判 HEAD（脏树信号仅用于活树）+ 取消不崩

> 重审（2026-11-06）：cc_label PNG iTXt 载体（可读回/不改像素/CRC 合法）

> 重审（2026-11-05）：cc_label sidecar 回退（nf-label-sidecar/1，绑定对象摘要）

> 重审（2026-11-05）：cc_label 声明层（nf-label/1 IR）+ 供应链核对进发布结论

> 重审（2026-11-04）：check12 修复波：JSON 面登记 / json_doc 收敛 / Rust 回执去重同步 / 基准 JSON 纯净

> 重审（2026-10-30）：新增契约级 Git 演进时间线；结构化 Markdown YAML 字段与 JSON schema 差异纳入影响度

> 重审（2026-10-30）：全仓审计口径复核：显式 legacy 清单、subjects 根内解析、Path 参数闸门、惰性导入与 manifest 可复算

> 重审（2026-10-29）：CLI 命令树无损分组、meta-cockpit 接线与恢复分支全量验证后重绑；既有结论不变

> 重审（2026-10-29）：恢复分支全量验证：接线 meta-cockpit 公共模块、清理零引用、修复 ReDoS/CLI 闸门/公开文档路径后重绑；既有结论不变

> 重审（2026-10-25）：决策/交接/复盘外置：公开面只留模板（ADR-0000）

> 重审（2026-10-24）：CI 跨平台稳定性修复：角色投影只认 Git 跟踪面、报告路径脱敏、ReDoS 负例与 GUIDANCE 豁免判据同步，重审当前测试与门禁对象。

> 重审（2026-10-24）：2026-10-24 投稿写面收口：Gitee 改为作者白名单，加入日配额与跨平台空目录占位，重绑投影响应文件

> 重审（2026-10-23）：A 类跨平台修复（尾点占位/盘符路径）后重绑

> 重审（2026-10-23）：Rust 快线加速收口：新增常驻 worker / PyO3 原语 / Rayon 解析并行与 code_metrics 接线；被审判据语义未变，digest 随实现同步

> 重审（2026-10-22）：R2：MCP 内部错误脱敏（重冻·修订）

> 重审（2026-10-22）：R2：MCP 内部错误脱敏（重冻）

> 重审（2026-10-22）：基线修复：契约面只认仓库件 + doc 可达性 worktree-aware（重冻）

> 重审（2026-10-21）：rating_decided 1

> 重审（2026-10-20）：hygiene + version governance

> 重审（2026-10-20）：repo hygiene: junk dirs removed, LF normalized

> 重审（2026-10-20）：version governance + daemon leak fix

> 重审（2026-10-19）：干净树重冻；修正外部 WIP 污染（AUD-0036 subject 从 WIP 版 0d431643 回到干净版 ad0bab51）

> 重审（2026-10-19）：gate_labels 真值缓存指纹 + heredoc 修复

> 重审（2026-10-19）：重测试再切分（机器面 16 片 / JSON 面 4 片）+ 内层线程 8/jobs

> 重审（2026-10-18）：工具名归一：6 个旧名 -> _list/_search/_read；旧名 alias；官方 tdqs 4.9 两次

> 重审（2026-10-18）：asset_read：删除 outputSchema 的 found（无匹配为错误），2 参数 schema 一致；本地 TDQS 4.8/4.9

> 重审（2026-10-18）：P2：两条全命令面扫描切片化

> 重审（2026-10-18）：P2：判定同根改跨进程比对 + 常驻集去掉 npm payload

> 重审（2026-10-18）：Glama coherence：新增 pattern_ls/asset_ls；asset_read 兼容别名；同步 12 工具面

> 重审（2026-10-18）：Glama coherence：asset_get→asset_read（旧名兼容别名）+ 协议边界描述；行尾规范为 LF

> 重审（2026-10-18）：Glama coherence：MCP 面 asset_get→asset_read（旧名保留兼容别名）；spec_ls/registry_query 描述边界

> 重审（2026-10-18）：Glama coherence：收紧 spec_ls/registry_query 描述边界；asset_get 说明为协议资产五接口规范名

> 重审（2026-10-18）：P2：check12 分片并行（verify_tests 执行器 + 权重基线）

> 重审（2026-10-15）：门禁提速批：测试面进程内化（check12 热点）+ 新增 gate_engine/gate_labels 单进程门禁引擎 + 派生基线重冻；被审对象字节已变，按本仓 rebind 流程重绑 digest

> 重审（2026-10-14）：Rust 快线同步：receipts 固定段 44→54 + verify_report SPECS 30→31（role_coordinates）+ asset_contract 裁定退出原生面

> 重审（2026-10-14）：引入 nf audit rebind 命令（core/audit.py + CLI + 顺序纪律 + 两处面收敛）


> 重审（2026-10-14 · 核心文档改名/路径迁移）：被审对象随本波改名或引用替换而变，subjects 依「重审并更新 digest」机械重绑；本轮不主张新的语义审计。

> 重审（2026-10-11 · §15 审计修复波）：被审对象随修复波改动，subjects 依「重审并更新 digest」处置。本次为**机械重绑**（作者裁定 A）：修复波本身带判据与全量测试证据（doctor 17/17、四棘轮与基线相等、分块全量测试除本项外全绿），非新的语义审计。

> 签收位：本件**未填 `accepted_by`/`accepted_at`**——验收签收属作者动作，执行者不自签。
> subjects 不含派生物；测试文件不在 `code_metrics` 棘轮面，未触发重冻。

## 一、结果

`python -m mypy desktop/tests --ignore-missing-imports` 错误条数 **66 → 0**。至此 **`desktop/src` + `scripts` + `desktop/tests` 全树 0 条**（默认口径）。

## 二、交付（按修法归类）

| 类 | 模块/修法 |
|---|---|
| `module_from_spec` 契约（最大块，约 21 条） | 10 个测试模块补 `assert spec is not None and spec.loader is not None`（typeshed 的 `spec_from_file_location` 返回可空）；含 test_terminal / test_nf_cli / test_commit_msg / test_layer_model 等 |
| 声明/集合显式类型（约 15 条） | `counts`/`found`/`params`/`args`/`_CACHE`/`_PRESET_STATE`/`_REPORT`/`KNOWN_EXTERNAL`/`NAMED_COUNTS`/`REVIEWED_UNREFERENCED` 等标注 |
| 类级夹具属性 | test_doc_reachability（`commands: set` / `tops: set` 类级声明）、test_daemon_parity（`doc: dict`）——mypy 不认 `setUpClass` 里的 `cls.x = ...` |
| 可空契约 | test_judgement_coverage（`schema: Optional[str]`）、test_intake_gate（`doc`/`index_text` Optional）、test_ccv3_adapter（`body` 拆原始值） |
| 跨平台/属性 | test_knowledge_sig（`os.sys`→`import sys`）、test_mcp_runtime（FakeIn 覆写只读 `buffer`，单点 `# type: ignore[misc]`） |
| **重名测试（真缺陷）** | `test_gap_review.ReviewLimitTest` 有两个同名 `test_limit_zero_means_all_rows`——**后者遮蔽前者，前者从未执行**；第二个按其实体改为 `test_limit_two_caps_rows`，两例自此都会跑 |

## 三、验收证据（本机实测）

- `mypy desktop/tests` 错误条数 **66 → 0**。
- `python scripts/code_metrics.py` → 通过（测试文件不在棘轮面）。
- `python scripts/verify_run.py` → **PASS=72 · WARN=0 · FAIL=0**（check12 会全量跑这些测试）。

## 四、遗留与设计偏差

1. 类型线至此覆盖全 Python 树；radon 复杂度面（≥C 319 / ≥D 99）仍未动。
2. `test_gap_review` 的重名是**既有真缺陷**（被遮蔽的用例从未跑），本件只更名、不删任何用例。
3. 62 §三·② 余量与 §二·2 .NET 重冻不在本件范围。

## 五、五维自评

| 维度 | 本波水位 | 说明 |
|---|---|---|
| 静态可核验 | ↑↑ | 全树 mypy 0 条；verify 双绿；顺带恢复一条从未执行的重名用例 |
| 动态可执行 | ↑ | 被遮蔽用例恢复执行 |
| 架构纯度 | → | 只改测试内标注/断言/命名 |
| 资产密度 | → | 不新增内容资产 |
| 文档可执行性 | → | 文档未动 |
