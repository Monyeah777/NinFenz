# IADE 本地工作台（使用说明）

> 0.4.0-preview.2 原生数据面 v0（Rust core + WinUI/SwiftUI）：当前支持 md/txt/json/yaml/csv/html/docx/epub/pdf 的单个/文件夹顶层导入、块、标注、搜索（分页）、备份/恢复、基础跨机同步、标注 CSV、签名资产导出/校验、目录导出/验签、文档删除、工作区修复/统计、CCOS 交接任务与结果候选导入、候选接受/拒绝；PDF 仅基础文本抽取，扫描件需 OCR。Compose reference 不作为发布面。

IADE 是 NF Studio 的本地资料工作台：导入资料、切块、标注、搜索（分页）、导出，并经 CCOS task/result 与 Android 同步。默认不联网、不上传、不自动发布。

## 支持格式

| 格式 | 桌面 | Android |
|---|---|---|
| Markdown / 文本 / JSON / YAML | 核心 import | 核心 import |
| PDF | PDFBox 文字层 | PdfTextImporter 文字层 |
| DOCX | POI | 未接 |
| HTML | jsoup | 未接 |
| CSV | 直接读文本 | 未接 |
| ZIP / NFTPL / NFPACK | 核心 import | 未接 |

扫描件 PDF 没有文字层会明确失败，不伪造 OCR。

## 桌面流程

1. **导入**：单文件、文件夹、或“载入示例”（演示数据，非真实研究）。
2. **切块**：按段落/标题切块；标题保留层级。
3. **标注**：写证据/待核；可删除并撤销最后一条；CSV 可导出。
4. **编辑**：块可改并保存；保留最近 20 次旧文本，可恢复最近 3 条；可重建文档快照（不改原始文件）。
5. **搜索**：Ctrl+K 聚焦；FTS5。
6. **装配**：块加入托盘，可 ↑/↓/移除；导出按托盘顺序。
7. **目录**：只有“签名 + `license_status=cleared` + 摘要匹配”的资产进 catalog。

## Android 流程

1. 进入 IADE，选择一或多个文件导入；PDF 走文字层。
2. 本地块/标注；“导出审阅结果”只导出已接受的 CCOS 候选。
3. “导出同步包”生成 `nf-iade-sync/1`，由桌面导入；桌面也可导出给 Android。

## 同步与备份

- 同步包只含文档 + 标注 + 墓碑，不含原始文件；手动分享/导入，不是后台自动同步。
- 墓碑按 `document`/`annotation` id 传播；导入后对应对象不复活。
- 同步包限制：20MB、200 篇、1000 标注/篇；id 必须 64 位十六进制，拒绝路径穿越。
- 备份 zip 含 SQLite + CAS 文本对象 + manifest，**不含私钥**；目前只有导出，没有恢复 UI。

## CCOS 交接

- 选中块导出 `nf-iade-ccos-task/1`，带 `task_digest`。
- 结果 `nf-iade-ccos-result/1` 必须 `human_review=false`；本地 task 存在时摘要必须匹配。
- “本地形式执行”只校验形式约束，`candidates` 恒空；**不调模型、不写正文**。

## 信任边界

- 资产签名、目录签名、公钥指纹都是**本机公钥**，不是第三方身份背书。
- 许可字段是用户手工声明，不做法律审查。
- 没有自动发布，没有遥测，没有强制账号。
