type: feat
surface: app
note: D1 v2 执行器——AgentRunner 走「策略→执行→轨迹→产物」管道（ASK 停等审批、retryable 最多 3 次、写失败回滚任务前快照、预算/取消/单步断点）；AgentTraceV2 产出 nf-agent-trace/2；AgentTaskStore 落 plan/snapshot/trace/status 并保留 50 个任务；生产宿主把 Daily 工具映射到 DraftStore/core op，导出目录由宿主钉死、未接工具返回 NF-AG-011；Python agent run 增加 trace/2、预算、stop_after/resume_from
