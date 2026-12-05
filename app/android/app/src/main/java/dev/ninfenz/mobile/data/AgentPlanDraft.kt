package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * D1 v2 计划草稿：用户只选「工具」，effect/risk/可逆性由注册表派生。
 *
 * 这样计划里的风险等级不可能被手填改小（v2 §2.3 不变量：risk 由工具声明决定）。
 */
data class AgentStepInput(val tool: String)

object AgentPlanDraft {

    fun build(
        goal: String,
        steps: List<AgentStepInput>,
        scopes: List<String>,
        mode: String = "suggest"
    ): JsonObject? {
        val cleanGoal = goal.trim()
        if (cleanGoal.isEmpty() || steps.isEmpty() || scopes.isEmpty()) return null
        val specs = mutableListOf<AgentToolSpec>()
        for (step in steps) {
            val spec = AgentToolRegistry.find(step.tool.trim()) ?: return null
            specs += spec
        }
        val id = "ap_" + cleanGoal.hashCode().toUInt().toString(16).padStart(8, '0')
        return buildJsonObject {
            put("schema", "nf-agent-plan/1")
            put("id", id)
            put("goal", cleanGoal)
            put("mode", mode)
            put("budget", buildJsonObject {
                put("max_steps", specs.size)
                put("max_tokens", 2_000)
                put("max_seconds", 60)
            })
            put("permissions", buildJsonObject {
                put("profile", mode)
                put("scopes", buildJsonArray { scopes.forEach { add(JsonPrimitive(it)) } })
            })
            put("steps", buildJsonArray {
                specs.forEachIndexed { index, spec ->
                    add(buildJsonObject {
                        put("id", "s" + (index + 1))
                        put("tool", spec.id)
                        put("args", buildJsonObject { })
                        put("effect", spec.effect)
                        put("risk", spec.risk)
                        put("reversible", spec.reversible)
                    })
                }
            })
            put("status", "planned")
        }
    }
}
