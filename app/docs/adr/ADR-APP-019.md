# ADR-APP-019：三端“能力对齐”，不共享全部 UI

| 项 | 值 |
|---|---|
| 编号 | ADR-APP-019 |
| 状态 | accepted（桌面 UI 栈由 ADR-APP-022 修订） |
| 日期 | 2026-12-07 |
| 范围 | Android / Windows / macOS UI 架构 |
| 上位 | ADR-APP-002（共享核心 Rust / 端壳 Kotlin-CMP） |

## 背景

Win/Mac 方案建议 Compose Multiplatform 与 Android 共享 UI/状态/领域；但 Android 已有 566 个 Kotlin 文件、34 个 Detail、12 个编辑器 pane。整体迁 CMP 等于重写，风险远大于收益。

## 决策

1. 三端共享 **领域/数据层**（KMP：Project/Draft/Route/Command/Sync/Format），共享核心 Rust；UI 各自原生 Compose。
2. “功能对齐”= 能力矩阵 P0 100% 可达，不是界面逐像素一致；移动专属（拍照/OCR/分享接收）标例外。
3. 共享设计 token/组件规范可复用，但不强制同一套 Composable。
4. 每个能力以 `features.json` 的 platform 字段验收；未实现写 no/partial，不写 yes。

## 后果

- 正面：避免 566 文件 UI 重写；三端可独立演进；核心/数据一致。
- 代价：UI 仍需两套维护；需要 golden/parity 测试防漂移。
- 复审：若未来统一 UI 收益被证据支持，另立 ADR；当前不做。

## 修订

2026-12-09：桌面 UI 改为原生 WinUI/SwiftUI（ADR-APP-022）；“三端共享领域、UI 各自原生”仍成立，但桌面不再用 Compose。

## 证据落点

`app/android/app/src/main/java`、`app/desktop/src/main/kotlin`、`docs/PARITY.md`（待建）。
