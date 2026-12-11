package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreResponse
import java.io.File
import java.security.MessageDigest
import java.time.Instant
import java.util.UUID
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray

/**
 * P5 交接首片：把 IADE 选中块写成 CCOS task。
 * 不持密钥、不联网、不自动发布；CCOS 只接 task/result。
 */
class IadeCcosTaskService(private val iade: IadeService, private val home: File) {
    private val json = Json { prettyPrint = true }

    fun create(document: IadeDocument, blocks: List<IadeBlock>): CoreResponse {
        if (blocks.isEmpty()) return CoreResponse.failure("NF-E-003", "没有选中的块", "先选块", 2)
        val source = iade.source(document.id)
        val annotations = iade.annotations(document.id)
        val selectedIds = blocks.map { it.id }.toSet()
        val evidence = annotations.count { it.blockId in selectedIds }
        val payload = buildJsonObject {
            put("schema", "nf-iade-ccos-task/1")
            put("id", "ct_" + UUID.randomUUID().toString().replace("-", "").take(16))
            put("created_at", Instant.now().toString())
            putJsonArray("source_ids") { add(kotlinx.serialization.json.JsonPrimitive(document.id)) }
            putJsonArray("block_ids") { blocks.forEach { add(kotlinx.serialization.json.JsonPrimitive(it.id)) } }
            put("constraints", buildJsonObject {
                put("license_status", source?.licenseStatus ?: "needs-review")
                put("selected_blocks", blocks.size)
                put("evidence_annotations", evidence)
            })
            put("instructions", "对选中块做证据抽取/一致性检查；只返回候选，不自动发布。")
            put("policy", buildJsonObject { put("keys", "ccos-only"); put("auto_publish", false) })
        }
        val digest = sha256(payload.toString().toByteArray(Charsets.UTF_8))
        val task = buildJsonObject {
            for ((k, v) in payload) put(k, v)
            put("task_digest", digest)
        }
        return CoreResponse.ok(task)
    }

    fun write(document: IadeDocument, blocks: List<IadeBlock>, outDir: File): CoreResponse {
        val response = create(document, blocks)
        if (!response.ok) return response
        val task = response.resultObject() ?: return CoreResponse.failure("NF-E-002", "task 无结果", "重试", 1)
        outDir.mkdirs()
        val taskDir = File(home, "iade/ccos/tasks")
        taskDir.mkdirs()
        val taskId = task["id"]?.toString()?.trim('"') ?: "task"
        File(taskDir, taskId + ".json").writeText(json.encodeToString(JsonObject.serializer(), task), Charsets.UTF_8)
        File(outDir, "iade-ccos-task.json").writeText(
            json.encodeToString(JsonObject.serializer(), task), Charsets.UTF_8
        )
        return CoreResponse.ok(task)
    }

    private fun sha256(bytes: ByteArray): String =
        MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it.toInt() and 0xff) }
}
