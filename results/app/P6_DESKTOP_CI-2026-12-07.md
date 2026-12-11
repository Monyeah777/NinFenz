# P6 桌面三端 CI（2026-12-07）

> 状态：CI 构建面已落；签名/公证仍需证书与 Apple 环境。

## 1. 交付

`.github/workflows/app-desktop.yml`：

- matrix：`windows-latest`、`macos-latest`；
- Rust core 构建（macOS 显式 aarch64-apple-darwin）；
- JDK 21 + Gradle `test`；
- Windows `packageMsi`、macOS `packageDmg`；
- 上传 msi/dmg 工件（7 天）。

## 2. 边界

- 不签名、不公证；`NotSigned` 仍是当前状态。
- macOS 只 arm64；Intel 不做。
- 工作流改动需 push 后在 GitHub Actions 实跑；本机 Windows 只做 YAML 解析与本地构建。
- 本地：`./app/desktop/gradlew test packageMsi` 通过；40 tests。

## 3. 下一步

1. Windows Authenticode 证书 secret；签名步骤。
2. Apple Developer ID/notarytool/staple secret；公证步骤。
3. 产物哈希/校验和与 release notes。
4. 签名/公证步骤见 `app/docs/RELEASE_SIGNING.md`；证书/密钥未提供前保持 `OPEN`。

## 3.5 MSI 管理安装校验（2026-12-07）

- `msiexec /a NFStudio-0.1.0.msi /qn TARGETDIR=.nf-logs/msi-extract` 成功解包；
- 产物含 `NFStudio/NFStudio.exe`；
- 主 jar `nf-studio-*.jar` 内含 `native/nf_app_core.dll`（6,375,220 B）与 `CoreBridgeJna`，运行时解包到临时目录；
- 没有做系统级安装；未签名状态不变。
- 启动冒烟：从解包目录运行 `NFStudio.exe`，进程保持存活 8s 后手动结束（pid 18640）；未做 UI 断言，只证明 jpackage 解包可启动。

## 3.6 发布门禁

```bash
python app/scripts/release_gate.py --manifest results/app/RELEASE_ARTIFACTS-2026-12-07.json
python app/scripts/release_gate.py --manifest results/app/RELEASE_ARTIFACTS-2026-12-07.json --allow-unsigned  # 仅内部 RC
```

- 校验 size/sha256；
- APK 用 `apksigner verify`，AAB 用 `jarsigner -verify -strict`（英文 locale 防误判），MSI 用 `Get-AuthenticodeSignature`，Dmg 在 Windows 标 `unknown`；
- 未签名默认 exit 1；`--allow-unsigned` 只给内部 RC；
- 测试 `app/tests/test_release_gate.py` 2 条；2026-12-07 严格门禁结果 `RELEASE_GATE-2026-12-07.json`：hash ok、APK/AAB/MSI 全 unsigned、exit 1。

## 4. 实跑记录（2026-12-07）

- Windows `desktop-windows-latest`：**通过**（6m17s；core 构建、desktop tests、packageMsi、上传工件）。
- macOS `desktop-macos-14` 初次失败（runner 标签不支持）；改为 `macos-latest` 后 **desktop-macos-latest 通过**。
- 第二次运行：Windows **5m22s 通过**，macOS **通过**；工件：
  - `NFStudio-0.1.0.msi` 67,666,433 B（Windows）
  - `NFStudio-1.0.0.dmg` 76,458,967 B（macOS arm64）
- **最新（shared/allowlist/授权后）**：run `47826801516` Windows/macOS 均通过；工件：
  - `NFStudio-0.1.0.msi` 67,781,297 B，sha256 `720a4504…0144`
  - `NFStudio-1.0.0.dmg` 76,582,134 B，sha256 `0171fa87…5e0f`
- 最新 `app-ci` run `47827525011`：**success**（python-app 1597 passed、android-jvm、app-gates）。
- 工作流加 `release gate (unsigned RC)`：构建后生成 `ci-release.json`，跑 `release_gate --allow-unsigned`；run `47829677134` Windows/macOS **均 success**，门禁步骤通过。
- **最新（IADE Ed25519 后）**：run `47984107739` Windows/macOS 均 success；`app-ci` 47984107711 success；工件哈希见 `CI_ARTIFACTS-2026-12-07.json`。
- 哈希见 `results/app/CI_ARTIFACTS-2026-12-07.json`；两者均未签名/未公证。
- `app-ci` run `47788261980`：python-app/rust-core/app-gates 通过；android-jvm 首次因 Paparazzi Maven 工件网络拉取失败（98 classMethod）， rerun 后 **success**。该失败是环境网络，不是断言失败。
