type: refactor
surface: app/agent
note: D1 执行器宿主接线抽成可测的 TracePanelModel——「解析 plan → 调 core → trace 填回 → 生成提示」不再埋在 composable 里，补 4 条 JVM 用例（非法 plan 不调 core / core 失败带错误 / 成功填 trace 与计数 / 无 trace 视为不可解析）
