# IADE 第 0 轮只读审计（2026-12-11）

> 范围：`IadeScreen.kt`、`IadeService.kt`、`IadeBackupService.kt`、`ProductionService.kt`、`ProduceScreen.kt`、`SyncScreen.kt`。
> 本轮**未改生产代码**；只写本审计文件。结论按“当前代码 + 可跑命令”给出，未跑 `./gradlew test`，不写“已验”。

## 结论：5 个已确认缺口

| ID | 现状（一句） | file:line | 验收判据（可跑） | agent/author |
|---|---|---|---|---|
| G1 备份只有导出，没有恢复 | `IadeBackupService` 只有 `export()`；UI 只有“导出备份”按钮，没有导入/恢复入口。 | `app/desktop/src/main/kotlin/dev/ninfenz/studio/production/IadeBackupService.kt:15`；`app/desktop/src/main/kotlin/dev/ninfenz/studio/ui/screens/IadeScreen.kt:152-156`；`app/docs/IADE.md:38` | 当前：`grep -nE 'fun (export\|import\|restore)' IadeBackupService.kt` 只命中 `export`。关闭：新增 restore 测试，导出 zip → 移走 `~/NFStudio/iade` → 恢复 → `sources()`/`annotations()` 与导出前一致，且 `index.sqlite`/`objects/` 可读。 | agent（恢复是覆盖写，执行前必须按 A1 显式确认） |
| G2 PDF/EPUB/HTML 导出缺失 | `ProductionService` 只允许 md/docx/zip/json；`ProduceScreen` 格式按钮也只有这四种，PDF 明确交给平台打印，EPUB/HTML 无入口。 | `app/desktop/src/main/kotlin/dev/ninfenz/studio/production/ProductionService.kt:50`；`app/desktop/src/main/kotlin/dev/ninfenz/studio/ui/screens/ProduceScreen.kt:183`；`app/desktop/src/main/kotlin/dev/ninfenz/studio/ui/screens/ProduceScreen.kt:191`；`app/docs/IADE.md:7-14` | 当前：`grep -nE 'setOf\("md"' ProductionService.kt` 命中 `md/docx/zip/json`；`ProductionService.export(...,"pdf")` 走 `NF-E-003`。关闭：`export` 支持 epub/html（并可另走平台打印 PDF），`ProduceScreen` 格式列表含新格式，单测断言 `epub/html` 导出 ok。 | agent（EPUB/HTML）；PDF 平台打印为 author |
| G3 OCR 未实现 | PDF 只走 PDFBox 文字层；扫描件无文字层时 `extractLocal` 得到空/失败，明确提示“先做 OCR”，但没有 OCR 引擎。 | `app/desktop/src/main/kotlin/dev/ninfenz/studio/production/IadeService.kt:325`；`app/desktop/src/main/kotlin/dev/ninfenz/studio/production/IadeService.kt:87-88`；`app/docs/IADE.md:16` | 当前：`grep -nE 'PDFTextStripper\|OCR\|ocr' IadeService.kt` 只有 PDFTextStripper 与错误提示。关闭：新增 image-only PDF fixture，导入后得到非空正文并保留“OCR”来源标记；无 OCR 时仍必须 fail-closed。 | author（需选本地 OCR 引擎/模型与许可） |
| G4 IADE 同步无删除/墓碑语义 | `IadeSyncImporter` 只新增文档/标注；注释明确“不覆盖已有文档”，包格式没有 tombstone/deleted 字段，删除不会传播。 | `app/desktop/src/main/kotlin/dev/ninfenz/studio/production/IadeSyncImporter.kt:10`；`app/desktop/src/main/kotlin/dev/ninfenz/studio/production/IadeSyncImporter.kt:38-50`；`app/desktop/src/main/kotlin/dev/ninfenz/studio/production/IadeService.kt:270-277` | 当前：`grep -nE 'tombstone\|deleted\|delete' IadeSyncImporter.kt` 无输出。关闭：bundle 增加可选 tombstone 列表；导入后对应文档/标注不复活；新增 `IadeSyncImporterTest` 覆盖 delete→import→absent。 | agent（协议增量需保持向后兼容；若改 schema 主版本则转 author） |
| G5 导入会话无五段状态机/reset | `IadeScreen` 用一组 ad-hoc `mutableStateOf`（sources/document/blocks/…），打开/导入直接改状态；没有 `EMPTY→SOURCE→PREVIEW→MAPPING→DRAFT`，也没有 `reset(scope)` 出口。 | `app/desktop/src/main/kotlin/dev/ninfenz/studio/ui/screens/IadeScreen.kt:74-96`；`app/desktop/src/main/kotlin/dev/ninfenz/studio/ui/screens/IadeScreen.kt:102-109`；`app/desktop/src/main/kotlin/dev/ninfenz/studio/production/IadeService.kt:80-116` | 当前：`grep -nE 'EMPTY\|PREVIEW\|MAPPING\|DRAFT\|reset\(' IadeScreen.kt` 无输出。关闭：抽 `IadeImportSession`（stage + reset(scope) + open/import 转移）；Compose/状态单测覆盖“清空是合法转移”，且不误删已保存资料。 | agent |

## 已核候选：确认 / 推翻

- **候选 1（备份恢复）**：确认。只有 export，见 G1。
- **候选 2（PDF/EPUB/HTML）**：确认。只有 md/docx/zip/json，见 G2。
- **候选 3（OCR）**：确认。PDF 只有文字层，见 G3。
- **候选 4（同步冲突深度）**：**部分推翻**。项目同步 `SyncService` 已有 tombstones/`ConflictView`/BASE-LOCAL-REMOTE 合并预览（`SyncService.kt:25`、`:100-117`、`:269-307`；`SyncScreen.kt:221-290`），不是“缺墓碑/预览”。真正的缺口在 **IADE 同步包**（`IadeSyncImporter` 无删除/墓碑），见 G4。
- **候选 5（许可入口）**：**推翻**。`SettingsScreen` 已接 `LicenseStore`、`license-verify`、保存 `license.code`（`SettingsScreen.kt:39-40`、`:75-100`），桌面 UI 已接上；不列为缺口。

## 本轮只读证据（命令）

```text
grep -nE 'fun (export|import|restore)' IadeBackupService.kt
→ 15:    fun export(target: File): CoreResponse {

grep -nE 'setOf\("md"|listOf\("md"|pdf|epub|html' ProductionService.kt ProduceScreen.kt
→ ProductionService.kt:50: if (format !in setOf("md", "docx", "zip", "json"))
→ ProduceScreen.kt:183: for (f in listOf("md", "docx", "zip", "json"))
→ ProduceScreen.kt:191: Notice("PDF 由平台打印生成…")

grep -nE 'PDFTextStripper|OCR|ocr' IadeService.kt app/docs/IADE.md
→ IadeService.kt:325: "pdf" -> PDDocument.load(file).use { doc -> PDFTextStripper().getText(doc) }
→ IADE.md:16: 扫描件 PDF 没有文字层会明确失败，不伪造 OCR。

grep -nE 'tombstone|deleted|delete' IadeSyncImporter.kt
→ （无输出）

grep -nE 'EMPTY|PREVIEW|MAPPING|DRAFT|reset\(' IadeScreen.kt
→ （无输出）

grep -nE 'LicenseStore|license-verify|licenseStore.save' SettingsScreen.kt
→ 39/87/93（已接线）
```

## 停止

第 0 轮到此为止；未写功能代码。等确认 5 项缺口与优先级后，再进入单件实现。
