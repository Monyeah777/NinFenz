# conformance 刷新记录（2026-12-13）

## 结果

以下为**节录/重排**，非 CLI 逐字输出（实际输出带 `== nf conformance --write ==` 头与两格缩进）；数值已复核正确：

```text
python scripts/nf.py conformance --write
报告已写入：protocol/conformance_report.json
verdict：conformant（27/27 契约通过）
root=c7f149c478e907c8
```

复核（**节录/重排**：实际输出为 `== nf conformance（一致性报告）==` + `conformant · 27/27 契约 · root=…`，并逐条列出 27 个契约行）：

```text
python scripts/nf.py conformance
→ 27/27 契约通过
```

## 批准状态

`approve --verify` 原文**节录**（完整行还带 `（修复指引：重新批准）` 与 `== nf approve --verify（1 条）==` 头）：

```text
python scripts/nf.py approve --verify
[FAIL] 批准已失效（对象内容已改）：protocol/conformance_report.json
```

原批准：

```text
by Monyeah777
2026-12-12
重封缄：modeling 文档现状数字按 nf model
```

## 后续

> 沿革（2026-12-13 20:26 前状态，已作废）：当时只重批不够——协议层回执已过期（`STRATEGY.md` 与 `conformance_report.json` 的内容摘要均已变）；现行顺序以 `freeze_chain` 为准、见台账 §四 4.6，「先回执后批准」写法不再使用。

收口顺序已按「是否入仓」拆成两条路径，**顺序真源只保留一处**：`protocol/release_policy.json` 的 `freeze_chain`（本件与台账均只转述）。命令序列见 `results/app/2026-12-13_worktree-ledger-gate-chain.md` §四 4.6，本件不重复，避免第二份顺序真源。路径 A = 两份新结果记录不入仓（`approve → approve --verify`，当前 root `c7f149c4` 有效）；路径 B = 入仓（按内建冻结链，commit 后 `conformance --write → approve → receipts --write`，末尾 `approve --verify`）。末尾批准均由作者本人执行。

## 纪律

- 未冒充作者批准。
- 未 commit、未 push。
