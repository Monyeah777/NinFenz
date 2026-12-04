type: feat
surface: core/agent
note: D1 新增 agent-plan-check——在轨迹校验之前先校验计划自身（step 重复、工具空白、预算步数不足、scope 重复、R3 不可逆），违规记为 issue 而非硬报错；计划不合 schema 仍是 NF-E-002
