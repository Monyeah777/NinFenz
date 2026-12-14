# IADE 台账

> 口径：`done` 必须有行为证据；`code` = 有实现与测试但未做 UI/真机验收；`bounded` = 有明确边界；`author` = 需作者；`out` = 不做。
> 每轮只改一行；本轮第 1 件：G2 HTML/EPUB 本地导出。

| ID | 功能 | 状态 | 证据 | commit | 下一步 |
|---|---|---|---|---|---|
| G1 | 备份恢复 | code | `results/app/2026-12-11_iade-backup-restore.md`；`./gradlew test --tests '*IadeBackupServiceTest*'` success | 393c62f2c | UI 手验 / 旧库清理 |
| G2 | PDF/EPUB/HTML 导出 | code | `results/app/2026-12-11_iade-html-epub-export.md`；`./gradlew test --tests '*ProductionServiceTest*'` success | 662e965f4 | PDF 仍 author（平台打印）；HTML/EPUB 待 UI 手验 |
| G3 | OCR | author | 审计 G3；`IADE.md:16` | — | 需本地 OCR 引擎/许可 |
| G4 | IADE 同步删除/墓碑 | done | `results/app/2026-12-12_iade-win-mac-finish.md`；仓储 + bundle 导出/导入墓碑测试通过 | 未提交 | UI 手验（非阻塞） |
| G5 | 导入会话状态机/reset | code | `IadeImportSessionTest`；`IadeScreen` 接 stage/reset | 未提交 | UI 手验 |

## 0.4.0-preview 原生 IADE（2026-12-12）

> Compose reference 不是发布面。原生路径：Windows WinUI + macOS SwiftUI，共用 Rust core。

| ID | 功能 | 状态 | 证据 | 下一步 |
|---|---|---|---|---|
| N1 | IADE core：文本/HTML/DOCX/EPUB/PDF 导入、块/标注（含更新）/搜索、备份/恢复、同步 merge/冲突覆盖、本机回执 | code | `app/core/src/iade.rs`；21 IADE tests；`cargo test --offline` 通过 | 扫描件/OCR、许可证策略、Windows 原生打包 |
| N2 | Windows WinUI IADE 页面 | done（两页壳 + 主链点验） | `app/windows/.../IadePage.xaml`；VS MSBuild 成功；示例显示 3 块/1 标注；备份/恢复/同步/文件夹导入按钮已显示；搜索分页/命中可导航；标注可导出 CSV；签名资产导出/校验、CCOS 任务/结果、候选接受/拒绝、资产目录/目录校验/删除/修复/递归导入按钮已显示；进入页面自动刷新并选中首篇、删除确认已点验；`results/app/2026-12-12_iade-p2-check.md`：MSBuild 复跑成功，修掉“操作结果被 Refresh 状态覆盖”“末页仍显示可下一页”两处 UI 缺陷（未点验） | 2026-12-13：WorkbenchSmoke `-- p2` 三项 PASS（搜索 1-20/21-40/41-60、修复 rebuilt_blocks=1、默认目录资产导出+校验）；文件夹选择器自动化仍红（旧 IadeSmoke 四项 FAIL）。剩余：目标机验证 |
| N3 | macOS SwiftUI IADE | deferred（按需） | `IadeWorkspaceService.swift` + `IadeView`；作者 2026-12-12 决定以后有需求再做 | 需 macOS 编译/运行 |
| N4 | 原生 Windows 绿色目录发布 | code（可构建；未签名/未目标机） | `app/windows/publish.ps1` + `release_artifacts.py --dir`/`release_gate.py`；74 文件 / 52.4 MB，启动后进程存活，gate ok=true | 目标机需 Windows App Runtime 1.7；自包含形态待部署工程；MSIX 只在 CI 打未签名包 |
