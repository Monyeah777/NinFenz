type: feat
note: C3 后端切片：新增 op `plan-replace`（三方合并 old/new/edited + decisions；三条规则：下层未改跟随、人改过保留、两边都改报 NF-ASM-014 exit 1 由 decisions 裁决；输出 nf-plan-replace/1 台账 adopted/kept/added/removed/resolved + 重算 digest 的 plan/2，合并结果过 schema 自检）。同时把 `step.inputs_digest` 的口径扩到 inputs/outputs/params/executor/module——此前换模块（输入输出参数都不变）会算出同一摘要，`assemble-resume` 看不到变化、静默沿用旧产物并报 completed；现在换模块必然让该步与下游 stale（NF-ASM-011），recompute 只从首个 stale 步往下跑、上游产物逐字节不变。新增错误码 NF-ASM-014；Rust 新增 8 条 plan-replace 用例（含替换后 resume 只重算下游的联动用例）；nf-tools 重生成（op 101、none 58）
surface: app/core
