# P6 桌面三端 CI（2026-12-07）

> 状态：CI 构建面已落；签名/公证仍需证书与 Apple 环境。

## 1. 交付

`.github/workflows/app-desktop.yml`：

- matrix：`windows-latest`、`macos-14`；
- Rust core 构建（macOS 显式 aarch64-apple-darwin）；
- JDK 21 + Gradle `test`；
- Windows `packageMsi`、macOS `packageDmg`；
- 上传 msi/dmg 工件（7 天）。

## 2. 边界

- 不签名、不公证；`NotSigned` 仍是当前状态。
- macOS 只 arm64；Intel 不做。
- 工作流改动需 push 后在 GitHub Actions 实跑；本机 Windows 只做 YAML 解析与本地构建。
- 本地：`./app/desktop/gradlew test packageMsi` 通过；33 tests。

## 3. 下一步

1. Windows Authenticode 证书 secret；签名步骤。
2. Apple Developer ID/notarytool/staple secret；公证步骤。
3. 产物哈希/校验和与 release notes。

## 4. 实跑记录（2026-12-07）

- Windows `desktop-windows-latest`：**通过**（6m17s；core 构建、desktop tests、packageMsi、上传工件）。
- macOS `desktop-macos-14`：启动即失败，日志 `The configuration 'macos-14-arm64-us-default' is not supported`；已把矩阵改为 `macos-latest` 重跑。
- 结论：Windows CI 构建链已实跑通过；macOS 仍需确认 runner 标签/架构，未产出 Dmg。
