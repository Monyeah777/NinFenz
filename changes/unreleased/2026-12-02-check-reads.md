type: feat
note: 阶段 E 影响闭包（不碰门禁判据）：`scripts/check_reads.py` 从 verify.sh 静态推导每条 check 的读面 → `protocol/check_reads.json`（57 条，其中 23 条抽不到具体读面标 always_run）；提供 `--check`（golden 比对）、`--affected`（改动 → 受影响 check）、`--explain`。抽取只收「真实存在」的路径，防示例串/已删除路径变成假读面；6 条测试覆盖可重生成、覆盖连续、读面存在、always_run 一致、命中与 always_run 全含。CONTRIBUTING 增「改动前先看影响闭包」。不改 verify.sh、不加 --only：按 check 选跑需要 fail-closed 的子集开关，留作下一刀
surface: scripts
