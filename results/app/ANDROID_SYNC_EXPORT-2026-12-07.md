# Android 同步包导出（P4 第一批，2026-12-07）

## 交付

- `SyncExportService`：收集项目 `projects/*.nfproject.json`、`drafts/*/draft.json`、`assets/**`；对 project/draft 走核心 `canonical` 取 digest/canonical，asset 用 SHA-256；调用核心 `sync-export`；写标准 zip：
  - `sync.json`
  - `objects/<digest>`
  - `manifest.json`
- `PortableScreen` 增加“同步包 v1”区：导出首个项目并拉起系统分享（FileProvider）。
- 测试：`SyncExportServiceTest` 用 fake 桥验证 zip 含 sync/manifest/objects；全量 Android JVM **2030 tests / 0 failed / 2 skipped**。

## 导入（第二批）

- `SyncImportService`：读 zip → core `sync-merge`（本地 + **本机 sync-base.json**）→ 无冲突才写 `projects/`、`drafts/<id>/draft.json`、`assets/`；冲突只报数，不覆盖。
- `SyncBaseStore`：导入/导出后保存最近对象（project/draft payload + asset digest），供下一次三方合并；仍无跨设备版本向量。
- PortableScreen 增加“导入同步包”SAF 选择器。
- 夹具测试：直接导入桌面夹具 `android-export-2026-12-07.zip`，写出 `demo-project.nfproject.json`。
- 模拟器实际点按导入：把夹具推到 `/sdcard/Download/nf-sync-import.zip`，PortableScreen → 导入同步包 → 文件选择器 → 显示“已导入 3 个对象”；`run-as` 确认 `files/projects/demo-project.nfproject.json` 与 drafts 落盘。
- 冲突 UI 实机点按：把本地 `demo-project` 标题改为 “Local edit before import”，再导入夹具；页面出现 `project:demo-project` + “冲突保留本地/冲突用远端覆盖”；点远端 + 应用逐项选择后显示“已导入 3 个对象”，`run-as` 确认项目标题回到夹具的“演示项目”。
- 无选择时只报数；支持整包 local/remote，也支持逐对象 `kind:id -> local/remote` 后再调 core sync-apply 写回。
- 冲突项按 BASE/LOCAL/REMOTE 三行显示（截断），草稿块可编辑“合并文本”保存到本地后选 local；仍无并排编辑/块定位；Android↔桌面完整往返尚未真机双端验证。

## 边界

- **导入只在无冲突时写回**；冲突选择仍在桌面/CLI。
- Android 导出 zip 是 `nf-sync-bundle` 标准布局；CLI `nf sync import` 可校验；桌面 UI 尚未接 zip 读取。
- 已在 `nf-api36` 模拟器点按：QUICK 建项目 `demo-project` → 我的 → 便携迁移 → “导出同步包”；生成 `nf-sync-sb_572cc975e61a17db60a0.zip`（2038 B，含 2 objects + sync/manifest）。
- 首次 CLI 校验失败：Android 项目 id `demo-project` 不匹配同步 schema 的 `^p_...`；已把 `nf-sync-state/bundle/conflict` 的 project_id 放宽为 `^(p_...|[a-z][a-z0-9-]{1,63})$`，CLI 重新校验通过。
- 桌面已用该实际 zip 做真实 FFI 导入测试：`app/fixtures/sync/android-export-2026-12-07.zip` → `demo-project.nfproject.json` + draft 写出。
- 仍不是完整双端往返：Android 导入/合并/冲突写回未接。

## 下一步

1. 桌面 `SyncService` 支持 zip 读取。
2. Android 导入/冲突 UI。
3. 模拟器/真机点按导出并拉取 zip 校验。
