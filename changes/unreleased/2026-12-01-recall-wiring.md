type: feat
note: C3 接线：计划视图接上真实数据源——`compilePlan` 成功后调 `module-recall`（pack_root = 已安装 Pack 目录、pipeline 取计划、need 取项目标题），候选进 `moduleRecall`；点候选走 `plan-replace`（图里只替换该步的 module_ref → graph-compile → 三方合并），成功则更新计划并让旧装配结果失效，`NF-ASM-014`（有步两边都改过）原样显示给用户裁决、不替用户选边；召回失败单独挂 `recallError`，不假装「没有模块」。新增纯函数 `PlanEdit`（recall/plan-replace 请求体、图节点替换、默认替换目标）与 8 条单测 + 1 条 DeliveryPlanSection 集成 Compose 用例；中英各加 3 条资源。Android JVM 724 用例 failures=0
surface: app/android
