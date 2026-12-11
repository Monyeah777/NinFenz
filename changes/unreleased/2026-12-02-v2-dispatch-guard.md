type: test
note: 给「写死 v1」这类 bug 补回归闸：凡是有 `-v2` 兄弟的 schema（当前 plan 与 pipeline-graph），核心源码里不得出现 `validate("<base>", …)` 直接调用，只允许 `validate_auto` 分派；并断言分派表真的登记了 v2 与 v1 回退（否则上一条是空判据）。扫完全仓：无其它同类硬编码残留
surface: app/tests
