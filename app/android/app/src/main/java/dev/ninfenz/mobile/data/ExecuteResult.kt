package dev.ninfenz.mobile.data

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject

/**
 * D1 只读执行器的 UI 模型（core `agent-plan-execute`）。
 *
 * 执行器只会调**只读** op：写操作步骤要么被拒绝（`blocked`）、要么根本没执行，
 * 所以这里拿到的 trace 是真实产生的轨迹，可以直接填回轨迹输入框再走校验链路。
 */
data class ExecuteResult(
    val verdict: String,
    val executed: Int,
    val skipped: Int,
    val blocked: Int,
    val trace: JsonObject?,
    val issues: List<TraceIssue>
) {
    val passed: Boolean get() = verdict.equals("pass", ignoreCase = true)

    /** 填回输入框的轨迹文本；core 没给 trace 时为 null（不伪造空轨迹）。 */
    fun traceText(): String? = trace?.toString()

    companion object {
        const val EXECUTE_SCHEMA: String = "nf-agent-execute/1"

        private fun count(summary: JsonObject?, key: String): Int =
            (summary?.get(key) as? JsonPrimitive)?.intOrNull ?: 0

        fun from(result: JsonObject?): ExecuteResult? {
            val obj = result ?: return null
            val schema = (obj["schema"] as? JsonPrimitive)?.contentOrNull
            val verdict = (obj["verdict"] as? JsonPrimitive)?.contentOrNull
            if (schema != EXECUTE_SCHEMA || verdict.isNullOrBlank()) return null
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
            return ExecuteResult(
                verdict = verdict,
                executed = count(summary, "executed"),
                skipped = count(summary, "skipped"),
                blocked = count(summary, "blocked"),
                trace = obj["trace"] as? JsonObject,
                issues = issues
            )
        }

        fun fromText(text: String): ExecuteResult? = runCatching {
            from(Json.parseToJsonElement(text).jsonObject)
        }.getOrNull()
    }
}
