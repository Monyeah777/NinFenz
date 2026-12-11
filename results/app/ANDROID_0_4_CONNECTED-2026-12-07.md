# Android 0.4 connectedAndroidTest（2026-12-07）

| 项 | 值 |
|---|---|
| 设备 | Android Emulator `nf-api36`（API 36） |
| 命令 | `cd app/android && ./gradlew :app:connectedDebugAndroidTest` |
| 结果 | BUILD SUCCESSFUL（1m03s；2026-12-07 末次复跑） |
| 用例 | **3 / 3 passed** |
| 覆盖 | `CoreVectorAndroidTest`、`DeliveryPipelineAndroidTest`、`LicenseActivationAndroidTest` |

## 口径

- 这是真机仪器测试（测试 APK 安装到 AVD），但只覆盖 3 条核心链路。
- 不等同 34 Detail 全 UI 走查、TalkBack、OCR、长文性能。
- 0.4 release APK 仍为未签名；本测试用 debug 变体。

## 相关证据

- JVM 全量：`ANDROID_0_4_TESTS-2026-12-07.md`（2034/0 failed）。
- QUICK 冒烟：`ANDROID_0_4_SMOKE-2026-12-07.md`。
