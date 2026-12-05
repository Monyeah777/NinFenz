package dev.ninfenz.mobile.data

/** D1 单次调用决策：ALLOW 直接执行，ASK 需审批，DENY 拒绝。 */
enum class AgentDecision { ALLOW, ASK, DENY }

/**
 * 能力权限（v2 §2.5）：先看会话 scope，再看工具声明的 effect/risk。
 *
 * 这里是 v2 第一版决策表：
 * - 读工具（R0–R2）默认允许；
 * - 草稿写（R1）默认问一次（审批在 P2 接入 once/session/always）；
 * - 装配/导出（R2）与删除/回滚（R3）默认拒绝，Pro/显式授权后再放宽；
 * - 联网工具默认拒绝（release 无网络）。
 *
 * 工具风险由注册表声明，计划里的 risk 字段不参与判定——模型改不了风险。
 */
object AgentCapabilities {

    fun decision(
        tool: AgentToolSpec,
        scopes: Set<String>,
        overrides: Map<String, AgentDecision> = emptyMap()
    ): AgentDecision {
        overrides[tool.id]?.let { return it }
        if (tool.scopes.isNotEmpty() && !tool.scopes.all { it in scopes }) return AgentDecision.DENY
        return when {
            tool.effect == "read" && rank(tool.risk) <= rank("R2") -> AgentDecision.ALLOW
            tool.effect == "write" && rank(tool.risk) <= rank("R1") -> AgentDecision.ASK
            else -> AgentDecision.DENY
        }
    }

    fun withOverride(
        overrides: Map<String, AgentDecision>,
        toolId: String,
        decision: AgentDecision
    ): Map<String, AgentDecision> = overrides + (toolId to decision)

    /** R0=0 … R4=4；未知等级按最高风险处理（fail-closed）。 */
    fun rank(risk: String): Int = when (risk) {
        "R0" -> 0
        "R1" -> 1
        "R2" -> 2
        "R3" -> 3
        "R4" -> 4
        else -> 4
    }
}
