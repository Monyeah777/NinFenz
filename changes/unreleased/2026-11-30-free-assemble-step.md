type: fix
note: 免费版（默认 daily 构建）在交付页没有「装配」入口：StepStrip 只给 3 步、StepContent 用 `audit &&` 才渲染 AssembleStep，免费用户填完 5/5 槽位后无法出稿（⋮ 菜单的「装配」只 bringIntoView 一个未组合的区块，点了没反应）。改为四步对所有版本可见、装配区块始终渲染；校验/报告/签核仍只在 Pro（audit）显示。模拟器实测：免费版 5/5 槽位 → 第 3 步 → 装配 → 状态 Validated → 第 4 步导出 md（1163B）
surface: app/android
