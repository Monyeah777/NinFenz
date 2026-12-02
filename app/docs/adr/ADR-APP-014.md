# ADR-APP-014：Agent 白箱能力权限（Daily 30 / Pro 全量）

| 项 | 值 |
|---|---|
| 编号 | ADR-APP-014 |
| 状态 | proposed |
| 日期 | 2026-12-02 |
| 范围 | NF APP Agent（Daily / Pro） |
| 上位 | `STRATEGY.md` → `app/docs/CONTRACT.md` → `ADR-APP-012/013` |

## 背景

Agent 能调 op 后，最大风险不是「不会用」，是「越权/误删/注入」。若所有 op 默认开放，普通用户会被工具选择错误与破坏性操作淹没；若只给固定按钮，又失去 Agent 价值。

## 决策

1. **两层权限**：会话能力（scopes: draft/project/library/export/pack/module/network）+ 单次风险审批（R0–R4）。
2. **Daily 30 个生产工具**：读、草稿写、装配、导出、素材、配方校验；不含审计/证据/CCOS。
3. **Pro 全量**：可枚举/调用全部 op + 审计工具；仍保留 R0–R4、沙箱、备份、撤销；生产密钥仍只在 CCOS。
4. **风险默认**：R0/R1 allow；R2 ask（一次/会话）；R3/R4 ask（每次）；范围外 deny/ask；未知工具 deny。
5. **工具名是用户动词**，底层 op 映射在注册表；禁止模型直接拼路径/op。
6. **内容即数据**：导入内容不产生工具调用；写操作只经 draft/assembly/pack 的既有 op。

## 后果

**正面**：Daily 不被审计淹没；Pro 可开发者级操作；权限可解释、可测试、可收回。
**代价**：需维护 30 工具映射与 Pro op 分类；审批 UX 要做；新增 op 要同步风险分类。

## 证据落点

| 证据 | 路径/判据 |
|---|---|
| 策略实现 | `app/cli/nf_app/agent_policy.py` |
| 测试 | `app/tests/test_agent_policy.py`（30/Pro/风险/范围） |
| 工具清单 | `app/nf-tools.json`（Pro 全量来源） |
| 计划契约 | `app/schema/nf-agent-plan.schema.json` |
| 与审计边界 | Pro 可用既有 audit-*；Daily 不可见 |

## 复审条件

- 需要把某个 R3 工具降为 R2 时（先补 dry-run/备份/撤销证据）。
- Pro 全量工具出现越权/注入事故时。
- 新增 op 未分类风险时（fail-closed，先补分类）。
