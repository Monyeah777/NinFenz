package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * D1 计划判定：只判「能不能执行 / 要不要审批」，不执行任何工具。
 *
 * v2 起风险等级与默认档由 `AgentToolRegistry` 声明；计划里的 `effect`/`risk` 字段只是展示，
 * 不能用来绕过判定（模型/计划改高风险工具为 R0 无效）。
 */
data class AgentIssue(val code: String, val message: String, val stepId: String? = null)

/** 一个步骤的执行判定（UI 的 Plan Card / 审批 Sheet 直接消费）。 */
data class AgentStepDecision(
    val id: String,
    val tool: String,
    val decision: AgentDecision,
    val reason: String
)

object AgentPolicy {

    fun validate(
        plan: JsonObject,
        approvals: Map<String, AgentApprovalKind> = emptyMap(),
        overrides: Map<String, AgentDecision> = emptyMap()
    ): List<AgentIssue> {
        val issues = mutableListOf<AgentIssue>()
        if (plan.text("schema") != "nf-agent-plan/1") {
            issues += AgentIssue("NF-AG-001", "schema 不是 nf-agent-plan/1")
        }
        val steps = (plan["steps"] as? JsonArray).orEmpty()
        if (steps.isEmpty()) issues += AgentIssue("NF-AG-002", "计划没有步骤")
        val budget = plan["budget"] as? JsonObject
        val maxSteps = budget?.text("max_steps")?.toIntOrNull() ?: 0
        if (maxSteps in 1 until steps.size) {
            issues += AgentIssue("NF-AG-003", "步骤数 ${steps.size} 超过预算 $maxSteps")
        }
        steps.forEach { element ->
            val step = element as? JsonObject ?: return@forEach
            checkStep(step, plan, approvals, overrides)?.let { issues += it }
        }
        return issues
    }

    /** 未知工具/越权读/默认拒绝/suggest 写各有错误码；ASK 交给审批层，不在校验阶段拦。 */
    fun checkStep(
        step: JsonObject,
        plan: JsonObject,
        approvals: Map<String, AgentApprovalKind> = emptyMap(),
        overrides: Map<String, AgentDecision> = emptyMap()
    ): AgentIssue? {
        val id = step.text("id") ?: "?"
        val toolId = step.text("tool") ?: return AgentIssue("NF-AG-004", "步骤缺 tool", id)
        val tool = AgentToolRegistry.find(toolId)
            ?: return AgentIssue("NF-AG-007", "未知工具：$toolId", id)
        val scopes = scopesOf(plan)
        val profile = profileOf(plan)
        val decision = AgentCapabilities.decision(tool, scopes, profile, approvals, overrides)
        return when (decision) {
            AgentDecision.ALLOW, AgentDecision.ASK -> null
            AgentDecision.DENY -> {
                val code = when {
                    tool.effect == "read" && tool.scopes.isNotEmpty() && !tool.scopes.all { it in scopes } ->
                        "NF-AG-006"
                    else -> "NF-AG-008"
                }
                AgentIssue(code, reasonFor(tool, scopes, profile, approvals), id)
            }
        }
    }

    /** 计划里需要用户审批的步骤（含超 scope 的写/网络、R2+、不可逆）。 */
    fun approvals(
        plan: JsonObject,
        approvals: Map<String, AgentApprovalKind> = emptyMap(),
        overrides: Map<String, AgentDecision> = emptyMap()
    ): List<String> = decisions(plan, approvals, overrides)
        .filter { it.decision == AgentDecision.ASK }.map { it.id }

    fun decisions(
        plan: JsonObject,
        approvals: Map<String, AgentApprovalKind> = emptyMap(),
        overrides: Map<String, AgentDecision> = emptyMap()
    ): List<AgentStepDecision> {
        val scopes = scopesOf(plan)
        val profile = profileOf(plan)
        return (plan["steps"] as? JsonArray).orEmpty().mapNotNull { element ->
            val step = element as? JsonObject ?: return@mapNotNull null
            val id = step.text("id").orEmpty()
            val toolId = step.text("tool").orEmpty()
            val tool = AgentToolRegistry.find(toolId)
                ?: return@mapNotNull AgentStepDecision(id, toolId, AgentDecision.DENY, "未知工具")
            val decision = AgentCapabilities.decision(tool, scopes, profile, approvals, overrides)
            AgentStepDecision(id, toolId, decision, reasonFor(tool, scopes, profile, approvals))
        }
    }

    private fun reasonFor(
        tool: AgentToolSpec,
        scopes: Set<String>,
        profile: String,
        approvals: Map<String, AgentApprovalKind>
    ): String = when {
        tool.scopes.isNotEmpty() && !tool.scopes.all { it in scopes } ->
            "超出权限范围（需要 ${tool.scopes.joinToString("/")}）"
        profile == "suggest" && tool.effect != "read" -> "Suggest 模式只读"
        approvals[tool.id] == AgentApprovalKind.DENY -> "本会话已显式拒绝"
        tool.default == "deny" -> "工具默认拒绝，需显式开启"
        tool.default == "ask" -> "需要审批（R${tool.risk.drop(1)}）"
        else -> "允许"
    }

    fun scopesOf(plan: JsonObject): Set<String> =
        ((plan["permissions"] as? JsonObject)?.get("scopes") as? JsonArray)
            ?.mapNotNull { it.jsonPrimitive.contentOrNull }?.toSet().orEmpty()

    fun profileOf(plan: JsonObject): String = plan.text("mode") ?: "co_pilot"

    private fun JsonObject.text(key: String): String? =
        (this[key] as? kotlinx.serialization.json.JsonPrimitive)?.contentOrNull
}
