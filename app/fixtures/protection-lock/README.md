# V6-61 保护锁样例（nf-protection-lock/1）

- `lock-record.json`：真实 core 输出的一条 active path 锁记录（target=d说明文档；digest 为锁定时整文件字节 sha256；lock_digest 封存记录）。
- `guard-blocked.json`：同一锁下 check-change 的 nf-protection-guard/1 blocked 报告（NF-PL-030；violation 带 lock_id/kind/path/reason/locked_by/fix/locked_digest/before_digest/after_digest）。
- 权威正/反 schema 夹具见 `app/fixtures/schema/valid|invalid/nf-protection-*`；完整语义与错误码见 `app/docs/CLI.md` §57 与计划 §10。

复现：先 `nf protection-lock digest --kind path --path docs/final.md`，再 `create ... --digest <hex> --by human:alice --reason R --confirm`；被锁后 `candidate-accept` / `action-apply` / `projection-reproject` 命中即 blocked 零写零回滚，release 具名+原因后可写。
