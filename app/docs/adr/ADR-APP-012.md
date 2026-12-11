# ADR-APP-012：Draft 是正文投影，不是第二真源

| 项 | 值 |
|---|---|
| 编号 | ADR-APP-012 |
| 状态 | proposed |
| 日期 | 2026-12-02 |
| 范围 | NF APP（Quick/Studio/Expert 共用） |
| 上位 | `STRATEGY.md` → `app/docs/CONTRACT.md` → `app/docs/ARCHITECTURE.md` |

## 背景

v1–v3 引入 Draft/Recipe/Quick，若 Draft 自存章节/槽位，会与 `nf-md-spec` 形成第二真源：Quick 改一处、Expert 看不到；Pack 更新后草稿与结构脱节。

## 决策

1. **职责单一**：Project=工作单元；Draft=正文与编辑状态；Spec=章节/槽位/约束；Graph=顺序/模块；Pack=分发；Recipe=引用门面。
2. `nf-draft/1` 只存 `blocks[]`（id/type/text/slot_ref/source_refs/origin）、`versions[]`、`digest`；**不存 sections/slots**。
3. **不改 `nf-project/1`**；Draft 带 `project_id`，本地 `drafts/index.json` 维护 project↔draft 映射，索引可重建。
4. Quick 新建自动创建真实 Project + Draft；Expert 打开同一对象；Draft 不产生独立项目列表。
5. 改块 = 改 `Draft block.text`；装配时作为 slot value；改章节/槽位 = 改 Spec；Overlay 只存条款/参数/资产覆盖。

## 后果

**正面**：一个 Project 三种镜头；Quick/Expert 往返不丢；Pack 更新可保留 overlay/draft；旧项目零迁移。
**代价**：需要投影/索引；freeform 无 Spec 时需内置 freeform Pack + 生成式 Spec；大文档投影需缓存。

## 证据落点

| 证据 | 路径/判据 |
|---|---|
| schema | `app/schema/nf-draft.schema.json` |
| 契约 | `app/docs/CONTRACT.md` §1 |
| 夹具 | `app/fixtures/schema/valid/nf-draft/` |
| 往返验收 | Quick→Expert→Quick，digest 一致 |
| 唯一真源机检 | Draft 不得含 sections/slots；不得直接写 spec/pipeline/pack |

## 复审条件

- 需要 Draft 独立定义结构时（重新论证，可能升 `nf-project/2`）。
- 索引无法重建或并发写冲突时。
- 大文档投影性能不达标时。
