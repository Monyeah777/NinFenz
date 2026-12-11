type: feat
surface: app
note: D1 v2 契约与工具面——Daily 30 与 v2 §3 逐字对齐（减 run_op/set_permission），新增 default 字段；agent_policy 单源同时生成 agent-tools.json 与 Android 生成的 AgentToolRegistry.kt；计划步骤只增可选 granularity；新增 nf-agent-trace/2 schema（plan_created/step_start/tool_call/tool_result/approval/error/artifact/undo），agent-trace-check 接受 /1 与 /2（v2 只以 tool_result 计步骤覆盖）；core schema 注册与夹具/反例/计数同步；顺带让 nf-agent-trace 正样例不再被 .gitignore 的 trace.json 规则吞掉（干净检出可跑）
