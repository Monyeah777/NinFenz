package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject

/** Agent 工作台的会话态（UI 与纯逻辑共用；不依赖 Compose）。 */
data class AgentSessionState(
    val status: String = "idle",
    val plan: JsonObject? = null,
    val decisions: List<AgentStepDecision> = emptyList(),
    val trace: JsonObject? = null,
    val artifacts: List<String> = emptyList(),
    val pending: AgentRunOutcome.AwaitingApproval? = null,
    val message: String? = null,
    val executedSteps: Int = 0,
    /** 下一个待执行步骤下标（断点/单步后 UI 用它续跑）。 */
    val nextStep: Int = 0
) {
    val planId: String? get() = plan?.get("id")?.let { (it as? kotlinx.serialization.json.JsonPrimitive)?.content }
    val canRun: Boolean get() = plan != null && status != "running" && pending == null
}

/** 执行结局 → 会话态；纯函数，便于逐分支测试。 */
object AgentSession {

    fun planned(plan: JsonObject, decisions: List<AgentStepDecision>): AgentSessionState =
        AgentSessionState(status = "planned", plan = plan, decisions = decisions, message = null)

    fun applied(state: AgentSessionState, outcome: AgentRunOutcome): AgentSessionState = when (outcome) {
        is AgentRunOutcome.Completed -> state.copy(
            status = "done",
            trace = outcome.trace,
            artifacts = outcome.artifacts,
            pending = null,
            message = "完成",
            nextStep = 0
        )
        is AgentRunOutcome.AwaitingApproval -> state.copy(
            status = "awaiting",
            trace = outcome.trace,
            pending = outcome,
            message = "等待审批：${outcome.tool}",
            nextStep = outcome.stepIndex
        )
        is AgentRunOutcome.Paused -> state.copy(
            status = "paused",
            trace = outcome.trace,
            pending = null,
            message = "已暂停，可从第 ${outcome.nextStep + 1} 步继续",
            nextStep = outcome.nextStep
        )
        is AgentRunOutcome.Denied -> state.copy(
            status = "failed",
            trace = outcome.trace,
            pending = null,
            message = "${outcome.code}：${outcome.message}",
            nextStep = outcome.stepIndex
        )
        is AgentRunOutcome.Failed -> state.copy(
            status = "failed",
            trace = outcome.trace,
            pending = null,
            message = "${outcome.code ?: "NF-EXEC-005"}：${outcome.message}"
        )
        is AgentRunOutcome.BudgetExceeded -> state.copy(
            status = "paused",
            trace = outcome.trace,
            pending = null,
            message = outcome.reason
        )
        is AgentRunOutcome.Cancelled -> state.copy(
            status = "idle",
            trace = outcome.trace,
            pending = null,
            message = "已取消（已完成 ${outcome.afterSteps} 步）"
        )
    }

    fun approvalResolved(state: AgentSessionState): AgentSessionState =
        state.copy(status = "planned", pending = null, message = null)

    fun note(state: AgentSessionState, message: String?): AgentSessionState = state.copy(message = message)
}
