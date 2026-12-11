> 2026-12-07 注：V2 条款是历史验收记录；当前 38 模块/114 格以 `app/fixtures/v4/extensions.json` 与 `app/fixtures/app/features.json` 为准。

# v2 原文条款对照（代码侧）

> 对象：`NF-APP-生产优先大方案-v2-Agent内核与五级标准-2026-12-02.md`。
> 状态口径：**DONE** = 有代码 + 可复跑测试/门禁；**BOUNDED** = 有实现但边界写明；
> **AUTHOR** = 需作者/真机/真实模型/人工评测，agent 不代签；**N/A** = 文档自身明确不做。

| 条款 | 状态 | 落点/证据 |
|---|---|---|
| §0.4 默认只读+草稿写、写经 draft/suggestion、计划先行、快照撤销 | DONE | 策略表、`AgentRunner`、`AgentPlanStore`、`AgentTaskStore`、`test_agent_policy_cases` |
| §1.1 四界面 | DONE（桌面为只读面） | Android `AgentScreen` 四区；Desktop `AgentScreen` 计划校验/只读执行 |
| §1.2 一句话 / 选中动作 / 计划编辑 / 干预 / 验收 | DONE（BOUNDED） | 规划器、选区入口、上移/下移/换工具/锁/参数/删/跳过、单步/取消、diff/产物/撤销；建议采纳仍走 A5 面板 |
| §1.3 Suggest / Co-pilot / Autopilot / Custom | DONE | 模式 chips + `AgentToolOverrides`（逐工具） |
| §1.4 生命周期 | DONE | 规划→审批→执行→验证→产物→撤销 |
| §1.5 白箱演示（素材→报告） | DONE（离线规则版） | `AgentFlagshipFlowTest`（素材→大纲→建稿→应用→装配→导出，引用解析） |
| §1.6 失败处理 | DONE | 重试/回滚/预算/取消/权限/模型分档 |
| §2.1 组件（Context/Planner/Policy/Registry/Executor/Verifier/Memory/Trace/Presenter） | DONE | 对应文件；`AgentVerifier`、`AgentMemory` |
| §2.2 管道 authorize→validate→execute→present→retain | DONE | `AgentRunner` + `AgentTaskStore` |
| §2.3 计划对象 | DONE | `nf-agent-plan/1`（含 locked/granularity/context.asset_id） |
| §2.4 工具描述 | BOUNDED | 名称/effect/risk/scope/reversible/default/ops 生成物；逐工具输入 JSON Schema 未单列 |
| §2.5 权限两层 | DONE | capabilities/scopes + approvals + overrides；超范围/默认拒绝 |
| §2.6 安全边界 | DONE（BOUNDED） | `<data>`+扫描、路径白名单、网络默认关、预算、撤销、trace；密钥不入 prompt |
| §2.7 记忆 | BOUNDED | 风格/术语/禁词/最近命令摘要；长期语义记忆未建 |
| §2.8 可观测 | DONE | `nf-agent-trace/2`、任务库回放、`AgentMetrics` |
| §2.9 多 Agent | N/A | 文档明确先不要 |
| §3 Daily 30 / Pro 逃生口 | DONE | 生成物 `agent-tools.json` + Kotlin；Pro 走 `nf dev` |
| §4/§5 五级标准与证据卡 | DONE（L5 有边界） | `results/app/production/` 38 张 + QA8 |
| §6.1 白箱计划 | DONE | 计划/轨迹/回放/保存复用 |
| §6.2 能力权限内核 | DONE | `AgentCapabilities` + overrides/approvals |
| §6.3 确定性编译器 | DONE | `test_l5_contracts`（同源/逐字节） |
| §6.4 命令日志/Merkle | BOUNDED | `DraftCommandLog` + `DraftBlockHashes`；操作级逆命令未做 |
| §6.5 语义 diff/三路合并 | DONE | 块级 diff + `SentenceDiff` + 三路合并 |
| §6.6 变体引擎 | DONE | v1 `variant-build` |
| §6.7 系列生产线 | DONE | v1 `assemble-run/resume/rollback` + `run_series` |
| §6.8 混合检索 | DONE（本地字面） | FTS + `LocalVectors` RRF；语义模型 embedding 未做 |
| §6.9 排版/阅读同源 | DONE（BOUNDED） | `test_l5_contracts`；完整排版引擎未做 |
| §6.10 路由 Pareto | BOUNDED | `ModelPareto` 规则版；学习型未做、未接 AiRouter |
| §7 路线图 | N/A | 排期不是产物 |
| §8 评测（60 任务/Mock/注入/权限） | DONE（参考面） | `AGENT_BENCHMARK.md`、`AGENT_EXECUTION_BENCHMARK.md`、注入/权限套件 |
| §8 真实模型/人工评测 | AUTHOR | 需在线端点与真实用户 |
| §11 十件 | DONE | 工具表/权限/计划卡/只读/回放/写/审批/注入/基准/模式 |
| 真机验收 | AUTHOR | `.nf-logs/research/device-checklist.md` |
| 桌面 Agent 面 | DONE（只读） | `app/desktop/.../AgentScreen.kt`：计划校验 + 只读执行；写/规划留 Android/CLI |

**结论**：v2 原文的**代码侧条款**已闭环；标 AUTHOR 的三类只能由作者触发/验收，标 BOUNDED 的是写明边界的实现（卡片与结果件同步登记），不冒充“已达标”。

## 逐功能状态表（v4 扩展册机检，2026-12-06）

> 来源：`app/fixtures/v4/extensions.json`；探针 `app/scripts/v4_probes.py`。「code」= 已有实现+测试、尚无行为探针；「author」= 需真机/真实模型/作者口径。

| 模块 | 格数 | done | code | author | author 级 | 卡片 |
|---|---|---|---|---|---|---|
| A1 | 3 | 0 | 1 | 2 | V1,V2 | [卡片](production/A1.md) |
| A2 | 3 | 1 | 2 | 0 | — | [卡片](production/A2.md) |
| A3 | 3 | 1 | 2 | 0 | — | [卡片](production/A3.md) |
| A4 | 3 | 1 | 2 | 0 | — | [卡片](production/A4.md) |
| A5 | 3 | 0 | 2 | 1 | V2 | [卡片](production/A5.md) |
| A6 | 3 | 0 | 3 | 0 | — | [卡片](production/A6.md) |
| A7 | 3 | 0 | 2 | 1 | V2 | [卡片](production/A7.md) |
| A8 | 3 | 0 | 3 | 0 | — | [卡片](production/A8.md) |
| A9 | 3 | 1 | 2 | 0 | — | [卡片](production/A9.md) |
| A10 | 3 | 0 | 3 | 0 | — | [卡片](production/A10.md) |
| A11 | 3 | 0 | 2 | 1 | V2 | [卡片](production/A11.md) |
| A12 | 3 | 0 | 3 | 0 | — | [卡片](production/A12.md) |
| B1 | 3 | 1 | 2 | 0 | — | [卡片](production/B1.md) |
| B2 | 3 | 0 | 3 | 0 | — | [卡片](production/B2.md) |
| B3 | 3 | 0 | 3 | 0 | — | [卡片](production/B3.md) |
| B4 | 3 | 1 | 2 | 0 | — | [卡片](production/B4.md) |
| B5 | 3 | 0 | 3 | 0 | — | [卡片](production/B5.md) |
| B6 | 3 | 0 | 3 | 0 | — | [卡片](production/B6.md) |
| B7 | 3 | 1 | 2 | 0 | — | [卡片](production/B7.md) |
| B8 | 3 | 1 | 2 | 0 | — | [卡片](production/B8.md) |
| B9 | 3 | 0 | 3 | 0 | — | [卡片](production/B9.md) |
| B10 | 3 | 2 | 1 | 0 | — | [卡片](production/B10.md) |
| C1 | 3 | 0 | 3 | 0 | — | [卡片](production/C1.md) |
| C2 | 3 | 0 | 3 | 0 | — | [卡片](production/C2.md) |
| C3 | 3 | 0 | 3 | 0 | — | [卡片](production/C3.md) |
| C4 | 3 | 1 | 2 | 0 | — | [卡片](production/C4.md) |
| C5 | 3 | 0 | 3 | 0 | — | [卡片](production/C5.md) |
| C6 | 3 | 0 | 3 | 0 | — | [卡片](production/C6.md) |
| C7 | 3 | 0 | 3 | 0 | — | [卡片](production/C7.md) |
| C8 | 3 | 0 | 3 | 0 | — | [卡片](production/C8.md) |
| C9 | 3 | 0 | 3 | 0 | — | [卡片](production/C9.md) |
| C10 | 3 | 0 | 3 | 0 | — | [卡片](production/C10.md) |
| D1 | 3 | 1 | 2 | 0 | — | [卡片](production/D1.md) |
| D2 | 3 | 1 | 2 | 0 | — | [卡片](production/D2.md) |
| D3 | 3 | 0 | 2 | 1 | V1 | [卡片](production/D3.md) |
| D4 | 3 | 1 | 2 | 0 | — | [卡片](production/D4.md) |
| D5 | 3 | 0 | 2 | 1 | V1 | [卡片](production/D5.md) |
| D6 | 3 | 1 | 2 | 0 | — | [卡片](production/D6.md) |
