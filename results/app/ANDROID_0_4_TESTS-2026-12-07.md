# Android 0.4 JVM 单测全量（2026-12-07）

| 项 | 值 |
|---|---|
| 命令 | `cd app/android && ./gradlew :app:testDebugUnitTest` |
| 结果 | BUILD SUCCESSFUL（1m12s） |
| 测试类 | 518 |
| 用例 | **2029** |
| 失败/错误 | **0** |
| 跳过 | 2 |
| 报告 | `app/android/app/build/reports/tests/testDebugUnitTest/`、Paparazzi `.../paparazzi/debug/index.html` |

## 口径

- 这是 JVM/Robolectric/Paparazzi 单测全量，不是 `connectedAndroidTest` 真机仪器测试。
- 真机/模拟器 QUICK→导出冒烟见 `ANDROID_0_4_SMOKE-2026-12-07.md`。
- 仍不能替代 34 Detail 真机走查、TalkBack、OCR、长文性能。
