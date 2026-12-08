package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreResponse
import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * P5 结果导入：只把 CCOS candidates 写入候选区，必须人审。
 * 不接受 human_review=true 的“已审”结果，也不自动发布。
 */
class IadeCcosResultService(private val iade: IadeService, private val home: File) {
    private val json = Json { ignoreUnknownKeys = true }

    fun import(resultFile: File): CoreResponse {
        if (!resultFile.isFile) return CoreResponse.failure("NF-E-004", "结果文件不存在", "选择 JSON", 2)
        val result = runCatching {
            json.parseToJsonElement(resultFile.readText(Charsets.UTF_8)) as JsonObject
        }.getOrNull() ?: return CoreResponse.failure("NF-E-002", "结果 JSON 解析失败", "检查文件", 1)
        if (result["human_review"]?.jsonPrimitive?.content == "true") {
            return CoreResponse.failure("NF-E-003", "结果标记为已人审；IADE 拒绝跳过人审", "由 IADE 内人审", 3)
        }
        val documentId = result["document_id"]?.jsonPrimitive?.content
            ?: return CoreResponse.failure("NF-E-003", "结果缺 document_id", "检查 CCOS 输出", 2)
        val taskId = result["task_id"]?.jsonPrimitive?.content ?: return CoreResponse.failure("NF-E-003", "结果缺 task_id", "检查 CCOS 输出", 2)
        val taskFile = File(File(home, "iade/ccos/tasks"), taskId + ".json")
        if (taskFile.isFile) {
            val task = runCatching { json.parseToJsonElement(taskFile.readText(Charsets.UTF_8)) as JsonObject }.getOrNull()
            val expected = task?.get("task_digest")?.jsonPrimitive?.content
            val actual = result["task_digest"]?.jsonPrimitive?.content
            if (expected != null && expected != actual) {
                return CoreResponse.failure("NF-E-003", "结果 task_digest 与本地 task 不符", "重新导出 task/result", 1)
            }
        }
        val candidates = result["candidates"] as? JsonArray ?: JsonArray(emptyList())
        var imported = 0
        for (row in candidates) {
            val obj = row as? JsonObject ?: continue
            val blockId = obj["block_id"]?.jsonPrimitive?.content ?: continue
            val text = obj["text"]?.jsonPrimitive?.content ?: continue
            val kind = obj["kind"]?.jsonPrimitive?.content ?: "evidence"
            if (iade.addAnnotation(documentId, blockId, text, kind)) imported++
        }
        return CoreResponse.ok(buildJsonObject {
            put("schema", "nf-iade-ccos-result-import/1")
            put("imported", imported)
            put("candidates", candidates.size)
        })
    }
}
