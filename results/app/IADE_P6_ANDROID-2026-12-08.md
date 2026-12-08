# IADE Android 伴侣首片：候选审阅（2026-12-08）

## 交付

- Android 新路由 `Detail.IadeReview`、`Detail.IadeSource`；
- `IadeSourceStore`：本地文件 → 核心 `import` 或 PDF 文字层（PdfTextImporter）→ 文档/块/标注（JSON 落盘，不上传）；SAF 复制保留文件名/扩展名。
- PortableScreen 增加“审阅 CCOS 候选”入口；
- `IadeReviewService`：
  - 通过 SAF 选择 `nf-iade-ccos-result/1` JSON；
  - 解析 candidates（block_id/kind/text/confidence）；
  - accept/reject 决策；
  - 保存到 `filesDir/iade/reviews/<task_id>.json`；
  - `human_review=true` 结果拒绝，不允许跳过审阅。
- `IadeReviewServiceTest`、`IadeSourceStoreTest`、`IadeSyncExporterTest`；Android JVM **2037 / 0 failed / 4 skipped**（525 类）。
- 本地资料审阅可“导出审阅结果”为 `nf-iade-ccos-result/1`，桌面可“导入 CCOS 结果”回填候选。

## 边界

- 已能本地导入/段落块/标注；PDF 仅文字层，扫描件无 OCR；块仍是段落启发式。
- Android 块 ID 与桌面统一为 `b_<doc8>-<n>`。
- 同步包需手动分享/导入，不是后台自动同步；只同步文档/标注，不传原始文件。
- 同步包 `id` 必须是 64 位十六进制摘要；拒绝 `../` 等路径穿越。
- 同步包限 20MB、200 篇文档、1000 条标注/篇；标注 block_id 必须属于该文档块。
- 没有同步/回传；决策只在 Android 本地。
- 没有 Android 上的资产签名/发布。
- UI 未在模拟器点按；只编译 + 服务单测。

- **候选审阅导出**：已接受候选可导出为 `nf-iade-ccos-result/1` 并分享，桌面可导入回填；未接受候选不导出。
