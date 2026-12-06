package dev.ninfenz.mobile.data

import java.io.File
import java.security.MessageDigest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * B3 V2：节重算的内容寻址缓存。
 *
 * 缓存键 = 节 id + 该节源块内容摘要 + 槽位输入；键同上一次成功结果时，直接复用上次成品字节，
 * **不调 core**，从而实现「只重算变化的节」。每份草稿一份 `section-cache/<draftId>.json`；
 * 坏档当空缓存（只是少了优化，不影响正确性）。
 */
class SectionCacheStore(private val filesDir: File) {

    data class Entry(
        val inputDigest: String,
        val markdown: String,
        val before: String?,
        val after: String?,
        val outsideUnchanged: Boolean,
    )

    companion object {
        const val SCHEMA = "nf-section-cache/1"

        /** 源块 + 输入的内容摘要（顺序敏感）；不做跨设备同步，仅本机缓存。 */
        fun digestOf(sectionId: String, blocks: List<JsonObject>, slots: Map<String, String>): String {
            val payload = buildString {
                append(sectionId).append('\u0000')
                blocks.forEach { block ->
                    append(block["id"]?.jsonPrimitive?.contentOrNull.orEmpty()).append('\u0001')
                    append(block["text"]?.jsonPrimitive?.contentOrNull.orEmpty()).append('\u0001')
                    append(block["type"]?.jsonPrimitive?.contentOrNull.orEmpty()).append('\u0001')
                    append(block["level"]?.jsonPrimitive?.contentOrNull.orEmpty()).append('\u0002')
                }
                slots.toSortedMap().forEach { (key, value) ->
                    append(key).append('\u0003').append(value).append('\u0002')
                }
            }
            val bytes = MessageDigest.getInstance("SHA-256").digest(payload.toByteArray(Charsets.UTF_8))
            return bytes.joinToString("") { "%02x".format(it) }
        }
    }

    private fun file(draftId: String): File =
        File(File(filesDir, "section-cache"), safeId(draftId) + ".json")

    fun get(draftId: String, sectionId: String, inputDigest: String): Entry? {
        if (draftId.isBlank()) return null
        val f = file(draftId)
        if (!f.isFile) return null
        return runCatching {
            val root = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
            if (root["schema"]?.jsonPrimitive?.contentOrNull != SCHEMA) return null
            val entry = root["sections"]?.jsonObject?.get(sectionId) as? JsonObject ?: return null
            if (entry["input_digest"]?.jsonPrimitive?.contentOrNull != inputDigest) return null
            val markdown = entry["markdown"]?.jsonPrimitive?.contentOrNull ?: return null
            Entry(
                inputDigest = inputDigest,
                markdown = markdown,
                before = entry["before"]?.jsonPrimitive?.contentOrNull,
                after = entry["after"]?.jsonPrimitive?.contentOrNull,
                outsideUnchanged = entry["outside_unchanged"]?.jsonPrimitive?.contentOrNull != "false",
            )
        }.getOrNull()
    }

    fun put(draftId: String, sectionId: String, entry: Entry) {
        if (draftId.isBlank()) return
        val sections = mutableMapOf<String, JsonObject>()
        val f = file(draftId)
        if (f.isFile) {
            runCatching {
                val root = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
                if (root["schema"]?.jsonPrimitive?.contentOrNull == SCHEMA) {
                    root["sections"]?.jsonObject?.forEach { (key, value) ->
                        (value as? JsonObject)?.let { sections[key] = it }
                    }
                }
            }
        }
        sections[sectionId] = buildJsonObject {
            put("input_digest", entry.inputDigest)
            put("markdown", entry.markdown)
            put("before", entry.before ?: "")
            put("after", entry.after ?: "")
            put("outside_unchanged", entry.outsideUnchanged.toString())
        }
        val root = buildJsonObject {
            put("schema", SCHEMA)
            put("sections", JsonObject(sections))
        }
        AtomicFiles.writeText(f, root.toString())
    }

    fun clear(draftId: String) {
        val f = file(draftId)
        if (f.isFile) f.delete()
    }

    private fun safeId(raw: String): String =
        raw.trim().replace(Regex("[^A-Za-z0-9._-]"), "_").take(80).ifBlank { "draft" }
}
