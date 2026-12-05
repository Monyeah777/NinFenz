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
 * v2 起风险等级由 `AgentToolRegistry` 声明；计划里的 `effect`/`risk` 字段只是展示，
 * 不能用来绕过判定（模型/计划改高风险工具为 R0 无效）。
 */
data class AgentIssue(val code: String, val message: String, val stepId: String? = null)

object AgentPolicy {
    private const val DENIED_RISK = 3 // R3 及以上

    fun validate(plan: JsonObject): List<AgentIssue> {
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
            checkStep(step, plan)?.let { issues += it }
        }
        return issues
    }

    /** 未知工具/超范围/高风险/默认拒绝各有一码；ASK 交给审批层，不在校验阶段拦。 */
    fun checkStep(step: JsonObject, plan: JsonObject): AgentIssue? {
        val id = step.text("id") ?: "?"
        val toolId = step.text("tool") ?: return AgentIssue("NF-AG-004", "步骤缺 tool", id)
        val tool = AgentToolRegistry.find(toolId)
            ?: return AgentIssue("NF-AG-007", "未知工具：$toolId", id)
        val scopes = scopesOf(plan)
        if (tool.scopes.isNotEmpty() && !tool.scopes.all { it in scopes }) {
            return AgentIssue("NF-AG-006", "工具 ${tool.id} 超出权限范围", id)
        }
        if (AgentCapabilities.rank(tool.risk) >= DENIED_RISK) {
            return AgentIssue("NF-AG-005", "工具风险 ${tool.risk} 不允许执行", id)
        }
        return when (AgentCapabilities.decision(tool, scopes)) {
            AgentDecision.ALLOW, AgentDecision.ASK -> null
            AgentDecision.DENY -> AgentIssue("NF-AG-008", "工具 ${tool.id} 默认拒绝，需显式授权", id)
        }
    }

    /** 计划里需要用户审批的步骤（草稿写默认 ASK）。 */
    fun approvals(plan: JsonObject): List<String> {
        val scopes = scopesOf(plan)
        return (plan["steps"] as? JsonArray).orEmpty().mapNotNull { element ->
            val step = element as? JsonObject ?: return@mapNotNull null
            val tool = AgentToolRegistry.find(step.text("tool").orEmpty()) ?: return@mapNotNull null
            val id = step.text("id").orEmpty()
            if (AgentCapabilities.decision(tool, scopes) == AgentDecision.ASK) id else null
        }
    }

    private fun scopesOf(plan: JsonObject): Set<String> =
        ((plan["permissions"] as? JsonObject)?.get("scopes") as? JsonArray)
            ?.mapNotNull { it.jsonPrimitive.contentOrNull }?.toSet().orEmpty()

    private fun JsonObject.text(key: String): String? =
        (this[key] as? kotlinx.serialization.json.JsonPrimitive)?.contentOrNull
}
