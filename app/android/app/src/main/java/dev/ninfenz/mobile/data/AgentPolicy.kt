package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/** D1 v1：只做“计划可执行性/越权”判定，不执行任何工具。 */
data class AgentIssue(val code: String, val message: String, val stepId: String? = null)

object AgentPolicy {
    private val effectScope = mapOf(
        "read" to setOf("draft", "project", "library", "pack"),
        "write" to setOf("draft", "project", "export", "library"),
        "network" to setOf("network")
    )
    private val deniedRisk = setOf("R3", "R4")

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

    /** 越权/高风险步骤一律拒绝（v1 不执行写与网络）。 */
    fun checkStep(step: JsonObject, plan: JsonObject): AgentIssue? {
        val id = step.text("id") ?: "?"
        val effect = step.text("effect") ?: return AgentIssue("NF-AG-004", "步骤缺 effect", id)
        val risk = step.text("risk") ?: "R0"
        if (risk in deniedRisk) {
            return AgentIssue("NF-AG-005", "步骤风险 $risk 不允许执行", id)
        }
        val scopes = ((plan["permissions"] as? JsonObject)?.get("scopes") as? JsonArray)
            ?.mapNotNull { it.jsonPrimitive.contentOrNull }?.toSet().orEmpty()
        val allowed = effectScope[effect] ?: return AgentIssue("NF-AG-004", "未知 effect：$effect", id)
        if (scopes.none { it in allowed }) {
            return AgentIssue("NF-AG-006", "步骤 effect=$effect 超出权限范围", id)
        }
        if (effect == "network" && "network" !in scopes) {
            return AgentIssue("NF-AG-006", "网络步骤未授权", id)
        }
        return null
    }

    private fun JsonObject.text(key: String): String? =
        (this[key] as? kotlinx.serialization.json.JsonPrimitive)?.contentOrNull
}
