type: feat
note: App 侧补 plan/2（C3 前置）：`AssemblyPlan` 增加 schema/granularity/rankerVersion/provenance/E 模型（executor、inputs_digest、produces、gate），`PlanModel.parse` 按 schema 分派 v1/v2，未知版本 NF-E-001；v2 校验 executor 白名单、gate 步必带 gate{prompt,block_on}、inputs_digest 与 ranker_version 形状；`formIssues` 对 v2 增 NF-ASM-013（paragraph/slot 未实现）与 gate 缺失判据。修 `SampleSeederTest` 写死 pack 版本 1.0.0（随包升 1.1.0 后误红）→ 改为读 assets 清单版本。Android JVM 新增 9 条用例，全量 706 用例 failures=0
surface: app/android
