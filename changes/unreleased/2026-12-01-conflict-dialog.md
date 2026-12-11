type: feat
note: C3 冲突裁决：`plan-replace` 的未裁决冲突改为**结构化返回**（exit 1 + `nf-plan-replace-conflict/1`：conflicts[] 步骤 id + plan 预览），调用方不再从错误文案里抠 id；App 侧新增 `PendingReplace`（携带整条候选，避免重建时丢 version）与 `ReplaceConflictDialog`（采用重编译 / 保留我的改动 / 关闭），接进 DeliveryPlanSection。Rust 冲突用例改为断言结构化字段；Compose 新增 2 条（对话框渲染与选择、只认结构化 conflicts）；中英各加 4 条资源。Android JVM 726 用例 failures=0
surface: app/android
