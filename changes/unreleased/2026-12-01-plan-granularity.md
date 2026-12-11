type: feat
note: plan/2 增 granularity（0.4 B2）：顶层 {module,paragraph,slot}，缺省 {true,false,false}，进 digest；graph-compile 接受 granularity 入参（未知键/非布尔 → NF-E-003 exit 2，v1 计划不产出该字段）；执行器对 paragraph/slot=true 一律 fail-closed（新增 NF-ASM-013，exit 3），不静默忽略；正反夹具各补（缺键/非布尔），CLI.md 与 CONTRACT.md 同步，Rust 新增 4+2 条测试
surface: app/core
