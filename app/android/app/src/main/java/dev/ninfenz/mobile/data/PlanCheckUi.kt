package dev.ninfenz.mobile.data

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject

/**
 * D1 计划预校验的 UI 模型（core `agent-plan-check`）。
 * 与 `TraceCheckUi` **结构不同**：这里是计划自身的结构与风险统计，不是执行轨迹。
 */
data class PlanCheckUi(
    val verdict: String,
    val steps: Int,
    val risky: Int,
    val irreversible: Int,
    val scopes: Int,
    val issues: List<TraceIssue>
) {
    val passed: Boolean get() = verdict.equals("pass", ignoreCase = true)

    companion object {
        const val PLAN_CHECK_SCHEMA: String = "nf-agent-plan-check/1"

        private fun count(summary: JsonObject?, key: String): Int =
            (summary?.get(key) as? JsonPrimitive)?.intOrNull ?: 0

        fun from(result: JsonObject?): PlanCheckUi? {
            val obj = result ?: return null
            val schema = (obj["schema"] as? JsonPrimitive)?.contentOrNull
            val verdict = (obj["verdict"] as? JsonPrimitive)?.contentOrNull
            if (schema != PLAN_CHECK_SCHEMA || verdict.isNullOrBlank()) return null
            val summary = obj["summary"] as? JsonObject
            val issues = (obj["issues"] as? JsonArray).orEmpty().mapNotNull { element ->
                val item = element as? JsonObject ?: return@mapNotNull null
                val code = (item["code"] as? JsonPrimitive)?.contentOrNull.orEmpty()
                if (code.isEmpty()) return@mapNotNull null
                TraceIssue(
                    code = code,
                    message = (item["message"] as? JsonPrimitive)?.contentOrNull.orEmpty(),
                    stepId = (item["step_id"] as? JsonPrimitive)?.contentOrNull
                )
            }
            return PlanCheckUi(
                verdict = verdict,
                steps = count(summary, "steps"),
                risky = count(summary, "risky"),
                irreversible = count(summary, "irreversible"),
                scopes = count(summary, "scopes"),
                issues = issues
            )
        }

        fun fromText(text: String): PlanCheckUi? = runCatching {
            from(Json.parseToJsonElement(text).jsonObject)
        }.getOrNull()
    }
}
