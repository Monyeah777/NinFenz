package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

@Serializable
data class IadeReviewCandidate(
    val index: Int,
    val blockId: String,
    val kind: String,
    val text: String,
    val confidence: Int,
    val decision: String = "pending",
)

@Serializable
data class IadeReview(
    val taskId: String,
    val documentId: String,
    val candidates: List<IadeReviewCandidate>,
)

/** Android 伴侣：导入 IADE/CCOS result，只做候选审阅（accept/reject），不自动发布。 */
class IadeReviewService(private val filesDir: File) {
    private val json = Json { prettyPrint = true; ignoreUnknownKeys = true }
    private val dir = File(filesDir, "iade/reviews")

    fun import(file: File): Pair<IadeReview?, String?> {
        val doc = runCatching {
            Json.parseToJsonElement(file.readText(Charsets.UTF_8)) as JsonObject
        }.getOrNull() ?: return null to "结果 JSON 解析失败"
        if (doc["human_review"]?.jsonPrimitive?.content == "true") return null to "结果已标人审，拒绝跳过审阅"
        val taskId = doc["task_id"]?.jsonPrimitive?.content ?: return null to "缺 task_id"
        val documentId = doc["document_id"]?.jsonPrimitive?.content ?: return null to "缺 document_id"
        val rows = (doc["candidates"] as? JsonArray) ?: JsonArray(emptyList())
        val candidates = rows.mapIndexedNotNull { index, row ->
            val obj = row as? JsonObject ?: return@mapIndexedNotNull null
            IadeReviewCandidate(
                index = index,
                blockId = obj["block_id"]?.jsonPrimitive?.content ?: "",
                kind = obj["kind"]?.jsonPrimitive?.content ?: "evidence",
                text = obj["text"]?.jsonPrimitive?.content ?: "",
                confidence = obj["confidence"]?.jsonPrimitive?.content?.toIntOrNull() ?: 0,
            )
        }
        return IadeReview(taskId, documentId, candidates) to null
    }

    /** 导出已接受候选为 nf-iade-ccos-result/1；桌面可导入回填。 */
    fun export(review: IadeReview): File? {
        val accepted = review.candidates.filter { it.decision == "accepted" }
        val rows = accepted.map { candidate ->
            buildJsonObject {
                put("block_id", candidate.blockId)
                put("kind", candidate.kind)
                put("text", candidate.text)
                put("confidence", 100)
            }
        }
        val result = buildJsonObject {
            put("schema", "nf-iade-ccos-result/1")
            put("task_id", review.taskId)
            put("document_id", review.documentId)
            put("status", "succeeded")
            put("candidates", kotlinx.serialization.json.JsonArray(rows))
            put("human_review", false)
        }
        dir.mkdirs()
        return runCatching {
            File(dir, "export-" + review.taskId + ".json").apply {
                writeText(json.encodeToString(JsonObject.serializer(), result), Charsets.UTF_8)
            }
        }.getOrNull()
    }

    fun save(review: IadeReview): Boolean {
        dir.mkdirs()
        return runCatching {
            File(dir, review.taskId + ".json").writeText(
                json.encodeToString(IadeReview.serializer(), review), Charsets.UTF_8
            )
            true
        }.getOrDefault(false)
    }
}
