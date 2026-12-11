# IADE 台账

> 口径：`done` 必须有行为证据；`code` = 有实现与测试但未做 UI/真机验收；`bounded` = 有明确边界；`author` = 需作者；`out` = 不做。
> 每轮只改一行；本轮第 1 件：G2 HTML/EPUB 本地导出。

| ID | 功能 | 状态 | 证据 | commit | 下一步 |
|---|---|---|---|---|---|
| G1 | 备份恢复 | code | `results/app/2026-12-11_iade-backup-restore.md`；`./gradlew test --tests '*IadeBackupServiceTest*'` success | 393c62f2c | UI 手验 / 旧库清理 |
| G2 | PDF/EPUB/HTML 导出 | code | `results/app/2026-12-11_iade-html-epub-export.md`；`./gradlew test --tests '*ProductionServiceTest*'` success | 662e965f4 | PDF 仍 author（平台打印）；HTML/EPUB 待 UI 手验 |
| G3 | OCR | author | 审计 G3；`IADE.md:16` | — | 需本地 OCR 引擎/许可 |
| G4 | IADE 同步删除/墓碑 | code | `results/app/2026-12-11_iade-sync-tombstone-repo.md`；仓储墓碑测试通过 | 本轮 | bundle 导出/导入接线 |
| G5 | 导入会话状态机/reset | code | 审计 G5；`IadeScreen.kt` 无 stage/reset | — | 抽 session |
