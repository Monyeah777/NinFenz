type: feat
note: C3 计划视图 UI（不依赖模拟器部分）：新增 `DeliveryStepCardsSection`（每步显示 id/模块或执行器/摘要前 8 位/gate 提示；深度开关 paragraph|slot 在编译前就出 NF-ASM-013 警示）、`ModuleCandidatePanel`（最多 5 个候选 + 一行理由 + 被拒数量 + 缺信号说明），并接进 `DeliveryPlanSection`；新增 `ModuleRecall.kt`（解析 nf-module-recall/1）与 `PlanStepCards.kt`（纯映射，不进 composable 里写 if），配 5 条模型用例 + 4 条 Robolectric Compose 用例（含中文/英文资源各 11 条，名称与占位符对齐）。Android JVM 715 用例 failures=0
surface: app/android
