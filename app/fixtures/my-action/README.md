# V6-60 我的动作（nf-my-action/1）fixtures

- `read-proof.json`：命名参数（topic 必填 string、limit 默认 integer）+ `{{param}}` 整值占位；两步只读 op（canonical）。
- `write-proof.json`：读步骤 + 写步骤 `task-center-submit`（args 里显式 confirm=true + 非空 reason；**不是** runner 自动添加）+ 后续只读步骤 `task-center-list`。

两份都是 `nf my-action save --file <json>` 的动作规格（`{name,description,params,steps}`，不是存好的 nf-my-action/1 记录）。
运行 write-proof 的写步骤需要：`--approve s2` + 环境变量 `NF_CAPABILITY_GRANT` 指向允许 `edit` 的 nf-capability-grant/1 会话授权；缺任一则该步 blocked 并停。
