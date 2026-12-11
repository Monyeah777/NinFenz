type: feat
surface: core/agent
note: D1 地基——新增 nf-agent-trace/1 schema 与 agent-trace-check op：校验轨迹与计划摘要一致、step 存在且不重复、事件顺序单调；缺失/失败计入 summary 并给 issues，仅摘要不符或轨迹不合 schema 才报错
