package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.contentOrNull

/** B7 一条质量建议：只提示，不阻断导出。 */
data class QualityIssue(
    val code: String,
    val severity: String,
    val kind: String,
    val blockId: String?,
    val message: String
)

/** `nf-quality-lite/1` 的解析；blocking 恒 false，客户端不需要也不应该拦导出。 */
object QualityReport {
    fun parse(report: JsonObject): List<QualityIssue> {
        val arr = report["issues"] as? JsonArray ?: return emptyList()
        return arr.mapNotNull { element ->
            val obj = element as? JsonObject ?: return@mapNotNull null
            val code = obj["code"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
            QualityIssue(
                code = code,
                severity = obj["severity"]?.jsonPrimitive?.contentOrNull ?: "warn",
                kind = obj["kind"]?.jsonPrimitive?.contentOrNull ?: "readability",
                blockId = obj["block_id"]?.jsonPrimitive?.contentOrNull,
                message = obj["message"]?.jsonPrimitive?.contentOrNull.orEmpty()
            )
        }
    }

    fun counts(report: JsonObject): Triple<Int, Int, Int> {
        val c = report["counts"] as? JsonObject ?: return Triple(0, 0, 0)
        fun at(key: String) = c[key]?.jsonPrimitive?.contentOrNull?.toIntOrNull() ?: 0
        return Triple(at("error"), at("warn"), at("info"))
    }
}
