type: feat
note: nf-run/1 提为正式契约（0.4 B3）：新增 app/schema/nf-run-state.schema.json（status 三态 stopped|awaiting_gate|completed、step 两态 pending|done、无时间戳/无绝对路径），四个 op 在写盘前与读盘后都自检（不过 → NF-E-002 exit 3，原 exit 2 按 error_codes 表对齐）；计划形状（pipeline 三元组 + 每步 id/node/executor）在入口校验（NF-ASM-008 exit 1），非法计划不再流进状态文件；dry_run 真正可省 run_dir（契约早已这么写，实现漏了）；补 kill -9 后 resume 收敛、跨进程续跑、手改 run.json 被拒、同输入 run.json 逐字节一致共 5 条 Rust + 3 条 Python 用例
surface: app/core
