> 2026-12-07 注：V3 条款是历史验收记录；当前功能/平台状态见 `app/docs/APP_FEATURES.md` 与 `app/docs/PARITY.md`。

# v3 原文条款对照（融合式系统）

> 对象：`.nf-logs/research/NF-APP-生产优先大方案-v3-融合式系统-2026-12-02.md`。
> 状态口径：**DONE** = 有代码 + 可复跑测试/门禁；**BOUNDED** = 有实现但边界写明；
> **AUTHOR** = 需真机/作者/用户计时，agent 不代签；**N/A** = 文档自身明确不做。
>
> 机器证据：`app/tests/test_v3_contracts.py`（18 条）、`app/scripts/v3_acceptance.py` →
> `results/app/V3_ACCEPTANCE.json`（12 pass / 2 code / 0 failed）；门禁见 `app/results/GATES.json`。

| 条款 | 状态 | 落点/证据 |
|---|---|---|
| §0.2 五个「不新增第二真源」 | DONE | schema 无第二套结构；`test_v3_contracts` 对象唯一/写入路径机检 |
| §0.3-1 Project 信封（Quick 自动建 nf-project/1） | DONE | `QuickProjectEnvelope`、`QuickSession`、`ProjectCreator`；`QuickProjectEnvelopeTest`、`test_quick_and_expert_share_one_project` |
| §0.3-2 Draft 是正文投影（不存结构） | DONE（BOUNDED：`outline[]` 为编辑期缓存） | `nf-draft/1` 无 sections/slots；`block.slot_ref`；`test_draft_schema_has_no_structure_tree` |
| §0.3-3 Recipe 是门面（引用+选择+输出） | DONE | `nf-recipe/1`、`RecipeStore/Factory/Compiler`、`recipe-compile` |
| §1 对象融合表（Pack/Module/Pipeline/Protocol/Spec/Project/Overlay/Plan/Run/Export） | DONE | 既有对象未替换；`DeliveryUiState` 同一执行器；`nf-pack` item kind additive |
| §1.1 `nf-draft/1` 字段 | DONE（BOUNDED：无通用 `attrs`） | `app/schema/nf-draft.schema.json`（level/source_refs/origin 覆盖实际用途） |
| §1.1 `nf-recipe/1` 字段 | DONE（BOUNDED：字段名 `style_id`） | `app/schema/nf-recipe.schema.json` |
| §1.2 职责边界问答 | DONE | schema + `docs/ADR-APP-012/013` |
| §2.1 数据层（Project 不改 schema / sidecar / Asset / Overlay / Recipe） | DONE | `DraftIndex`、`nf_app/drafts.py`、`AssetStore`、`overlay-apply` |
| §2.2 引擎表（project-create + draft-create → spec/graph op → recipe-compile → assemble/export） | DONE（BOUNDED：project-create 在 App/CLI，非 core op） | `ProjectCreator`、`nf_app project init`、core `draft-*`/`recipe-*`/`graph-compile`/`assemble`/`export` |
| §2.3 同一壳三镜头；Quick 卡片可「在 Expert 中打开」 | DONE（BOUNDED：卡片是行内动作，不是 ⋯ 菜单） | `QuickCards`（项目/结构/管线/模块/素材 + 跳转）；`QuickScreen`、`ModePolicy` |
| §2.4 Agent 工具落同一对象；scope 增加 pack/module/pipeline/asset | DONE（BOUNDED：scope 令牌用 draft/pack/library，语义覆盖四域） | `agent_policy.py`、`AgentRunner`、`nf-agent-trace/2` |
| §2.5 手动一等公民（Manual 开关 / 本地 Pack / 本地引擎 / 本地导入导出） | DONE | `AppPrefs.manualMode` + 设置开关 + Quick/Agent/编辑器接线；`manualModeHidesAgentEntry`；release 无 INTERNET |
| §2.6 Pack 更新/旧件/迁移 | DONE | `pack apply/rollback` 保留 overlay；`test_pack_update_keeps_draft_and_overlay` |
| §2.7 七个测试（往返/离线/Pack/导出/Agent/旧项目） | DONE（真机项 AUTHOR） | `V3_ACCEPTANCE.json` 的 9.1-1…9.1-10 |
| §3.1 Quick/Expert 手动路径 | DONE | QuickScreen/ReaderScreen/ExportCenter；Expert 全链路未退化 |
| §3.2 手动 parity 矩阵 | DONE（BOUNDED：Quick 侧以卡片跳转承接模块/步骤/素材） | `QuickCards`、`DeliveryScreen`、`GraphScreen` |
| §3.3 飞行模式 10 任务 | AUTHOR（核心级 DONE） | `app/scripts/offline_e2e.py` 11/11；真机 10 任务清单见 `.nf-logs/research/device-checklist.md` |
| §3.4 离线不是降级 | DONE | 同一 core/schema/export；`AndroidManifest` 移除 INTERNET |
| §4.1 Pack 分发/recipe item/fail-closed | DONE | `nf-pack` kind、`NF-PCK-001/005`、`pack-verify` |
| §4.2 Module 卡片（标题/场景/预览/约束） | DONE（BOUNDED：卡片显示模块标题与跳转，场景/预览在 Pack 详情） | `QuickCardsLoader.moduleTitles`、Quick「模块」卡、`Detail.Pack` |
| §4.3 Pipeline 步骤条 = Graph 投影 | DONE（BOUNDED：步骤标题串 + 跳转，非可拖拽步骤条） | `QuickCards.stepTitles`、`GraphScreen` |
| §4.4 同一素材库 | DONE | `AssetStore`（`files/assets/index.json`）；Quick 素材卡显示件数并跳统一库 |
| §4.5 Protocol/Spec 结构真源 | DONE | `draft-to-spec`、`spec-validate`、`SlotSolver` |
| §4.6 Project 隐形信封/草稿箱/删除项目 | DONE（BOUNDED：项目→草稿为读取投影，不是 nf-project/2 双向引用） | `QuickProjectEnvelope`、`LinkedDraftResolver`、`ProjectDraftProjector` |
| §4.7 Delivery 同一执行器 | DONE | `recipe-compile → graph-compile → assemble → validate → export` |
| §4.8 Agent 工具落同一对象 | DONE | `AgentToolHostImpl`、`AgentTaskStore`、trace/2 |
| §5.1 新建（Quick 自动 project+draft） | DONE | `QuickSession.run` + 信封；`test_quick_and_expert_share_one_project` |
| §5.2 编辑写回同一对象 | DONE | Draft block/outline op；Quick 卡片跳结构/管线/模块 |
| §5.3 装配同一链路 | DONE | Quick「生成」与交付页共用 plan/assemble |
| §5.4 Pack 更新（diff→裁决→merge→复验→回滚） | DONE | `pack update/apply/rollback`；`test_e2e_first_loop` 第 10 步 |
| §5.5 导出同字节 | DONE | 同 plan 重导出逐字节；`test_e2e_first_loop`、`ExportVerifierTest` |
| §5.6 Agent 任务可回溯 canonical | DONE | `AgentTaskStore`（plan/snapshot/trace）+ plan_digest |
| §6.1 四个最小增量 | DONE | `nf-draft/1`、`nf-recipe/1`、`drafts/index.json`、pack kind `recipe` |
| §6.2 index 形状/重建 | DONE | `DraftIndex.load/put/rebuild`、`test_draft_index` |
| §6.3 `block.slot_ref`/自由块 | DONE | draft schema + `draft-to-spec` fallback |
| §6.4 recipe 解析 fail-closed | DONE | `NF-PCK-005`、`RecipeStore.validate` |
| §6.5 旧项目读取投影、不批量改写 | DONE | `ProjectDraftProjector`、`LinkedDraftResolver`；项目文件字节不变（测试） |
| §7.1 模式切换（设置/我的；默认 Quick；不丢状态） | DONE | `SettingsModeCard`、`NfShellHost.setMode`（详情不清）、首启 Quick |
| §7.2 Quick「高级」入口（结构/管线/模块/素材） | DONE（BOUNDED：行内动作 + 跳转，未做 ⋯ 菜单） | `QuickCardsSection`、`Detail.Author/Graph/Pack/UnifiedLibrary` |
| §7.3 Expert「快速编辑/简化视图」 | DONE | 项目详情「快速草稿」卡；交付页简化视图（`toggleSimpleView` + 测试） |
| §7.4 不新增第二套（导航/导出器/Pack 管理） | DONE | 单一壳/单一导出/单一 Pack 中心 |
| §8 路线图 P0–P4 / Pro 轨 | N/A（排期不是产物；退出判据并入 §9.1） | — |
| §9.1-1 旧项目升级原样打开 | DONE（真机 AUTHOR） | `test_e2e_first_loop`、`ProjectCompatTest` |
| §9.1-2 Quick→Expert 同一 project/spec/graph/draft | DONE | `test_quick_and_expert_share_one_project` |
| §9.1-3 Expert→Quick 同一对象 | DONE | 同一 draft 文件 + `LinkedDraftResolverTest` |
| §9.1-4 飞行模式 10 任务 | AUTHOR（核心 11/11） | `offline_e2e.py`、`V3_ACCEPTANCE.json` |
| §9.1-5 Pack 更新保留 overlay/draft + 回滚 | DONE | `test_pack_update_keeps_draft_and_overlay` |
| §9.1-6 导出对账同字节 | DONE | `test_e2e_first_loop`（zip 逐字节）、`ExportVerifierTest` |
| §9.1-7 Agent→手动可见可撤销 | DONE（真机 AUTHOR） | `AgentFlagshipFlowTest`、`AgentRunnerTest`、`AgentVerifierTest` |
| §9.1-8 对象唯一 | DONE | `test_v3_contracts`（schema + 写入方 + core 纯函数） |
| §9.1-9 Pro 全 op / Daily 30 | DONE | `nf-tools` 127 op、`agent-tools` daily 30 / pro 163；`test_daily_is_thirty_pro_covers_every_op` |
| §9.1-10 Pro 审计/离线、Daily 不可见 | DONE（真机飞行 AUTHOR） | Pro 审计过滤、CLI `dev audit`（19 op）、Desktop Local API；`V3_ACCEPTANCE` 9.1-10 |
| §9.2 指标（旧项目/往返/离线/Pack/字节 100%，重复真源 0） | DONE（Quick 首稿计时 AUTHOR） | `V3_ACCEPTANCE.json` 的 `metrics`；重复真源由 9.3-1/9.3-2 机检为 0 |
| §9.3-1 无第二份 sections/slots | DONE | `test_draft_schema_has_no_structure_tree` |
| §9.3-2 Draft/Recipe 不直接写 spec/pipeline/pack | DONE | `test_draft_and_recipe_writers_do_not_touch_structure_dirs` |
| §9.3-3 改正文不改 Spec 结构 | DONE | `test_text_edit_does_not_change_spec_structure` |
| §9.3-4 Recipe/手动 Graph 同 digest | DONE | `test_recipe_compile_matches_manual_graph_compile` |
| §10 风险与取舍 | DONE（机制） | 五条不新增真源 + §9.3 机检；不做第二套 schema/存储/导航/导出器 |
| §11 十件（ADR/映射/内置 Pack/信封/投影/离线/卡片/往返/recipe/E2E） | DONE（离线 E2E 真机 AUTHOR） | ADR-APP-012/013/014；`offline_e2e.py`；`V3_ACCEPTANCE` |
| §12.1–12.2 Daily/Pro 定位与能力矩阵 | DONE（BOUNDED：`run_op` 未进 Agent 工具表） | `FeatureGate/FeaturePolicy`、`agent-tools.json`、Pro 控制台 |
| §12.3-1 Op Explorer | DONE | `ProConsoleScreen`（过滤/执行/R3-R4 二次确认） |
| §12.3-2 Audit Console | DONE（BOUNDED：审计过滤 + CLI `dev audit`，非独立页） | Pro「审计/证据」过滤；`nf_app dev audit list/run` |
| §12.3-3 Schema Lab | DONE | 构建期 schema 资源 + `SchemaCatalog`；Pro「Schema」Tab；`SchemaCatalogTest` |
| §12.3-4 Trace Inspector / Replay | DONE（BOUNDED：Pro 只读轨迹 + 工作台回放，不含重跑） | Pro「轨迹」Tab；`AgentTaskStore`；`AgentScreen` 回放 |
| §12.3-5 Pack / Recipe Lab | DONE | `PackBuilderScreen`、`RecipeScreen`（校验/试编译） |
| §12.3-6 Local API（127.0.0.1 debug） | DONE（桌面 debug 面） | `LocalApi`（`--local-api`，仅回环）、`LocalApiTest`；Android release 无服务 |
| §12.4 全开 ≠ 无闸（R3/R4 确认/路径沙箱/密钥/网络） | DONE | `AgentPolicy`、Pro 二次确认、无 INTERNET、`safeDraftId` |
| §12.5 `dev.*` 能力键 | DONE | `FeaturePolicy` 8 个 dev 键；`devCapabilitiesAreProOnly` |
| §12.6 入口/Quick 不显示 Pro | DONE（BOUNDED：入口在我的/设置，无 Expert 顶栏抽屉） | `MeScreen`（`dev.op_explorer` 把关）、设置「开发者工具」 |
| §12.7 Pro 离线 | DONE（真机 AUTHOR） | 本地 op/审计/轨迹/Schema；Local API 本地 |
| §12.9 Pro 验收 | DONE（真机飞行 AUTHOR） | 见 §9.1-9/10 与 `V3_ACCEPTANCE.json` |
| §12.10 不做（代码执行/root/密钥托管/默认 Pro/审计进 Daily） | DONE | 无插件运行时/无 root/密钥只 CCOS/Daily 默认 |
| §13 结语 | N/A | 不是产物 |

**结论**：v3 的**代码侧条款已闭环**（DONE 或写明边界的 BOUNDED），机器证据为
`app/tests/test_v3_contracts.py`、`app/scripts/v3_acceptance.py`、`app/gates/run_gates.py`。

**只能由作者触发/签字的项**（不冒充）：
1. 飞行模式真机 10 任务（§3.3/§9.1-4）与真机往返/杀进程/导出打开。
2. Quick 首稿「≤3 分钟 / ≤5 击」的用户计时（§9.2）。
3. 真实在线模型/online 变体的模型质量与预算（v2 已按 AUTHOR 登记）。

**已写明的实现偏差**：
1. Draft 额外保存 `outline[]`（v1 编辑期缓存），结构真源仍是 Spec；由 `outline-apply`/`draft-to-spec` 收敛。
2. `nf-draft` 无通用 `attrs`；`nf-recipe` 用 `style_id` 而非 `style.profile_id`。
3. `project-create` 在 App（`ProjectCreator`）/CLI（`project init`），未做成 core op。
4. Quick 卡片用行内动作而非 ⋯ 菜单；步骤条是只读标题串，不可拖拽。
5. Agent scope 令牌仍用 `draft/pack/library`，语义覆盖 module/pipeline/asset。
6. `run_op` 未进 Agent 工具表；op 执行由 Op Explorer/CLI 承接。
7. Developer 入口在我的/设置，未做 Expert 顶栏抽屉；Local API 只在桌面 debug 面。

## 逐功能顶尖化（2026-12-06）

在条款闭环之上，按 F1–F13 逐功能升级；判定口径：正确性/边界、UX、离线、a11y、可观测、测试证据。
未列的维度不做「已顶尖」声称；F1–F13 均已收口（F7 于 `3cda2cca2` 补齐）。

| # | 功能 | 本轮升级 | 证据 | 状态 |
|---|---|---|---|---|
| F1 | Quick 起稿 | 素材自动命名；阶段进度+取消；失败保留草稿/输入，可重试/打开；模板入口；Done 导出 | `ca8af3a8f`；`QuickTitlesTest`、`QuickSessionTest`、`QuickRecentDraftTest` | DONE |
| F2 | Project 信封删除 | 关联草稿随项目删除可选（默认删/可保留并解除关联）；id 形状校验 | `bb31a133e`；`LinkedDraftDeleterTest`、`ProjectDetailMountTest` | DONE |
| F3 | Quick↔编辑器 | 记住最近草稿，返回 Quick 恢复同一份并重算预览 | `49b8e05de`；`QuickSessionTest.restore*`、`AppPrefsTest` | DONE |
| F4 | Quick 卡片 | 章节标题、步骤 kind、模块标题/类型/首条约束 | `cd5a43856`、`c55586267`；`QuickCardsLoaderTest`、`QuickRecentDraftTest` | DONE |
| F5 | 模式切换 | 同模式但目的地被隐藏也回落；详情不被清 | `a5125f351`；`ModeSwitchStateTest` 3 条 | DONE |
| F6 | 旧项目投影 | 幂等；优先读 `authoring/assembly.md`，无 spec 也能投影 | `a5125f351`；`ProjectDraftProjectorTest` | DONE |
| F7 | Recipe 编辑 | 校验附「引用预检」：schema/id/预设、Pack id@version+tree、graph/spec canonical 摘要、模块条目，逐条修复建议 | `3cda2cca2`；`RecipePreflightTest` 5 条、`RecipeScreenTest` | DONE |
| F8 | Pack 更新 | 装后 pack-verify + tree 比对 + 草稿/覆盖摘要比对，失败提示回滚 | `863b13854`；`PackUpdateGuardTest` 4 条 | DONE |
| F9 | 离线 | 设置页离线自检 7 项（核心/Pack/示例校验/草稿/导出/AI 入口） | `47d8d6f9f`；`OfflineReadinessTest` 3 条 | DONE |
| F10 | Agent 审批 | 审批卡显示草稿/素材/导出/批量/任务对象，未知不编造 | `57634eebe`；`AgentApprovalImpactTest`、`AgentScreenTest` | DONE |
| F11 | Pro 轨迹 | 选中任务可导出 trace JSON（白名单路径、原子写） | `6dae5dbe5`；`TraceExporterTest`、`ProConsoleFilterTest` | DONE |
| F12 | 导出对账 | 导出后逐文件 bytes/sha256 对账，路径逃逸拒绝 | `96bf3070d`；`ExportAuditTest` 4 条 | DONE |
| F13 | 验收机检 | 本节与 `V3_ACCEPTANCE.json` 同口径；新增项均带 targeted 测试 | `app/scripts/v3_acceptance.py` | DONE |

**验证口径**：以上各项以对应单测/Robolectric 用例为准（targeted 全绿）；全量门禁数字以
`app/results/GATES.json` 与最近一次 JVM 记录为准，不把未复跑写成全绿。
