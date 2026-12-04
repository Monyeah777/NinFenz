package dev.ninfenz.mobile.data

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject

/** D1 一条轨迹校验问题（core `agent-trace-check` 的 issues[]）。 */
data class TraceIssue(val code: String, val message: String, val stepId: String?)

/**
 * D1 轨迹校验的 UI 模型：只做**展示**，不代表"工具真的执行过"。
 * core 只判轨迹与计划是否自洽（schema 合规、step 存在/不重复/顺序、缺失、digest 一致）。
 */
data class TraceCheckUi(
    val verdict: String,
    val steps: Int,
    val ok: Int,
    val failed: Int,
    val skipped: Int,
    val missing: Int,
    val unexpected: Int,
    val outOfOrder: Int,
    /** D1：事件 tool 与计划 step tool 不一致的条数（core ≥ §162 才返回；缺字段按 0）。 */
    val toolMismatch: Int = 0,
    val issues: List<TraceIssue>
) {
    val passed: Boolean get() = verdict.equals("pass", ignoreCase = true)

    companion object {
        const val TRACE_CHECK_SCHEMA: String = "nf-agent-trace-check/1"

        private fun count(summary: JsonObject?, key: String): Int =
            (summary?.get(key) as? JsonPrimitive)?.intOrNull ?: 0

        /** 解析 `nf-agent-trace-check/1`；schema/verdict 不对返回 null（由 UI 显示"无法解析"）。 */
        fun from(result: JsonObject?): TraceCheckUi? {
            val obj = result ?: return null
            val schema = (obj["schema"] as? JsonPrimitive)?.contentOrNull
            val verdict = (obj["verdict"] as? JsonPrimitive)?.contentOrNull
            if (schema != TRACE_CHECK_SCHEMA || verdict.isNullOrBlank()) return null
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
            return TraceCheckUi(
                verdict = verdict,
                steps = count(summary, "steps"),
                ok = count(summary, "ok"),
                failed = count(summary, "failed"),
                skipped = count(summary, "skipped"),
                missing = count(summary, "missing"),
                unexpected = count(summary, "unexpected"),
                outOfOrder = count(summary, "out_of_order"),
                toolMismatch = count(summary, "tool_mismatch"),
                issues = issues
            )
        }

        /** 从原始 JSON 文本解析；畸形 JSON / 形状不对都返回 null。 */
        fun fromText(text: String): TraceCheckUi? = runCatching {
            from(Json.parseToJsonElement(text).jsonObject)
        }.getOrNull()
    }
}
