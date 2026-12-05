package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** B7 问题标识：同一 block 的同类问题只算一条；消息里的数字变化不产生新标识。 */
fun QualityIssue.key(): String = listOf(code, kind, blockId ?: "-").joinToString("|")

/** B7 “可忽略”本地持久化：`files/quality-ignore/<draft>.json`，不进导出/不联网。 */
class QualityIgnoreStore(private val filesDir: File) {
    private fun file(draftId: String): File = File(File(filesDir, "quality-ignore"), "$draftId.json")

    fun load(draftId: String): Set<String> {
        val f = file(draftId)
        if (!f.isFile) return emptySet()
        return runCatching {
            Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject["ignored"]
                ?.jsonArray
                ?.mapNotNull { it.jsonPrimitive.contentOrNull }
                ?.toSet()
                .orEmpty()
        }.getOrDefault(emptySet())
    }

    fun ignore(draftId: String, issue: QualityIssue): Set<String> = save(draftId, load(draftId) + issue.key())

    fun restore(draftId: String, issue: QualityIssue): Set<String> = save(draftId, load(draftId) - issue.key())

    private fun save(draftId: String, keys: Set<String>): Set<String> {
        val f = file(draftId)
        f.parentFile?.mkdirs()
        AtomicFiles.writeText(
            f,
            buildJsonObject {
                put("schema", "nf-quality-ignore/1")
                put("ignored", JsonArray(keys.sorted().map { JsonPrimitive(it) }))
            }.toString()
        )
        return keys
    }
}

/** B7 展示层：去重 + 严重级排序 + 过滤已忽略。 */
object QualityFilter {
    fun visible(
        issues: List<QualityIssue>,
        ignored: Set<String>,
        showIgnored: Boolean = false,
        severity: String? = null
    ): List<QualityIssue> {
        val seen = mutableSetOf<String>()
        return issues
            .filter { issue ->
                val key = issue.key()
                if (!seen.add(key)) return@filter false
                if (severity != null && issue.severity != severity) return@filter false
                showIgnored || key !in ignored
            }
            .sortedWith(compareBy({ severityRank(it.severity) }, { it.blockId ?: "" }))
    }

    fun severityRank(severity: String): Int = when (severity) {
        "error" -> 0
        "warn" -> 1
        else -> 2
    }
}
