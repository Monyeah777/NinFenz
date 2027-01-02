---
id: AUD-0046
title: 官方核心语义通用化（03/04/05 去叙述、域中立；协议层与门禁同步）
date: 2026-10-13
scope: 作者指令「把管线/模块/资产牵扯到叙述的全部删除，按 NF 定位改成通用，工业级回炉重造」，并确认「语义通用化」方案 A（保留 id、语义通用化）。方法沿用本会话五阶段逆向流程。硬不变量：13 个模块 id、文件路径、事件名、inputs/outputs/interfaces 一律冻结，保 107 社区包依赖闭包不破。机读面逐件等价证明：机器边界逐键相同、contract.schema/pipeline.schema PASS、模块边界签名 digest 不变、world_model slot 仍可寻址。
verdict: pass
auditor: 本轮执行者
subjects:
  - 01_核心协议.md:0a73a2a8fd8318650bd44107bb9aac3e0827a41d8753fe77975596573861159b
  - 02_联动注册表.md:1fac95b7941e2629a120256f7f744e91a97cb0efc3483bd1b7ab7c2801fdbd98
  - 06_Agent执行协议.md:cf7ebd4385fff27e3b5a2f129df35119e0a53f4d9f8946cb1ab27c0465a8856a
  - 07_官方核心出厂与社区预设导航.md:f1aad77f698b4e8cad1cde22020b750aa73e750151c294c6a886cde3f785aadc
  - 03_管线库/P00_通用文档生成管线.md:d02ba569b21ca459a131df465522dc4410585b78dac0412eea16fb10578b348b
  - 03_管线库/P01_标准管线.md:f8548e1c7179b63ab2ce573371e1831c983032be9c6b45214d0d62882b73d1a0
  - 03_管线库/P90_结构装配管线.md:078451643906e9a8a7b16b172b5af8561762258689a3087d3dd82539c30d4090
  - 04_模块库/通用类/M00_数据槽总线.md:a7b8ecab2c1eac96120eb4aae811c1e5b15d2b4c215c2df52a5e6e1fc9118440
  - 04_模块库/通用类/M10_节拍推进.md:5ff248d5843585e5132ae3a6a51c3f600f35cad893c5f8ff55b96d17292f1647
  - 04_模块库/通用类/M23_可见性边界.md:52042fc2c60cbcae33136b3dd5d8829a0ee1b869243c22a338bedf56d60486e6
  - 04_模块库/通用类/M24_规则组合.md:d1e4419c5833caf95d62760fb22704afee2bcd71cd9191cdb2e53734351c422c
  - 04_模块库/通用类/M50_调度器.md:54a544d3d219c7fa03e6aa6217d4aabb08903c52d37823bc0175b6a2c122d9b4
  - 04_模块库/通用类/M80_输出质检门.md:e4bf0cb24a1ed9fab4e12602f38fff1bb4fbd748c58003826ff2741318e599be
  - 04_模块库/事件类/M06_流程状态机.md:926b752844c76852e748334522bd79b5fa90ff38bb83a197db1cfea5442e9edc
  - 04_模块库/事件类/M12_模板检索库.md:542679405444e17a41ddd5ed333022be359a1abc3a3311c1af014fe58ca34fed
  - 04_模块库/事件类/M13_实体交互.md:ceb1e8726acff0cd3951f544e2b9db9b045e72f8b9f8af905c31594ec843f368
  - 04_模块库/事件类/M20_知识条目库.md:cbbaf05a888bc6c7a95714f178dc9ffb9a6ecbb07deadf0738f7b7a284ce489e
  - 04_模块库/事件类/M22_事件编排.md:88863f93695a7e875675cace892ccf11b5f45946bb626f9dff0de0ed16d19857
  - 04_模块库/世界类/M08_环境状态.md:3327f91dd0fb83336c45f0b939a3bde9f58ab3630383d5306f646ffc2dfd8a7d
  - 04_模块库/技术文档类/M90_结构装配.md:8e044fc382f526d15cb972fef07b25c358dc3b46e89bb3e659c9a95059de3750
  - 05_资产库/README.md:2288451b33be5959789f7072a2089acc5b78e92902d4b105e354b0057a281d8f
  - 05_资产库/provenance.json:293d3d3dfd1bf25e0fdeaa32e4b14cc817ed974b4209fda45619c65a1473ab93
  - 05_资产库/用户自定义/README.md:72b90b606c14015a1ec5c6ba2ad47e80ed0ff5ca28de567934974cfa220e3662
  - 05_资产库/用户自定义/STYLE_DNA.md:08d9414ecf85bddc9b5825651c582c726508294aef2fd3cd6fcfcc0edf872d79
  - protocol/asset_keys.json:59d9fcfb03e4da3c21c1b23bc83c2c0518c6e0c94147b3a6aa3915700e2bd33f
  - desktop/src/core/registry.json:1cc885495e202904a896c5fa72bc4457ce33452ea5d3fd7b446200c85f7e8fe0
  - verify.sh:8dddf11624034d151534249bf2abc6d7a52a21ceff961370b1f83c2949faa1e3

---
> 重审（2027-01-02）：B1 定向复审：223 模块、995 字段逐件对比，仅 M93.mode 与 事件:M22.type 从 untyped 收窄为 string；直接发布事件证据一致，159 项受影响测试通过，两实现模块 mypy 零错误、110 管线零 hard；仅重绑本次两受审对象，历史边界等价结论不外推至本次授权收窄。

> 重审（2026-12-14）：2026-12-14 收口重绑

> 重审（2026-12-14）：U-019：trust CRLF 归一 + 并发基线/报告刷新

> 重审（2026-12-14）：check11 改为 Python 台账对账（全 community，无题材硬编码）

> 重审（2026-12-13）：文档可达性清理：01 示例换真实路径、ai-menu 换馆藏样本、app 架构文档路径修正；退役 P03 历史文档登记豁免

> 重审（2026-12-13）：去小说化 W1-W3：删包/语料替换/文档与 CLI 中性化；payload 死注册与 TUI 投影修复；判据行为未变

> 重审（2026-12-13）：去叙事样本包：文档与门禁脚本改动后机械重绑

> 重审（2026-12-13）：去叙事样本包后受影响面重审（README.en / nf.py demo 改为 P01 域中立）

> 重审（2026-12-13）：check7/9/10 改读 protocol/legacy_acl.json（覆盖等价，PASS 计数不变）；新增台账与只读检查脚本

> 重审（2026-12-13）：verify.sh 头注 42→57；馆藏检索探针 雨天→仲裁（按当前语料）；判据语义未变

> 重审（2026-12-13）：契约/引擎/出口批：02 §8 包路径与管线、Rust 快线 allowlist 测试与文档计数、site 页面/工具计数；判据行为未变

> 重审（2026-12-13）：文档计数与链接修正（verify.sh 注释 42→57、01/02 接口与判据映射、README/docs 死链）；判据行为未变

> 重审（2026-11-15）：NF-Final WP-52：新增 protocol/keywords.json、core/keywords.py、docs/keywords.md、test_keywords_contract.py、nf keywords check（命令 80/索引 215）；verify.sh check57 + quality_baseline 57 条/PASS=107；check12 预算 2185→2195（+1.4s CLI 烟测，容量调整）

> 重审（2026-11-15）：NF-Final WP-51：新增 protocol/crosscheck.json、core/crosscheck.py、results/crosscheck/report.json、test_crosscheck_contract.py；verify.sh check56 + quality_baseline 56 条/PASS=105；assembly_runtime 计划/轨迹对齐加固（D-05 修复驱动）

> 重审（2026-11-15）：NF-Final WP-50：新增 protocol/self_scan.json、core/self_scan.py、results/self_audit/S0-S15.json、test_self_scan_contract.py；verify.sh check55 + quality_baseline 55 条/PASS=103；派生面重生成

> 重审（2026-11-15）：NF-Final WP-54 收尾：check54 增补棘轮/基线两条真实断言（total ok 与 PASS=101 对齐）

> 重审（2026-11-15）：NF-Final WP-54：新增 protocol/cq6.json、core/cq6_scorecard.py、results/cq/{cq6_scorecard,cq6_baseline}.json、test_cq6_scorecard.py；verify.sh check54 + quality_baseline 54 条/PASS=101；docs CQ_REPORT CQ6 评分卡 + QUALITY_DEBT QD-09..11；派生面重生成

> 重审（2026-11-15）：NF-Final WP-50 收尾：check53 增加「报告新鲜」断言（total ok 与 PASS=97 对齐）

> 重审（2026-11-15）：NF-Final WP-50：新增 protocol/docs_claims.json、core/docs_claims.py、results/docs_claims_report.json、test_docs_claims_contract.py；verify.sh check53 + quality_baseline 53 条/PASS=97；派生面重生成；CONFORMANCE 过期 PASS=83 修正

> 重审（2026-11-15）：NF-Final WP-44：verify.sh check52（G4 AI 信任面）+ quality_baseline 52 条/PASS=95；派生面全量重生成（验证卡/llms/repo_stats/CONFORMANCE/SELF_AUDIT/interop/README 三语/CHANGELOG/VERSION-MATRIX/能力索引）

> 重审（2026-11-15）：NF-Final WP-33：新增 core/governance_report.py、results/governance/{report,audit}.json、test_governance_report_contract.py；verify.sh check51 + quality_baseline 51 条/PASS=93；派生面重生成

> 重审（2026-11-15）：NF-Final WP-24：新增 core/production_metrics.py、results/production/metrics.json、test_production_metrics_contract.py；verify.sh check50 + quality_baseline 50 条/PASS=91；派生面重生成；independence 注册

> 重审（2026-11-14）：NF-Final WP-13：verify.sh 新增 check43/44（Wiki/Spec），quality_baseline 常数 49/PASS=89、CHECK_LABEL；README/CHANGELOG/VERSION-MATRIX/CONFORMANCE/verification-cards/llms/repo_stats/SELF_AUDIT/interop 重新生成

> 重审（2026-11-14）：NF-Final WP-02 双平面边界 check49：verify.sh 新增 check49（段 D）+ quality_baseline v2.35（47 check / PASS=85），被审对象变更后机械重绑

> 重审（2026-11-14）：WP-15 check45 接线与 G1 收口（机械重绑）

> 重审（2026-11-14）：WP-11 trust bundle 入仓（机械重绑）

> 重审（2026-11-12）：STYLE_DNA 资产顶尖化（读法/机检 + 三式配置纪律 + 示例档语义 + Phase 1/2 标识符口径 + 不越界阈值声明）+ 契约判据 test_style_dna_contract；权重增量重测。本轮为机械重绑。

> 重审（2026-11-12）：05_资产库/用户自定义 README 顶尖化（读法/机检 + 键清单/schema 速览与资产文件对账 + nf-asset 头/台账三方 + 校验面）+ 契约判据 test_user_assets_readme_contract；权重增量重测。本轮为机械重绑。

> 重审（2026-11-12）：05_资产库 README 顶尖化（读法/机检段 + 五接口清单同源 01 §3 + provenance/asset_keys/用户自定义三源覆盖 + 单层货架硬规 + §6 引用映射口径）+ 契约判据 test_asset_library_readme_contract；权重增量重测。本轮为机械重绑。

> 重审（2026-11-12）：M80 输出质检门顶尖化（唯一输出闸 / gate_action 单源 / 8 段判定记录 / 零事件固定节点豁免理由 / 硬门不可关）+ 契约判据 test_module_m80_contract；权重增量重测、边界重冻结。本轮为机械重绑。

> 重审（2026-11-12）：M50 调度器顶尖化（world_model writes 改回 world_slots 在册冻结路径 / 全局调度器 layer·mounts 约定 / 三形态与机读投影口径）+ 契约判据 test_module_m50_contract；权重增量重测、边界重冻结。本轮为机械重绑。

> 重审（2026-11-12）：M24 规则组合顶尖化（零事件+resolve 接口口径 / 不虚构 token 口径 / 依赖面与 02 §4 对账 / I4 配方表边界）+ 契约判据 test_module_m24_contract；权重增量重测、边界重冻结。本轮为机械重绑。

> 重审（2026-11-12）：M23 可见性边界顶尖化（零事件+filter 接口口径 / 依赖面与 02 §4 对账 / 只读纪律 / Phase 2 迁移口径）+ 契约判据 test_module_m23_contract；权重增量重测、边界重冻结。本轮为机械重绑。

> 重审（2026-11-12）：M10 节拍推进顶尖化（outputs 补全为双事件 payload 并集 / io_types 按规则重推 / tick_day 发布订阅对账 / 三形态与 I3·I4 边界）+ 契约判据 test_module_m10_contract；权重增量重测、边界重冻结。本轮为机械重绑。

> 重审（2026-11-12）：M00 数据槽总线顶尖化（纯内部基座豁免依据 / 冻结槽位与 world_slots 对账 / 02 §4 依赖对账）+ 契约判据 test_module_m00_contract；权重增量重测、边界重冻结。本轮为机械重绑。

> 重审（2026-11-12）：M90 结构装配顶尖化（四形态 / 双声明同源 / P90 八层挂载对账 / fail-closed）+ 去叙述词；机械重绑。

> 重审（2026-11-12）：M90 结构装配顶尖化（四形态口径 / 机读块 ⇄ §2 Module 同源 / P90 八层挂载对账 / fail-closed 边界）+ 契约判据 test_module_m90_contract；权重增量重测、边界重冻结。本轮为机械重绑。

> 重审（2026-11-12）：M22 事件编排顶尖化（outputs/payload 补全为 narrative_event 注册字段全集 / 七订阅在册 / inputs 空显式声明 / I3·I4 边界）+ 契约判据 test_module_m22_contract；权重增量重测、边界重冻结。本轮为机械重绑。

> 重审（2026-11-12）：M20 知识条目库顶尖化（零事件+query 接口口径 / 双挂载 P70 active + P00 available 同源 / I3·I4 边界 / query 只读）+ 契约判据 test_module_m20_contract；权重增量重测、边界重冻结。本轮为机械重绑。

> 重审（2026-11-12）：M13 实体交互顶尖化（outputs/payload 补全为 interaction_update 注册字段全集 / 三形态 / I3·I4 边界 / M12 search 接口引用）+ 契约判据 test_module_m13_contract；权重增量重测、边界重冻结。本轮为机械重绑。

> 重审（2026-11-12）：M12 模板检索库顶尖化（零事件模块 interfaces 补全 search / 三形态口径 / I3·I4 只读边界）+ 契约判据 test_module_m12_contract；check12 权重增量重测、模块边界按新契约重冻结。本轮为机械重绑。

> 重审（2026-11-12）：M06 流程状态机顶尖化（机读块 outputs/payload 补全为事件注册表全集 / 三形态口径 / I3·I4 边界 / 事件名在册）+ 契约判据；模块边界签名按新契约重冻结。本轮为机械重绑。

> 重审（2026-11-12）：M08 环境状态模块顶尖化（三形态口径 / I3·I4 边界 / 机读投影口径 / 事件名在册）+ 契约判据 test_module_m08_contract；check12 权重增量实测。本轮为机械重绑。

> 重审（2026-11-12）：P90 结构装配管线顶尖化（读法/机检 + 02 §7.1 同源）+ 去叙述词；本轮为机械重绑。

> 重审（2026-11-12）：P90 结构装配管线顶尖化（读法/机检段 + 02 §7.1 同源判据 + 空行收口）+ 契约判据 test_pipeline_p90_contract；check12 权重增量实测。本轮为机械重绑。

> 重审（2026-11-12）：P01 标准管线顶尖化（读法/机检段 + 三处同源判据 + 空行收口）+ 修 P70 optional 与 02/registry 三处漂移；契约判据 test_pipeline_p01_contract；check12 权重增量实测。本轮为机械重绑。

> 重审（2026-11-12）：P00 管线骨架顶尖化（读法/机检段 + 运行规则空行 + 派生后验收出口）+ 契约判据 test_pipeline_p00_contract；check12 权重增量实测。本轮为机械重绑。

> 重审（2026-11-12）：07 出厂与预设导航顶尖化（读法段 + 节→机检映射 / 7 处标题空行 / AGENT_START 七段描述同源 / 机制段余量 M99 / §7 九项机检映射 + 状态列口径 / 日期同步）+ 契约判据 test_navigation_doc_contract；check12 权重增量实测。本轮为机械重绑。

> 重审（2026-11-12）：06 Agent 执行协议顶尖化（读法段 + 节→机检映射 / §10 标题空行 / RFC Date 与最后更新同步）+ 契约判据 test_execution_protocol_contract；check12 权重增量实测。本轮为机械重绑。

> 重审（2026-11-12）：02 联动注册表顶尖化（读法段 + 节→机检映射 / 7 处标题空行 / 两处跨文件引用精度 / §7 源文切片去 § 形态 / 日期同步）+ 契约判据 test_registry_doc_contract；check12 权重增量实测。本轮为机械重绑。

> 重审（2026-11-12）：01 核心协议顶尖化（读法段 / 机检映射 / 编号桥 / 引用精度）；RFC Date 与最后更新同步为 2026-11-12。本轮为机械重绑。

> 重审（2026-11-12）：01 核心协议顶尖化（读法段 + 节→机检映射表 / 编号桥 / §引用精度 / 末尾分隔线 / 空行收口）+ 契约判据 test_core_protocol_contract；check12 权重增量实测。本轮为机械重绑。

> 重审（2026-10-24）：CI 并发锁、Gitee 诊断与 ADR-0008 改变 verify/脚本字节；重审理由：相应测试与冻结链已同步

> 重审（2026-10-23）：OTLP ID 判据与合作一致性稳定性修正：traceId/spanId 定长 hex，缺失真源诊断去 OS errno

> 重审（2026-10-22）：CI 三刀合入后重绑（诊断目录绝对化/fetch-tags/wasm skip）

> 重审（2026-10-22）：测试执行器、进程原子与 Windows shell 解析修复后重算代码度量基线与角色投影；既有审计结论不变

> 重审（2026-10-19）：check39 挂载五分钟入口判据（docs/quickstart.md ↔ scripts/quickstart_check.sh），verify.sh 结构性新增子判据

> 重审（2026-10-19）：verify.sh 恢复并补 _NF_BG_TESTS_PID 声明

> 重审（2026-10-19）：verify.sh 补 _NF_BG_TESTS_PID 声明（set -u 下 pre-push 钩子炸点）

> 重审（2026-10-19）：EOL 归一 + 译件重签

> 重审（2026-10-19）：verify.sh 诊断目录/临时变量修复后重绑

> 重审（2026-10-19）：诊断目录兜底：TMPDIR/仓库内 .rivet/tmp

> 重审（2026-10-19）：full 重叠回退（实测更慢且内容面互扰）

> 重审（2026-10-19）：full 档也重叠 + 单分片内层线程按核数

> 重审（2026-10-18）：动态队列 + 常驻集收敛 + 分片上限 16

> 重审（2026-10-18）：重叠范围收窄到 quick

> 重审（2026-10-18）：quick 档测试与静态 check 重叠执行

> 重审（2026-10-18）：asset_read 第五轮：按 TDQS 50-100 词上限压到 100，保留 5 段与输出/参数/限制

> 重审（2026-10-18）：P2：分片数按核数自适应

> 重审（2026-10-18）：P3：分层档位 + 判定缓存 + 受影响测试选择

> 重审（2026-10-18）：P2：check12 分片并行（verify_tests 执行器 + 权重基线）

> 重审（2026-10-17）：步骤5：在场/关键词组收敛到 _decl_check（等价性 15 例逐字节一致）

> 重审（2026-10-17）：步骤4：新增 check41/42（构建隔离 + 不可伪造 provenance）与对应判据模块

> 重审（2026-10-17）：拆聚合门：check32/33/35/36 失败逐条透出（只动 bash 呈现层）

> 重审（2026-10-17）：门禁提速收口：check39 剪枝定为 target/obj（刻意不剪 bin——实测零收益且可能承载入库脚本）；check39 7.15s→4.06s，差分 6/6

> 重审（2026-10-17）：门禁提速：check39 遍历再剪构建产物目录（target/bin/obj）——engine/rust/target 一处 22454 目录（gitignore），只含产物不含源；实测目录 24712→1949、遍历 4.36s→0.28s（15.5×），判定逐项等价（禁名命中与 desktop/src/ui 在场性一致），差分 6/6 通过；nf verify 冷跑 17.8s→16.3s

> 重审（2026-10-16）：门禁提速（收口）：修 check30 批量化引入的两处路径归一缺陷（git quotepath 非ASCII转义 + Windows glob 反斜杠）——被 test_check30_bump 当场抓出；另打破 gate_engine↔subcheck_cache 模块环（依赖倒置，只回稳定字段字典），并补两处静默兜底理由

> 重审（2026-10-16）：门禁提速：check30 的 127 次 git diff 合并为一次全量调用后按块取（实测 2.016s→0.196s，42 件逐字节等价）；连同 check39 遍历优化，22 条已迁入合计 30.6s→19.1s、nf verify 冷跑 28.7s→17.8s

> 重审（2026-10-16）：门禁提速：check39 遍历由 os.walk 换单遍 os.scandir（同层剪枝 + follow_symlinks=False，省掉每条目一次 lstat 与整棵被排除子树）；实测 10.34s→6.70s，结果集逐字段一致（24712 目录/7221 py），差分 6/6 通过

> 重审（2026-10-16）：L-D 并行结论：默认保持串行（并行结论不稳定：共享守护单例 + 派生面可写），verify_parallel.py 保留为开发侧工具；verify.sh 字节已变，重绑 digest

> 重审（2026-10-16）：L-D 并行收尾：check12 默认按核数并行（上限 16）+ 守护卫生；相关派生面重冻后重绑

> 重审（2026-10-16）：L-D 并行接线：check12 改走 scripts/verify_parallel.py（模块级并行，8 路实测 1255→409 s）+ 守护卫生（只收本次拉起的）；verify.sh 字节已变，重绑 digest


> 重审（2026-10-14 · 核心文档改名/路径迁移）：被审对象随本波改名或引用替换而变，subjects 依「重审并更新 digest」机械重绑；本轮不主张新的语义审计。

## 一、做了什么

- **04_模块库 13/13 语义通用化**：M00 数据槽总线 / 通用:M10 节拍推进 / M23 可见性边界 / M24 规则组合 / M50 调度器 / M80 输出质检门 / 事件:M22 事件编排 / M06 流程状态机 / M12 模板检索库 / M13 实体交互 / M20 知识条目库 / M08 环境状态 / M90 结构装配。
- **03_管线库 3/3**：P01 九层名通用化（装载/语境推进/实体状态/内容生产/决策/装配/一致性/素材/输出）；P00 骨架示例去叙述；P90 去叙事表述。
- **05_资产库**：README 改「机制资产 / 域包资产」两分；STYLE_DNA 去文学 DNA、改域中立 profile；provenance 三条 source 去域化；并补 STYLE_DNA 供应链登记（键词表 + 台账 + 文件头）。
- **协议层同步**：01 tags、02 模块表/挂载层名/执行序、06 §4 改可见性四层管线 + §5 改 profile 质检门、07、registry.json 名称三源一致。
- **门禁同步**：verify.sh check4/check5 判据键集随之泛化。
- **派生面重生成**：golden、LSP 逐字节夹具、verification-cards、verify_report、conformance_report、RECEIPTS、receipt_chain、interop×12、自包含样本（library/NF-TECHDOC-* 与 docs/examples/state-front/techdoc_front）与 library 回执。

## 二、验证

- 落定后 `bash verify.sh`：PASS=70 / FAIL=1——唯一失败为**并发会话的新增未跟踪件** `desktop/src/core/workflow_hardening.py`（引用不存在的 `nf verify-report` 子命令），不属本波范围，未改动。
- 本波范围内用例全绿：test_selfcontained_rebuild / test_lsp_transcript / test_audit / test_verification_cards / test_verify_report 共 30 例 OK；conformance 27/27 conformant。
- 12 份 pin 了旧 verify.sh digest 的审计件按仓规「重审并更新 digest」机械重绑（附重审说明），既有结论不变。

## 三、遗留

- 并发会话的 workflow_hardening 相关项由其自身收口。
- 标识符（narrative_event、quest_state、cognition.filter 等）迁移属 Phase 2，未在本次执行。
