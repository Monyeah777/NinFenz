# scripts/nf_commands（CLI 绞杀者分片）

`scripts/nf.py` 是唯一稳定入口；命令体已全部按绞杀者模式迁到这里，入口只保留兼容壳。

## 现状（2026-12-14 · U-089 收口）

- `nf.py` 中全部 `_cmd_*` 都是薄壳；契约测试断言「没有任何未迁的 `_cmd_*`」。
- 本目录共 **78 个命令分片**（1 分片 = 1 命令或 1 个命令族）。
- 旗标读取随命令体一起迁移；`test_nf_cli` 的「声明旗标必须被读」判据已覆盖本目录。

## 分片契约

1. 每个 `<cmd>.py` 暴露 `run(...) -> int`；`nf.py` 的 `_cmd_<cmd>` 是薄壳：软导入该分片，缺件时给修复指引并返回 2。
2. 优先显式传参（root / machine_fail / rel_out 等）；不把 `nf.py` 的私有 helper 当隐式库。
3. 有状态的命令族分片（`label` / `revocations` / `evidence` / `shell`）由 `run()` 把注入实现写入模块全局后再分派；这样族内 helper 保持原名、可整族搬运。
4. 迁移后用 `test_nf_cli` + `test_nf_commands_contract` + `nf verify` 验证。

## 已迁分片（81）

`agent` · `approve` · `assemble` · `assertions` · `asset` · `attest` · `audit` · `bench` · `changelog` · `check` · `cog` · `cognition` · `combine` · `completion` · `conformance` · `daemon` · `decide` · `decisions` · `demo` · `design` · `design_audit` · `diff` · `doctor` · `domain` · `domain_pack` · `driver` · `endpoint` · `events` · `evidence` · `explain` · `handover` · `help` · `impact` · `import_cmd` · `interop` · `keywords` · `knowledge` · `label` · `layers` · `library` · `license` · `lint` · `locales` · `lsp` · `market` · `model` · `module` · `nfal` · `output` · `patterns` · `pipeline` · `plan_token` · `postmortem` · `preset` · `receipts` · `register` · `related` · `release` · `rename` · `render` · `resolve` · `review` · `revocations` · `rfc` · `run_cmd` · `score` · `serve` · `shell` · `sig` · `spec` · `state_front` · `stats` · `st_validate` · `telemetry` · `toolface` · `transparency` · `verify` · `who_refers` · `wiki` · `workloop` · `worldmodel`
