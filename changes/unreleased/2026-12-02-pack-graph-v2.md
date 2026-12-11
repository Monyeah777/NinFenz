type: feat
note: 随包管线升 v2 + App 管线图双版本：creator-pack 1.1.0 → 1.2.0，`pipeline/main.nfg.json` 改 `nf-pipeline-graph/2`（gate 节点补 `gate{prompt,block_on}`），于是默认产物的 `graph-compile` 直接出 `plan/2`——执行器/召回/替换这条链路在随包资产上真正可用（此前要内存里升 v2 才能跑）。App `GraphModel` 支持 v1/v2 双版本解析并原样回写（schema/gate/op 不丢），新建图默认 v2；补齐 4 条模型用例。端到端用例改为直接吃随包 v2 图，并断言「随包图退回 v1 就红」
surface: app/android
