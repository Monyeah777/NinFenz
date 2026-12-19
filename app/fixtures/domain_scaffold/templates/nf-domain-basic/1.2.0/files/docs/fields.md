# {{title}} 字段说明（{{template_name}}@{{template_version}}）

域包 `{{name}}`（id `{{id}}`）的领域数据对象（`additionalProperties: false`）：

| 字段 | 类型 | 必填 | 约束 |
|---|---|---|---|
| `title` | string | 是 | 1..120 字符 |
| `status` | string | 是 | draft / active / done |
| `priority` | integer | 否 | 1..5 |
| `owner` | string | 是 | 1..80 字符（1.1.0 起必填） |
| `labels` | string[] | 否 | 每项 1..40 字符，最多 8 项（1.2.0 新增） |

样例见 `examples/sample.json`；契约测试见 `tests/test_contract.py`。
