type: feat
surface: core/agent
note: D1 只读执行器 agent-plan-execute——仅执行白名单只读工具（且能力注册表里无写能力）与 R0/R1 步骤，逐步骤调 dispatch 产出真实 nf-agent-trace 轨迹并用 agent-trace-check 自检；非白名单/超预算/高风险/重复 step 分别 blocked 或 skipped 且不执行，单步失败记 failed 但不中断后续
