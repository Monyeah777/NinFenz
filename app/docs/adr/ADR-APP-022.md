# ADR-APP-022：Win/mac 原生双端与多语言分层

| 项 | 值 |
|---|---|
| 编号 | ADR-APP-022 |
| 状态 | accepted |
| 日期 | 2026-12-09 |
| 范围 | Windows / macOS / Android 桌面与端壳 |
| 上位 | ADR-APP-002（Rust 核心）、ADR-APP-007（领域 IDE）、ADR-APP-019（能力对齐不共享 UI） |

## 背景

桌面 Compose 只有 13 个顶层入口、59 个测试；Android 有 38 个 Detail、2037 个测试；38 个功能模块中 34 个只有 Android evidence。桌面需要覆盖 38 模块并达到 2× 能力分，原 Compose 单栈无法同时满足原生 OS 深度和功能速度。

## 决策

1. Windows UI/壳用 **C# / .NET 8 / WinUI 3**；macOS 用 **Swift / SwiftUI + AppKit**；Android 保持 **Kotlin / Compose**。
2. 语义只在 **Rust `nf-app-core`**；三端经 JSON C ABI 调用，不复制 import/assemble/validate/export/pack。
3. 不共享 UI；共享契约/schema 与 golden fixtures；DTO 薄层手写，所有语言 round-trip 同一组 fixtures。
4. `app/shared` Kotlin 只保留 Android/参考用途；原生桌面不再依赖它。
5. 旧 `app/desktop` Compose 保留为 reference，原生 P0 完成后退出发布面。
6. 版本单一真源 `app/version.properties`；桌面/Android 同版本 `0.4.0-preview.2`。
7. 平台适配（文件、打印、Keychain、Shell、文件关联）在各原生端，不进入 core。

## 后果

- 正面：原生 OS 深度、2× 桌面能力、清晰语言分层。
- 代价：三套 UI；旧 Compose 代码/测试基本不计入新版；.NET SDK/Xcode 工具链与 CI 矩阵扩大。
- 反转条件：若 2× 桌面目标被取消，可回到 Compose 单栈；本 ADR 随之 superseded。
