# Android 0.4 真机/模拟器冒烟（2026-12-07）

> 目的：验证 0.3.8 的“填完槽位没有装配入口”在 0.4 免费路径已修。
> 口径：`nf-api36` 模拟器（API 36），安装 **debug 签名**的 0.4 release APK；不是发布签名，不是 2029 测试全量。

## 1. 环境

| 项 | 值 |
|---|---|
| 设备 | Android Emulator `nf-api36`（API 36） |
| APK | `app-release-unsigned.apk` 用 `~/.android/debug.keystore` 测试签名 |
| 包 | `dev.ninfenz.mobile`，versionName `0.4.0-preview.1` |
| 网络 | release manifest 无 INTERNET |

## 2. 操作与结果

1. 启动 App，进入 QUICK。
2. 在“素材”输入 `Hello world. This is a free assembly test.`。
3. 点“生成”。
4. 结果：
   - 显示 **“已生成”**、**“已归档到项目 hello”**；
   - 结构卡片显示 `5 节 · 长文`；
   - 管线卡片显示 `5 步 · 2 模块`（素材 → 切片 → 装配 → 本地质检 → 交付门）；
   - 下方出现 **继续编辑 / 阅读 / 导出** 入口。
5. 点“导出”：
   - 导出中心显示 `md · result.md`；
   - **“导出校验通过：result.md · 4abaa8797aea”**；
   - 最近导出成功 `1 / 共 1`。

## 3. 结论

- 0.4 免费 QUICK 路径**有装配结果与导出入口**；0.3.8 的阻断在本次冒烟中未复现。
- 未验证付费/Pro、全部 34 Detail、OCR 真机、TalkBack、长文性能。
- 该 APK 是 debug 签名测试包；发布仍需作者正式 keystore。

## 4. 证据

- UI dump：`.nf-logs/emu/ui2.xml`、`ui3.xml`、`ui4.xml`；
- 截图：`.nf-logs/emu/export.png`。
