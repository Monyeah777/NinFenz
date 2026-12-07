# ADR-APP-016：App-facing op allowlist 与 engine-only 分层

| 项 | 值 |
|---|---|
| 编号 | ADR-APP-016 |
| 状态 | accepted |
| 日期 | 2026-12-07 |
| 范围 | App / CLI / MCP 的 op 消费面 |
| 上位 | `app/docs/CLI.md`、`app/docs/CONTRACT.md` |

## 背景

核心有 127 op；Android 实际调用约 43 个，73 个既无 UI 也无专用 CLI；23 个纯计算 op 被标成 `fs_write`，导致 MCP/能力闸过度拦截。`NfProDetail` 还直调 `Core.bridge.call` 绕过 `safeCall`。

## 决策

1. 新增 `app/fixtures/app/ops.json`：App-facing allowlist（约 43 个），生成三端客户端；其余标 `engine-only`，只经 `nf dev run` / `nf_op` / 专用 CLI 触达。
2. App 不得直接调 allowlist 外 op；所有调用走共享 `safeCall`（能力闸 + 错误归一）。
3. `side_effect` 由代码路径/显式审计表生成；“标写必须能落盘、标读不得写”由测试守门；修正 23 个误标。
4. 保留 JSON-C ABI（ADR-011）；不引入 UniFFI。新增 op 先登记 `nf-tools.json`，再进 allowlist 或标 engine-only。
5. 删除重复：`sdir-export/sdir-load`、`plan-solve/contract-solve`、`report-fidelity/report-a11y` 各保留一个公开语义，其余 internal。

## 后果

- 正面：App 面收敛、权限可控、CLI/MCP 不被误闸；新 op 有明确归属。
- 代价：73 个 op 不再“看起来都能在 App 用”；App 功能扩展必须先改 allowlist。
- 复审：每次新增/删除 op；`nf-tools.json` 与 allowlist 不一致即红。

## 证据落点

`app/nf-tools.json`、`app/fixtures/app/ops.json`（待建）、`app/tests/test_nf_tools.py`、`app/core/src/ops/mod.rs`。
