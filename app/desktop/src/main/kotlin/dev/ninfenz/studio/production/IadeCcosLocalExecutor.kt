package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreResponse
import java.io.File
import java.security.MessageDigest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray

/**
 * P5 本地形式执行（不是模型执行）：
 * 校验 task_digest + 形式约束，产出 ccos-result（无候选，只给 status）。
 * 不做事实/写作，不调模型；candidates 恒为空。
 */
class IadeCcosLocalExecutor(private val home: File) {
    private val json = Json { prettyPrint = true; ignoreUnknownKeys = true }

    fun execute(taskFile: File, outDir: File): CoreResponse {
        if (!taskFile.isFile) return CoreResponse.failure("NF-E-004", "task 不存在", "选择 task.json", 2)
        val task = runCatching { json.parseToJsonElement(taskFile.readText(Charsets.UTF_8)) as JsonObject }.getOrNull()
            ?: return CoreResponse.failure("NF-E-002", "task 解析失败", "检查 JSON", 1)
        val taskId = task["id"]?.jsonPrimitive?.content ?: return CoreResponse.failure("NF-E-003", "task 缺 id", "检查 task", 2)
        val digest = task["task_digest"]?.jsonPrimitive?.content ?: return CoreResponse.failure("NF-E-003", "task 缺 task_digest", "重新导出", 2)
        val payload = JsonObject(task.filterKeys { it != "task_digest" })
        if (sha256(payload.toString().toByteArray(Charsets.UTF_8)) != digest) {
            return CoreResponse.failure("NF-E-003", "task 摘要不符", "task 被改写", 1)
        }
        val constraints = task["constraints"] as? JsonObject
        val license = constraints?.get("license_status")?.jsonPrimitive?.content ?: "needs-review"
        val blocks = constraints?.get("selected_blocks")?.jsonPrimitive?.content?.toIntOrNull() ?: 0
        val status = if (license == "cleared" && blocks > 0) "succeeded" else "partial"
        val documentId = (task["source_ids"] as? JsonArray)?.firstOrNull()?.jsonPrimitive?.content ?: ""
        val result = buildJsonObject {
            put("schema", "nf-iade-ccos-result/1")
            put("task_id", taskId)
            put("task_digest", digest)
            put("document_id", documentId)
            put("status", status)
            putJsonArray("candidates") {}
            put("human_review", false)
        }
        outDir.mkdirs()
        File(outDir, "iade-result.json").writeText(json.encodeToString(JsonObject.serializer(), result), Charsets.UTF_8)
        return CoreResponse.ok(result)
    }

    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it.toInt() and 0xff) }
}
