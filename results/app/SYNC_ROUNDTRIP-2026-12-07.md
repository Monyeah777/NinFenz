# 同步往返实测（Android → 桌面 → Android，2026-12-07）

> 结论：**顺序双端往返成功**；不是两端同时编辑/自动实时同步。

## 1. 路径

1. Android 模拟器 QUICK 建项目 `demo-project`，PortableScreen 导出 `android-export-2026-12-07.zip`（2KB，2 objects）。
2. 桌面 `SyncService.importBundle` 导入该 zip；改 draft 文本为 `desktop edit`；删 state/base 后导出 `desktop-roundtrip-2026-12-07.zip`（2.1KB）。
3. Android 把该 zip 推到 Download，PortableScreen 导入：
   - 出现 `draft:d_ac9ca43aeb41` 冲突；
   - 三栏：`base: | local: Sync | remote: desktop edit`；
   - 逐对象选“远端覆盖” → “应用逐项选择”；
   - 显示“已导入 3 个对象”。
4. `run-as` 读取 `files/drafts/d_ac9ca43aeb41/draft.json`：`blocks[0].text == "desktop edit"`。

## 2. 证据

- Android 导出实机：`ANDROID_SYNC_EXPORT-2026-12-07.md`。
- 桌面导入 Android 实际包：`P4_SYNC-2026-12-07.md`、`SyncServiceTest.importsRealAndroidExportFixture`。
- 桌面修改后包：`app/fixtures/sync/desktop-roundtrip-2026-12-07.zip`。
- Android 冲突/写回：本文件；UI dump 在 `.nf-logs/emu/round.xml`、`rounddone.xml`。

## 3. 边界

- **顺序**往返：Android 导出 → 桌面改 → Android 导入；没有两端同时修改。
- 桌面改的是 draft 文本；项目/asset 未改。
- 仍需真机（非模拟器）与正式签名包验证。
