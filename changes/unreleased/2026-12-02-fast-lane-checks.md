type: feat
note: 快车道顺带给出「这次改动会碰到哪些 check」：`verify_fast` 调 `check_reads` 静态读面推导，在计划里加一行受影响 check 号（明确标注「仅提示；子集运行需作者批准」），JSON 面加 `affected_checks` 字段。映射缺失或推导异常时静默降级为空，不影响快车道主流程。补 1 条消息用例
surface: scripts
