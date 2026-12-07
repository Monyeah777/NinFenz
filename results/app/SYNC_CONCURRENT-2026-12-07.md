# 同步并发合并（2026-12-07）

> 目的：验证有本机 base 时，两端改**不同块**能自动合并；改同块仍冲突。

## 不同块

1. 源项目 draft：`b1=A, b2=B`；
2. 导出→目标导入，双方都有 base；
3. 源改 `b1=A2`，目标改 `b2=B2`；
4. 源导出增量 zip，目标导入；
5. 结果：目标 draft 同时含 `A2` 与 `B2`，无冲突。

测试：`SyncServiceTest.concurrentDifferentBlocksAutoMerge`（真实 FFI）。

## 同块

已有 `SyncServiceTest.exportInspectImportAndConflict`：两端改同一块 → 冲突，需显式 local/remote；不自动覆盖。

## 边界

- 这是顺序执行的并发模拟（先改两边，再导入），不是实时协作。
- 同块不会自动产生合并文本，仍需选择。
