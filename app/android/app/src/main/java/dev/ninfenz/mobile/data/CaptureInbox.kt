package dev.ninfenz.mobile.data

import java.io.File
import java.security.MessageDigest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * A1 捕获箱：把一段素材落成草稿，并做内容级去重。
 *
 * 去重按「块文本指纹」比较（不依赖标题/来源），命中就复用已有草稿，
 * 避免同一段素材反复建草稿；索引就是 drafts/<id>/draft.json，坏文件跳过。
 */
class CaptureInbox(private val filesDir: File) {
    data class Capture(val draftId: String, val reused: Boolean)

    fun fingerprint(text: String): String {
        val normalized = text.trim().replace("\r\n", "\n")
        val bytes = MessageDigest.getInstance("SHA-256").digest(normalized.toByteArray(Charsets.UTF_8))
        return bytes.joinToString("") { "%02x".format(it) }
    }

    /** 与现有草稿内容指纹比对；命中返回 draft id。 */
    fun findExisting(text: String): String? {
        val target = fingerprint(text)
        val root = File(filesDir, "drafts")
        val dirs = root.listFiles { f -> f.isDirectory } ?: return null
        for (dir in dirs.sortedBy { it.name }) {
            val file = File(dir, "draft.json")
            if (!file.isFile) continue
            val draft = runCatching {
                Json.parseToJsonElement(file.readText(Charsets.UTF_8)).jsonObject
            }.getOrNull() ?: continue
            val id = draft.textOrNull("id") ?: continue
            if (fingerprintOf(draft) == target) return id
        }
        return null
    }

    /** 捕获：命中已有内容则复用，否则新建草稿（带项目信封时写 project_id）。 */
    suspend fun capture(store: DraftStore, title: String, text: String, projectId: String? = null): Capture {
        findExisting(text)?.let { return Capture(it, reused = true) }
        val draft = store.create(title, text, projectId)
        return Capture(draft.textOrNull("id").orEmpty(), reused = false)
    }

    private fun fingerprintOf(draft: JsonObject): String {
        val blocks = draft["blocks"] as? JsonArray ?: return ""
        val text = blocks.mapNotNull { element ->
            (element as? JsonObject)?.textOrNull("text")
        }.joinToString("\n")
        return fingerprint(text)
    }
}
