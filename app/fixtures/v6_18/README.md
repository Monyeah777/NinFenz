# V6-18 做法升级与迁移夹具

- `recipe_v1.json` / `recipe_v2.json`：同 id `rcp-upgrade-demo` 的 1.0.0 → 2.0.0（major；新增 required 参数 `audience`、enum 放宽、max_words 默认 1200→1500、spec digest 变更、modules 增 mod-bb、assets tone digest 变更、output_presets 增 report-default）。
- `order_v1_released.json`：引用 v1 的已 release 生产单（canonical bytes 入 root/orders 后 canonical digest 固定）。
- `expected_diff.json`：真实核心 `recipe-diff` 捕获（diff_digest 可复算）。
- `expected_preview.json`：补 `parameters={tone:casual,max_words:2000,audience:expert}` 后的只读预览（impact=compatible、can_build=unknown）。
- `expected_preview_needs_changes.json`：不传 parameters（沿用旧单参数）的预览（impact=needs_changes、NF-PARAM-002 `$.audience`）。

测试：`app/tests/test_v6_18_e2e.py`（真实 core/CLI/MCP）；静态契约：`app/tests/test_v6_18_contract.py`。
