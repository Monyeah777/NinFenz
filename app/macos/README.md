# NF Studio macOS（Swift / SwiftUI + AppKit）

状态：原生工程骨架。**Swift/Xcode 只在 macOS 可用**；本机 Windows 未验证。

## 目标

- macOS 端壳：Swift / SwiftUI + AppKit。
- 语义只经 `libnf_app_core.dylib` 的 C ABI（JSON 信封）；不复制 Rust 业务。
- 平台适配：NSOpenPanel、打印、Keychain、Services、公证。

## 目录

```
Package.swift
Sources/NFStudioCore/   # C ABI + JSON envelope
Sources/NFStudioApp/    # SwiftUI shell（待补）
Tests/NFStudioCoreTests/
```

## 工具链

- macOS 14+，Xcode 16+（Swift 5.10+）
- 构建核心：`cargo build --release --manifest-path app/core/Cargo.toml --target aarch64-apple-darwin`

## 验证

```bash
swift test --package-path app/macos
```

## 边界

- 未签名/未公证 DMG 只能标 unsigned RC。
- 不把 Compose 桌面当 macOS 端壳；旧 `app/desktop` 仅 reference。
