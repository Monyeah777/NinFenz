# CCOS 认知层 · MME v0（元方法论引擎·公开契约）

> ⛔ 操作指令：本文是 MME 的公开契约（定位/边界/接口）；机读真源是
> `protocol/mme_contract.json`，形状校验 `desktop/src/core/mme_contract.py` + 测试
> `desktop/tests/test_mme_contract.py`。
> 最后更新：2026-12-15 · **Status**: Draft v0 · **实装状态**: 本地原型（local-prototype）
> **上位**: `STRATEGY.md` → `docs/ccos/abi-v0.md`（CCOS 7 syscalls）；MME 属于 CCOS 认知层。

## 是什么

MME（元方法论引擎）是 CCOS 的**认知层**：把「有经验的专家怎么想、怎么选方法、怎么判证据」
做成可查的卡（知识层 K）与可跑的运行时（运行时 R），并记录成可重放的轨迹（episode/approvals/runs）。

- CCOS = 7 syscalls（契约面）+ 认知驾驶舱 `meta-cockpit` + **MME**（2026-12-14 作者校正：MME 也属于 CCOS 的一部分）。
- MME 不是独立产品、不是内容生产真源、不是质检裁判、不是模型。
- 四阶（契约/资产/引擎/出口）里没有 MME；它是与内容生产并列的 **AI 主引擎**之一。

## 不是

- 不绑定任何模型厂商；本原型**不调用外部模型**（确定性、离线）。
- 不承担推理调度、不执行工具（execute 模式默认 advisory；写需 `approval_id`）。
- 不替代 `meta-cockpit`（33 原子驾驶舱）。

## 分层（本地原型实测数）

| 层 | 内容 | 位置（本地档案，未入公开仓） |
|---|---|---|
| 知识层 K | 161 卡（19 meta / 69 method / 69 instruction / 2 framework / 1 experience / 1 template）、161 行 levels、19/19 falsifier | `.nf-logs/MME-Core/v3/cards.jsonl` 等 |
| 运行时 R | 52 个运行时文件、35 个测试文件（246 tests OK，2026-12-14 实跑） | `.nf-logs/MME-Core/v3/runtime/`、`tests/` |

最小循环：`WorkingMemory → retrieve → compile_plan → evaluate_plan → episode → reflect`。

## 接口

**只读桥（CCOS → MME）**：`mme-request/1` → `mme-plan/1`，入口 `runtime/ccos_bridge.py::handle`：

- 入：`schema`（必须 `mme-request/1`）、`goal`（非空字符串）、`mode`（`execute|design|audit`）、`signals`（字符串数组）。
- 出：`{ok, schema:"mme-plan/1", working, plan, needs_review, stop_condition}`。
- 纯读：**不执行、不写 episode**；`needs_review` 在置信度非 high 或未选卡时为 true。
- 错误码：`mme.invalid_request`。

**本地 CLI**：`runtime/mme_runtime.py --goal <目标> --mode <execute|design|audit> [--signal ...] [--episodes ...] [--execute --approval-id <id>]`。

**MCP（stdio）**：`runtime/mcp_server.py`——只读面 + 受控 write/rollback。

**状态与 journal**：`episodes.jsonl`（逐行 JSON）、`approvals/`、`runs/`、`sandbox/`（含 `.before-write` 备份）。
注意：episode 只记录「计划已编译」，**不是任务完成**。

**与 meta-cockpit 的接口**：两者同属 CCOS 认知层、并列而不互相替代——
meta-cockpit 是 33 原子驾驶舱（内容生产方法组合），MME 是 161 卡元方法论引擎；
当前两侧**没有代码级直连**，接口只在 `goal → plan` 形状层
（`mme-request/1 → mme-plan/1`）对齐。是否接通由作者裁决，本文不冒充已接。

**与外部模型/内核的关系**：本原型确定性、离线，`retrieve/compile/evaluate` 不调用外部模型；
模型与推理调度不属于 MME。

## 状态（诚实边界，不得写成完成态）

`status = local-prototype`。公开面只固定形状与边界，原型仍在本地档案、**未入公开仓**。

未闭环（与机读真源 `gaps` 一一对应）：

1. 没有写业务执行器（只有 MME artifact apply/write）；
2. CCOS 主进程未实际接入，只到 opt-in 环 / 只读桥；
3. 选择器泛化 8–10/10（调参集 precision 0.38）；
4. 19/19 falsifier 是单元级，不是真实任务验证；
5. 161 张前置/后效是结构化补全，不是专家复核；
6. 没有任务效果 100× 基线；
7. episode 只记录计划已编译，不是任务完成。

## 机读真源

- 契约：`protocol/mme_contract.json`（`nf-mme-contract/1`）
- 校验：`desktop/src/core/mme_contract.py`（`validate/check/build_report`）
- 常驻判据：`desktop/tests/test_mme_contract.py`

本地原型复核命令（在作者本机 `.nf-logs/MME-Core/v3` 在场时）：

```bash
python -m unittest discover -s .nf-logs/MME-Core/v3/tests
python .nf-logs/MME-Core/v3/runtime/run_falsifiers.py
```
