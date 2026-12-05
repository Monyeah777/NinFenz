package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** D1 v1 计划草稿：把用户输入拼成合法 nf-agent-plan，交给 AgentPolicy 校验。 */
data class AgentStepInput(
    val tool: String,
    val effect: String = "read",
    val risk: String = "R0"
)

object AgentPlanDraft {
    fun build(
        goal: String,
        steps: List<AgentStepInput>,
        scopes: List<String>,
        mode: String = "suggest"
    ): JsonObject? {
        val cleanGoal = goal.trim()
        if (cleanGoal.isEmpty() || steps.isEmpty() || scopes.isEmpty()) return null
        val id = "ap_" + cleanGoal.hashCode().toUInt().toString(16).padStart(8, '0')
        return buildJsonObject {
            put("schema", "nf-agent-plan/1")
            put("id", id)
            put("goal", cleanGoal)
            put("mode", mode)
            put("budget", buildJsonObject {
                put("max_steps", steps.size)
                put("max_tokens", 2_000)
                put("max_seconds", 60)
            })
            put("permissions", buildJsonObject {
                put("profile", mode)
                put("scopes", buildJsonArray { scopes.forEach { add(JsonPrimitive(it)) } })
            })
            put("steps", buildJsonArray {
                steps.forEachIndexed { index, step ->
                    add(buildJsonObject {
                        put("id", "s" + (index + 1))
                        put("tool", step.tool)
                        put("args", buildJsonObject { })
                        put("effect", step.effect)
                        put("risk", step.risk)
                        put("reversible", step.effect != "write")
                    })
                }
            })
            put("status", "planned")
        }
    }
}
