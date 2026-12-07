# ADR-APP-021：IADE 本地数据面与独立命名空间

| 项 | 值 |
|---|---|
| 编号 | ADR-APP-021 |
| 状态 | accepted |
| 日期 | 2026-12-07 |
| 范围 | IADE/本地数据面/契约 |
| 上位 | STRATEGY.md、ADR-APP-020 |

## 背景

IADE v0 已有本地文件导入、段落块、标注；但数据模型与现有 `nf-source/1`（来源摘录）和 `nf-block/1`（正文块）同名不同义。继续复用会造成契约冲突；另起一套无命名空间也会污染现有 core schema。

## 决策

1. IADE 新契约统一使用 **`nf-iade-*` 命名空间**，不复用 `nf-source/1`、`nf-block/1`、`nf-asset/1`。
2. P0 冻结九个契约：workspace/source/document/block/annotation/claim/asset/receipt/catalog；均 canonical JSON + sha256。
3. 工作区以 `nf-iade-workspace/1` 为索引；原始内容不写 index，只存 CAS 引用。
4. v0 `iade/index.json` + documents + annotations 迁移到 `workspace.json`；幂等、备份 `index.v0.json`、不改旧文件。
5. 许可/provenance 是一等字段；`license_status != cleared` 不得发布为 asset/catalog。
6. 这是本地数据面契约，不是云上传/账号契约；网站只读签名派生资产。

## 后果

- 正面：不与现有 schema 冲突；后续 SQLite/FTS、Android 同步有稳定契约。
- 代价：多九个 schema 与迁移测试；IADE v0 代码需逐步重构到 v1。
- 复审：仅当现有 `nf-source/nf-block` 语义统一时再合并命名空间。

## 证据落点

`app/schema/nf-iade-*.schema.json`、`app/fixtures/schema/valid|invalid/nf-iade-*`、`app/desktop/src/main/kotlin/dev/ninfenz/studio/production/IadeWorkspace.kt`、`IadeWorkspaceMigratorTest`、`app/tests/test_schema_valid.py`、`app/tests/test_schema_negative.py`。
