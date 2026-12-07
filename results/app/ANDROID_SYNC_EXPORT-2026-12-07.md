# Android 同步包导出（P4 第一批，2026-12-07）

## 交付

- `SyncExportService`：收集项目 `projects/*.nfproject.json`、`drafts/*/draft.json`、`assets/**`；对 project/draft 走核心 `canonical` 取 digest/canonical，asset 用 SHA-256；调用核心 `sync-export`；写标准 zip：
  - `sync.json`
  - `objects/<digest>`
  - `manifest.json`
- `PortableScreen` 增加“同步包 v1”区：导出首个项目并拉起系统分享（FileProvider）。
- 测试：`SyncExportServiceTest` 用 fake 桥验证 zip 含 sync/manifest/objects；全量 Android JVM **2030 tests / 0 failed / 2 skipped**。

## 边界

- **只有导出**；导入/合并/冲突写回仍在桌面/CLI。
- Android 导出 zip 是 `nf-sync-bundle` 标准布局；CLI `nf sync import` 可校验；桌面 UI 尚未接 zip 读取。
- 未在模拟器点按该按钮；UI 编译 + 服务单测通过。
- 仍不是双端往返。

## 下一步

1. 桌面 `SyncService` 支持 zip 读取。
2. Android 导入/冲突 UI。
3. 模拟器/真机点按导出并拉取 zip 校验。
