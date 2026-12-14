# scripts/nf_commands（CLI 绞杀者分片）

`scripts/nf.py` 是唯一稳定入口；命令体按绞杀者模式逐步迁到这里，入口保留兼容壳。

## 分片契约

1. 每个 `<cmd>.py` 暴露 `run(args, root: str) -> int`，只依赖 `core.*` 与标准库。
2. `scripts/nf.py` 里的 `_cmd_<cmd>` 是薄壳：软导入该分片，缺件时给修复指引并返回 2。
3. 不把 `nf.py` 的全局常量/私有 helper 当作隐式库；需要时以参数显式传入（如 `layers` 的 `machine_fail`）。
4. 旗标读取随命令体一起迁移；`test_nf_cli` 的「声明旗标必须被读」判据已覆盖本目录。

## 已迁分片

`rfc` · `conformance` · `transparency` · `layers` · `stats` · `endpoint` · `driver` · `review` · `workloop`

新增分片时先加 `run(args, root)` 与薄壳，再跑 `nf verify` + `test_nf_cli` + 本契约测试。