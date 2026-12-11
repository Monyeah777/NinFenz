# NF APP v2 Agent 内核 × 五级标准 · 收口结果（2026-12-05）

> 结果/状态件，不是规划件。判据来自 `.nf-logs/research/NF-APP-生产优先大方案-v2-Agent内核与五级标准-2026-12-02.md`；
> 执行方案与逐轮边界见 `.nf-logs/research/v2-100-plan.md`（内部件）。复跑命令见 §7。
> v2 逐条款状态：`results/app/V2_COMPLIANCE.md`（代码侧闭环 / BOUNDED / AUTHOR 三类）。

## 1. 做了什么（P0–P8）

| 阶段 | 交付 | commit |
|---|---|---|
| P0 | v2 工具面接管风险/权限判定（Daily 30 名、`all` scope、未知工具/默认拒绝错误码） | `903fb75ff` |
| P1 | Daily 30 单源生成（`agent_policy.py` → `agent-tools.json` + `AgentToolRegistry.kt`）；`nf-agent-trace/2`；plan `granularity`；schema 82→83 | `6301fe289` |
| P2 | 策略内核（模式×scope×风险×审批）+ 审批台账（once/session/always/deny、30 分钟、撤销、always 落盘）+ 40 条双端对拍 | `5d279b8a7` |
| P3 | `AgentRunner` 管道（ASK 停等/重试/写失败回滚/预算/取消/断点）、`AgentTraceV2`、`AgentTaskStore`（快照/50 保留）、生产工具宿主 | `015ab8a21` |
| P4 | 确定性规划器（10 类意图、澄清 1 问）、`AgentContext`、`AgentPlanEditor`、12 条双端对拍 | `c64b1e88c` |
| P5 | Agent 工作台四区 + 页内审批（本次/会话/总是/拒绝）+ 取消 + 整任务撤销 + 设置页撤销全部授权 | `861454508` |
| P6 | 注入与路径防护（`<data>` 包裹 + 指令扫描、draft_id 白名单、安全负例） | `a9c45f671` |
| P7 | 60 任务基准（7 类）+ 指标报告 + pytest 门槛/确定性 | `f3234978b` |
| P8 | 38 张五级证据卡 + 生成器 + QA7/QA8 门禁 | `6f4a9e5b3` |
| P10 | 13 个未接工具全接宿主、跨步结果引用、旗舰闭环（素材→报告）、素材选择/单步 | `a5cf6fb95` |
| P11 | 接管（上移/下移/换工具/单步）、审批影响、块级差异 | `d0a12a151` |
| P12 | L5：Merkle/句级 diff/本地向量+RRF/约束切分/槽位求解/Pareto/manifest 哈希/同源复现 | `d0a12a151` |
| P13 | 本地记忆 + 持久命令日志 + 编辑器选区进 Agent | — |
| P14 | AI 工具接模型（AiRouter）+ Custom 逐工具权限覆盖 | `6c14fa179` |
| P15 | Verifier 后置条件 + 步骤锁定 + trace 回放 | `ae8b10a3c` |
| P16 | 60 任务**执行器**基准（Mock 工具面）+ 结果报告 + QA7 报告检查 | `1122003a4` |
| P17 | 参数编辑/删步骤、窄屏动作可达、工具 ops 描述、C10 下一最佳动作、卡片 L5 证据更新 | `a1b3cb932` |
| P18 | 计划保存/复用、本地指标、v2 条款对照矩阵 | `f06dadadd` |
| P19 | 桌面 Agent 面（只读：计划校验/只读执行/结果展示） | 本轮 |

## 2. 门禁实测（2026-12-05）

| 门禁 | 结果 |
|---|---|
| Android JVM（全量） | **1721 / 0** |
| Python `pytest app/tests`（全量） | **1403 / 0** |
| Rust core `cargo test` | **422 passed** |
| a11y gate | **PASS** |
| APP 门禁 `run_gates`（QA0–QA8） | **39/39 PASS，P0=0，P1=3（带 owner）** |
| 仓库 `bash verify.sh --checks-only` | **PASS=107 WARN=2 FAIL=0** |
| 60 任务基准（规划器） | 成功率 **100%**、工具准确率 **100%**、越权 0、注入 0 |
| 60 任务基准（执行器/Mock 工具） | 成功 **60/60**、工具 **50/50**、注入 0、越权 0（`AGENT_EXECUTION_BENCHMARK.md`） |

## 3. 五级证据

- `results/app/production/` 共 **38 张**（A1–A12 / B1–B10 / C1–C10 / D1–D6）：L1–L5 + 「未验（作者）」。
- 卡片由 `scripts/production_cards.py --check` 防漂移；QA8 机检「38 张、五段齐、L5 有演示或 OPEN、无 TODO」。
- 证据只引用真实存在的代码/测试/门禁路径；未做的能力写在 L5 边界或 OPEN，不拿评分当证据。

## 4. 与 v2 条款的对照

| v2 条款 | 落点 |
|---|---|
| §0.4 四条硬结论 | 默认只读+草稿写（策略表）；写只经 draft/suggestion/装配导出 op（宿主）；每任务 `nf-agent-plan/1` + 可编辑；trace/2 + 快照 + 整任务撤销 |
| §1 四界面/五交互/三模式 | P5 工作台；模式 chips；审批四档；取消/跳过/续跑；产物列表 |
| §2 组件/管道/权限/安全/记忆/回放 | P2 策略、P3 管道/记忆上下文、P5 UI、P6 安全、trace/2 可回放 |
| §3 工具目录/选择/逃生口 | Daily 30 生成物；Pro 154+ 走 `nf dev`；`run_op` 默认拒绝（Pro 面） |
| §4/§5 五级与门槛 | 38 卡 + QA8；L1–L4 有落点，L5 部分为「可演示 + 边界」 |
| §8 评测 | 60 任务基准 + 指标 + 门槛；Mock/规则面，无真实模型结论 |
| §11 十件 | 工具表、权限、计划卡、只读、回放、写路径、审批、注入、基准、模式开关均有落点 |

## 5. 遗留 / OPEN（不写成全绿）

- **真机未验（作者）**：工作台流程/审批手感/640dp 布局/TalkBack、导出目录打开、杀进程续跑；清单见 `.nf-logs/research/device-checklist.md`。
- **真实模型未验**：在线建议/翻译与 LLM 规划器未接（离线规则先行）；B8 真实端点回退无端到端。
- **桌面端 Agent 面为只读**：可校验计划、执行只读白名单并看结果；写工具/计划生成仍在 Android/CLI。
- **AI 文本工具**：`suggest_text/translate` 已接宿主但需要配置在线模型；未配置时 `NF-AG-012`（离线不生成文本）。
- **审批不放宽 deny 默认工具**：`delete_draft` 只能靠设置页逐工具覆盖开启（当前暴露在 Pro 面），审批卡不能开启。
- **L5 边界**：块级 Merkle、句级 diff、本地确定性向量、约束切分/槽位/Pareto 规则版、manifest 哈希、同源渲染已落地；完整排版引擎、语义模型 embedding、学习型 Pareto、操作级逆命令等仍按卡片边界标注。
- **审批 diff 预览**：审批卡显示影响对象与 risk/effect；真实改动 diff 在任务后按 `draft-diff` 展示，审批前不预演。

## 6. 设计偏差（相对方案）

1. **工具注册表分发方式**：方案写「Android 读 assets JSON」，实际改为「Python 单源生成 Kotlin 常量」——少一层运行时 IO/Context 依赖，`--check` 逐字节防漂移。
2. **执行器位置**：方案倾向 core 扩展，实际把执行器放宿主（Kotlin）并以 Python CLI 镜像；core 保留只读 `agent-plan-execute` 参考面，避免冻结契约破坏。
3. **L5 演示深度**：v2 §6 的部分「狠活」以模块可演示点 + 明确边界落卡，未为每项新增重依赖或重算法（符合「不引入不稳定依赖」的反模式纪律）。

## 7. 复跑

```bash
python -m pytest app/tests -q
cd app/android && ./gradlew :app:cleanTestDebugUnitTest :app:testDebugUnitTest --console=plain
cd app/core && cargo test
bash app/scripts/a11y_gate.sh
python app/gates/run_gates.py
python scripts/agent_bench.py --check
bash verify.sh --checks-only
```

> 口径：门禁绿 ≠ 发布声明；真机与真实模型结论由作者验收，agent 不代签。
