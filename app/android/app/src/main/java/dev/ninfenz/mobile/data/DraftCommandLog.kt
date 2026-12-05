package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put

/**
 * A4 L5：块命令日志（`drafts/<id>/commands.jsonl`）。
 *
 * 每条命令存一次块快照（块数 × 文本）而不是最终文本：可以回放到任意命令，
 * 也能按块摘要比较两处时间点。日志是**追加式**，只保留最近 limit 条（默认 200）。
 * 这是“命令日志 + 时间旅行”的地基；真正的操作级逆命令仍由撤销栈负责。
 */
class DraftCommandLog(private val filesDir: File, private val limit: Int = 200) {

    fun file(draftId: String): File =
        File(File(File(filesDir, "drafts"), safe(draftId)), "commands.jsonl")

    fun append(draftId: String, seq: Int, blocks: JsonArray, at: Long = System.currentTimeMillis()) {
        val dir = file(draftId).parentFile ?: return
        dir.mkdirs()
        val command = buildJsonObject {
            put("seq", seq)
            put("at", at)
            put("blocks", blocks)
        }
        val target = file(draftId)
        val existing = if (target.isFile) target.readLines(Charsets.UTF_8).filter { it.isNotBlank() } else emptyList()
        val kept = (existing + command.toString()).takeLast(limit)
        AtomicFiles.writeText(target, kept.joinToString("\n") + "\n")
    }

    fun list(draftId: String): List<JsonObject> {
        val target = file(draftId)
        if (!target.isFile) return emptyList()
        return target.readLines(Charsets.UTF_8).mapNotNull { line ->
            runCatching { Json.parseToJsonElement(line).jsonObject }.getOrNull()
        }
    }

    /** 回放到第 index 条命令（0 基）；缺该条返回 null，不伪造。 */
    fun blocksAt(draftId: String, index: Int): JsonArray? {
        val command = list(draftId).getOrNull(index) ?: return null
        return command["blocks"] as? JsonArray
    }

    fun digestAt(draftId: String, index: Int): String? {
        val blocks = blocksAt(draftId, index) ?: return null
        return java.security.MessageDigest.getInstance("SHA-256")
            .digest(blocks.toString().toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }
    }

    fun clear(draftId: String) {
        file(draftId).delete()
    }

    private fun safe(id: String): String = id.filter { it.isLetterOrDigit() || it == '_' || it == '-' }.ifEmpty { "draft" }
}
