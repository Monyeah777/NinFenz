# Android 0.4 monkey 冒烟（2026-12-07）

| 项 | 值 |
|---|---|
| 设备 | `nf-api36` AVD（API 36） |
| 构建 | debug APK |
| 命令 | `adb shell monkey -p dev.ninfenz.mobile --throttle 150 -v 300` |
| 事件 | 300 |
| 耗时 | 17.8s |
| CRASH / NOT RESPONDING | 0（monkey 日志） |
| FATAL EXCEPTION | logcat 无匹配 |
| 进程 | 结束后仍存活（pid 2047） |

## 口径

- 这是随机事件冒烟，不是功能验收；无法证明每个 Detail 正确。
- 未覆盖 TalkBack/OCR/长文性能/真机。
- 仅证明这 300 个随机事件未导致崩溃/进程退出。
