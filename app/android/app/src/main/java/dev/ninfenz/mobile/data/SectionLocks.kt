package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * B3 V1：节锁定。锁住的节不参与「只重算这节」，避免手改过的成品被覆盖。
 *
 * 每份草稿一份 `files/section-locks/<draftId>.json`；坏档当空锁（不阻塞编辑），
 * 写入走 [AtomicFiles]；draftId 先过滤路径字符（与 safeDraftId 同一约束）。
 */
class SectionLockStore(private val filesDir: File) {

    companion object {
        const val SCHEMA = "nf-section-locks/1"
    }

    private fun file(draftId: String): File =
        File(File(filesDir, "section-locks"), safeId(draftId) + ".json")

    fun load(draftId: String): Set<String> {
        if (draftId.isBlank()) return emptySet()
        val f = file(draftId)
        if (!f.isFile) return emptySet()
        return runCatching {
            val root = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
            if (root["schema"]?.jsonPrimitive?.contentOrNull != SCHEMA) return emptySet()
            (root["locked"] as? JsonArray).orEmpty()
                .mapNotNull { (it as? kotlinx.serialization.json.JsonPrimitive)?.contentOrNull }
                .filter { it.isNotBlank() }
                .toSet()
        }.getOrDefault(emptySet())
    }

    /** 开/关一节；返回新的锁定集合（按 id 排序，保证落盘确定）。 */
    fun toggle(draftId: String, sectionId: String): Set<String> {
        if (draftId.isBlank() || sectionId.isBlank()) return load(draftId)
        val current = load(draftId)
        val next = if (sectionId in current) current - sectionId else current + sectionId
        save(draftId, next)
        return next
    }

    fun save(draftId: String, locked: Set<String>) {
        if (draftId.isBlank()) return
        val payload = buildJsonObject {
            put("schema", SCHEMA)
            put("locked", buildJsonArray {
                locked.filter { it.isNotBlank() }.sorted().forEach { add(kotlinx.serialization.json.JsonPrimitive(it)) }
            })
        }
        AtomicFiles.writeText(file(draftId), payload.toString())
    }

    fun clear(draftId: String) {
        val f = file(draftId)
        if (f.isFile) f.delete()
    }

    private fun safeId(raw: String): String =
        raw.trim().replace(Regex("[^A-Za-z0-9._-]"), "_").take(80).ifBlank { "draft" }
}
