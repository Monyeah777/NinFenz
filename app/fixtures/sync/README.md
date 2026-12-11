# 同步包夹具

- `android-export-2026-12-07.zip`：Android 0.4 模拟器实际导出的 `nf-sync-bundle`（project `demo-project` + 1 draft + 1 asset，2038 B）。
  来源命令：PortableScreen → 导出同步包；用于桌面 `SyncService` 的真实跨端导入回归。
  仅测试夹具，不含真实作者内容。

- `desktop-roundtrip-2026-12-07.zip`：桌面 `SyncService` 导入 Android 夹具、把 draft 文本改为 `desktop edit` 后导出的 zip。
  来源测试：`SyncServiceTest.writesModifiedBundleForAndroidWhenRequested`（需 `NF_SYNC_EXPORT_PATH`）；用于 Android 导入/冲突实机回归。
