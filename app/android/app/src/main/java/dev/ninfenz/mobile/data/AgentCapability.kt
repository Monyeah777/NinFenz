package dev.ninfenz.mobile.data

/** D1 单次调用决策：ALLOW 直接执行，ASK 需审批，DENY 拒绝。 */
enum class AgentDecision { ALLOW, ASK, DENY }

/**
 * 能力权限内核（v2 §2.5 / §6.2）：没有 ambient authority，默认拒绝，按「模式 × scope × 风险 × 审批」求值。
 *
 * 决策顺序（先紧后松，任何一步 DENY 就停）：
 * 1. 用户显式覆盖（设置页逐工具）——可开启默认拒绝的危险工具；
 * 2. scope 必须全覆盖：读工具缺 scope = DENY；写/网络缺 scope = ASK（让用户当场授权）；
 * 3. Suggest 模式只读：任何写/网络一律 DENY（即使已审批）；
 * 4. 显式 DENY 审批压过一切；
 * 5. 工具声明 `default=deny`（delete_draft / run_op）——默认拒绝，需显式开启；
 * 6. 读工具 ALLOW；
 * 7. 有效审批（once/session/always）→ ALLOW；
 * 8. `default=allow` 的写 → ALLOW（不可逆工具强制 ASK）；
 * 9. `default=ask` 的写 → Autopilot 的 R2 预算内 ALLOW，其余 ASK。
 *
 * 工具风险由注册表声明，计划里的 risk 字段不参与判定——模型改不了风险。
 */
object AgentCapabilities {

    fun decision(
        tool: AgentToolSpec,
        scopes: Set<String>,
        profile: String = "co_pilot",
        approvals: Map<String, AgentApprovalKind> = emptyMap(),
        overrides: Map<String, AgentDecision> = emptyMap()
    ): AgentDecision {
        overrides[tool.id]?.let { return harden(tool, it) }

        val inScope = tool.scopes.isEmpty() || tool.scopes.all { it in scopes }
        if (!inScope) {
            return if (tool.effect == "read") AgentDecision.DENY else AgentDecision.ASK
        }
        if (profile == "suggest" && tool.effect != "read") return AgentDecision.DENY
        if (approvals[tool.id] == AgentApprovalKind.DENY) return AgentDecision.DENY
        if (tool.default == "deny") return AgentDecision.DENY
        if (tool.effect == "read") return AgentDecision.ALLOW
        if (approvals[tool.id] in APPROVING) return harden(tool, AgentDecision.ALLOW)
        return when (tool.default) {
            "allow" -> harden(tool, AgentDecision.ALLOW)
            "ask" -> {
                val autoR2 = profile == "autopilot" && tool.risk == "R2" && tool.reversible
                if (autoR2) AgentDecision.ALLOW else AgentDecision.ASK
            }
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

    private val APPROVING = setOf(
        AgentApprovalKind.ONCE,
        AgentApprovalKind.SESSION,
        AgentApprovalKind.ALWAYS
    )

    /** 不可逆工具即便被放行也必须审批（v2 §2.3 不变量）。 */
    private fun harden(tool: AgentToolSpec, decision: AgentDecision): AgentDecision =
        if (!tool.reversible && decision == AgentDecision.ALLOW) AgentDecision.ASK else decision
}
