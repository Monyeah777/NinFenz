# V6-58 统一任务中心 fixtures

- `root/inputs/`：五类受控任务的输入样例（import=JSON 数组；assemble=sections JSON；export/ai=UTF-8 文本；ccos=JSON object）。
- 任务本身不预置在 `root/task-center/`：用 CLI/MCP/Studio 提交后生成 `<root>/task-center/{tasks,events,artifacts,control}/`；schema 正反例见 `app/fixtures/schema/{valid,invalid}/nf-task-center*`。
- 真源 schema：`app/schema/nf-task-center.schema.json`（记录）、`nf-task-center-operation.schema.json`（submit/run/cancel/retry 回执）、`nf-task-center-list.schema.json`、`nf-task-center-log.schema.json`、`nf-task-center-verify.schema.json`。
- 错误码：`app/schema/error_codes.json` 的 NF-TC-001..104（请求非法/任务不存在/被改/缺 confirm/空 reason/存储失败/并发 runner/幂等冲突/操作拒绝/复核 issues/输入缺失/输入不合契约/产物写失败/内部错误）。
- 任务记录 digest：`task_digest = sha256(canonical(record 去掉 task_digest))`；事件链：`event_digest = sha256(canonical(event 去掉 event_digest))`，`prev_digest` 指向前一事件（首项 64 个 0）；产物 `digest = sha256(实际文件字节)`，`path` 为 root 相对 POSIX 路径。
