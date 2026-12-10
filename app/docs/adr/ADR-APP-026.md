# ADR-APP-026：ADE 只读执行器

- 状态：Accepted
- 日期：2026-12-10
- 关联：ADR-APP-024、`app/core/src/ops/agent_exec.rs`

## 背景

A5 已可选 API；ADE 仍缺执行面。core 已有 `agent-plan-execute`：
只执行白名单只读工具、只允许 R0/R1、R2+ blocked、失败不中断、生成轨迹并自检。

## 决策

1. WinUI/SwiftUI 的 Agent 页增加 `Execute read-only`；
2. 只调用 core `agent-plan-execute`；
3. **不**在 shell 里自行执行工具、不绕过白名单；
4. 不把 R2+ 步骤降级执行；
5. 仍不提供写工具/网络工具/自动发布；
6. 计划来源可以是用户粘贴，也可由 A5 建议；执行前仍需人工点击。

## 验证

- `app/fixtures/agent/plan-readonly.json`；
- C# smoke 执行返回 ok；
- CI 双端编译；SwiftUI 只编译，未实机点击。

## 后果

- ADE 从“只校验”推进到“只读执行”；
- 写/网络/自动发布仍未实现；
- 2× 仍不因此达成。
