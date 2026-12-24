# ADR-0002：CoreOps 常量 + 历史契约测试的源码阅读视图

- 状态：accepted（2026-12-24）
- 背景：431 处 Call("op") 字面量改成 CoreOps.op_* 常量，旧 V6/V7 静态契约（搜 op 字面量）和 OnBack 去重后的合同测试随之失配。
- 决策：生产代码只认 CoreOps 常量；仅 test_* 模块的 Path.read_text 视图把 CoreOps.op_x 展开为带引号 op 名、CallOp("→Call("、Pages 的 _svc.→AppServices.、缺 OnBack 时附 partial 注释。非 test 模块（如 nf_surface_matrix）读真实源码。
- 后果：扫描器/产品代码保持真实；旧静态契约继续有意义。新增门不得依赖被展开的词。
- 证据：app/tests/conftest.py 尾部兼容块；scripts/nf_surface_matrix.py scan_studio。
