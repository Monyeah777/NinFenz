# ADR-APP-013：Recipe 是引用门面，编译到既有 Graph/Spec/Plan

| 项 | 值 |
|---|---|
| 编号 | ADR-APP-013 |
| 状态 | proposed |
| 日期 | 2026-12-02 |
| 范围 | NF APP（Quick/Studio/Expert 共用） |
| 上位 | `STRATEGY.md` → `app/docs/CONTRACT.md` → `app/docs/ARCHITECTURE.md` |

## 背景

Quick 需要“配方”作为低门槛入口；若 Recipe 自存结构/模块/资产，会复制 Pack/Graph/Spec/Module/Asset，破坏分发与更新。

## 决策

1. `nf-recipe/1` 只存：Pack/Protocol/Graph/Spec/Module/Asset 引用 + `overrides` + `output_presets` + `style_id`。
2. `recipe-compile` 把 `refs + overrides` 编译成 `nf-assembly-plan/2`；结构仍来自 Graph/Spec，模块仍来自 Pack。
3. Recipe 可作为 Pack item（`kind: recipe`，路径 `recipes/*.nfrecipe.json`）分发；本地覆盖存 overlay，不改进 base。
4. 旧客户端遇 `kind: recipe` fail-closed 并给升级指引，不静默忽略。
5. Quick 的“步骤/模块/素材”卡片是 Graph/Module/Asset 的投影，点开跳同一 Expert 对象。

## 后果

**正面**：线性成本换组合可能；Pack 更新/回滚/签名继续适用；Quick 不复制结构。
**代价**：新增 `kind: recipe` 的兼容窗口；配方编译需处理 overrides 与冲突；配方数量增长需 registry/索引。

## 证据落点

| 证据 | 路径/判据 |
|---|---|
| schema | `app/schema/nf-recipe.schema.json` |
| Pack 契约 | `app/schema/nf-pack.schema.json` item.kind（新增 recipe） |
| 编译 | `recipe-compile` → Plan/2；与手动 graph-compile 同 digest |
| 兼容 | 旧客户端拒包 + 升级提示 |
| 分发 | Pack 内 `recipes/`；overlay 不改 base |

## 复审条件

- Recipe 需要承载不可编译的“自由结构”时。
- Pack kind 兼容策略改变时。
- 配方 registry 规模/更新冲突成为瓶颈时。
