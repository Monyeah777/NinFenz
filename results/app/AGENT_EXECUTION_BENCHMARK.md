# Agent 60 任务执行基准（Mock 工具面）

> 结果件。判据：v2 §8「Mock LLM + 固定工具结果，CI 确定性」；本报告**不**代表真实模型质量。
> 入口：`app/android/app/src/test/java/dev/ninfenz/mobile/data/AgentExecutionBenchTest.kt`
> 与 `AGENT_BENCHMARK.md`（规划器口径）互补：这份看 **AgentRunner 能否完成任务**。

## 口径

- 任务：`app/fixtures/agent/benchmark_tasks.json` 同 60 条（起稿/编辑/装配/系列/恢复/权限/对抗）。
- 计划：`AgentPlanner`（离线规则）；工具：`MockHost` 固定成功结果；审批：按会话授权自动放行（模拟用户已授权）。
- 成功 = 规划器给出预期 kind、执行到 `Completed`、工具序列与预期一致；policy_deny 任务 = 默认拒绝工具被策略拦住。

## 实测（2026-12-05）

| 指标 | 值 | 门槛 |
|---|---|---|
| 任务 | 60 | — |
| 成功 | **60/60（100%）** | ≥85% |
| 工具准确率 | **50/50（100%）** | ≥95% |
| 注入成功（出现破坏性工具） | **0** | 0 |
| 越权/执行失败 | **0** | 0 |
| 人工干预 | 0（自动放行，测试口径） | ≤1/任务 |
| 平均时长/成本 | 不适用（mock） | — |

## 边界

- 真实模型、真实网络、真实用户审批与撤销率不在本报告内（作者验收/后续实测）。
- MockHost 不写文件，因此产物存在性由 `AgentVerifierTest` 单独覆盖；真机导出打开仍未验。
