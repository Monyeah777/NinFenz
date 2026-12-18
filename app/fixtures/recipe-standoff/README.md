# V7-20 recipe-standoff fixture

`root/` 是真实 `<root>` 数据根形态，全部由 V7-14 `debug_session.artifact_for` 同一公式生成（run_id = plan_digest[:16]）：
- `root/runs/po_standoff-demo/r1`（做法 A，步骤 S01/S02，recipe `rcp-standoff-a@1.0.0`）
- `root/runs/po_standoff-demo/r2`（做法 B，步骤 S01/S02/S03，recipe `rcp-standoff-b@1.0.0`）
- `root/runs/po_standoff-demo/r3`（做法 C，与 A 同 recipe、不同 params/结果）
- `root/runs/po_other-demo/r1`（其他订单，用于不同单拒绝用例）
- `root/recipes/rcp-standoff-a.1.0.0.json` / `rcp-standoff-b.1.0.0.json`（nf-recipe/1）

`drafts/draft-two.json`、`drafts/draft-three.json` 是 `nf recipe-standoff create` 的合法 draft（2/3 个备选）。
全部文件为 canonical JSON（UTF-8、无尾换行；result.md 为 UTF-8 文本）；tests/test_v7_20_e2e.py q01 对账 run/plan/provenance/recipe schema 与 artifact_for。
V7-19 child run 备选在测试中由 `nf run-replay` 动态生成（`replayed-runs/<rr_...>/`），不在 fixture 静态落盘。
