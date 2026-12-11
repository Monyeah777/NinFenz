type: refactor
surface: app/agent
note: D1 把 onPlanCheck/onCheck 的宿主接线也抽进 TracePanelModel（checkPlan/checkTrace + CheckOutcome）——非法文本不调 core、core 失败透传、解析失败为 Unreadable；补 4 条纯逻辑用例
