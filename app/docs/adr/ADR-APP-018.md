# ADR-APP-018：Windows 先签名 MSI；MSIX/Store 后置

| 项 | 值 |
|---|---|
| 编号 | ADR-APP-018 |
| 状态 | accepted |
| 日期 | 2026-12-07 |
| 范围 | Windows 分发 |
| 上位 | ADR-APP-010（Apple Silicon 优先 / Windows x64 先发） |

## 背景

Win/Mac 方案推荐 MSIX/Store 或 MSI/EXE + Authenticode；当前产物是未签名 MSI，Store 账号/审核/沙箱成本高，且 1.0 需要直接销售/侧载。

## 决策

1. 1.0 先发 **Authenticode 签名 MSI**（x64，per-user，文件关联）；不把 Store 作为阻塞。
2. MSIX/Store 作为后续渠道；若上 Store，另做沙箱/文件权限/许可适配。
3. 自动更新必须签名；无签名更新禁止。
4. 签名证书/时间戳由作者提供；本机无证书时状态为 `OPEN`，不得声称已签名。

## 后果

- 正面：最快可卖/可侧载；不依赖 Store 审核。
- 代价：SmartScreen 声誉需积累；OV/EV 证书成本；MSIX 延后。
- 复审：Store 渠道需求明确、或证书/审核条件变化时。

## 证据落点

`app/desktop/build.gradle.kts`、`app/scripts/sign_windows.ps1`、`app/scripts/RELEASE_EVIDENCE.md`。
