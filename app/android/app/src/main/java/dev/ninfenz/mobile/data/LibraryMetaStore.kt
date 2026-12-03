package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** 库元数据：收藏 + 项目标签。 */
class LibraryMetaStore(private val filesDir: File) {
    private fun file(): File = File(filesDir, "library-meta.json")

    private data class Meta(
        val favorites: Set<String>,
        val tags: Map<String, Set<String>>,
        val archived: Set<String>
    )

    private fun read(): Meta {
        val f = file()
        if (!f.isFile) return Meta(emptySet(), emptyMap(), emptySet())
        return runCatching {
            val o = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
            val fav = o["favorites"]?.jsonArray?.mapNotNull { it.jsonPrimitive.content }?.toSet().orEmpty()
            val tags = o["tags"]?.jsonObject?.mapValues { (_, v) ->
                (v as? JsonArray)?.mapNotNull { it.jsonPrimitive.content }?.toSet().orEmpty()
            }.orEmpty()
            // 归档是后加字段：旧文件没有该键时按「未归档」处理（向后兼容）。
            val archived = o["archived"]?.jsonArray?.mapNotNull { it.jsonPrimitive.content }?.toSet().orEmpty()
            Meta(fav, tags, archived)
        }.getOrElse { Meta(emptySet(), emptyMap(), emptySet()) }
    }

    private fun write(meta: Meta) {
        val favArr = buildJsonArray { meta.favorites.sorted().forEach { add(JsonPrimitive(it)) } }
        val tagObj = buildJsonObject {
            meta.tags.toSortedMap().forEach { (id, values) ->
                put(id, buildJsonArray { values.sorted().forEach { add(JsonPrimitive(it)) } })
            }
        }
        val archivedArr = buildJsonArray { meta.archived.sorted().forEach { add(JsonPrimitive(it)) } }
        AtomicFiles.writeText(
            file(),
            buildJsonObject {
                put("favorites", favArr)
                put("tags", tagObj)
                put("archived", archivedArr)
            }.toString()
        )
    }

    fun favorites(): Set<String> = read().favorites
    fun isFavorite(id: String): Boolean = id in favorites()

    fun toggle(id: String): Boolean {
        val meta = read()
        val next = meta.favorites.toMutableSet()
        val added = if (next.contains(id)) { next.remove(id); false } else { next.add(id); true }
        write(meta.copy(favorites = next))
        return added
    }

    fun tags(id: String): Set<String> = read().tags[id].orEmpty()

    fun allTags(): Set<String> = read().tags.values.flatten().toSet()

    fun addTag(id: String, tag: String): Set<String> {
        val meta = read()
        val clean = tag.trim()
        if (clean.isEmpty()) return meta.tags[id].orEmpty()
        val next = meta.tags.toMutableMap()
        next[id] = (next[id].orEmpty() + clean)
        write(meta.copy(tags = next))
        return next[id].orEmpty()
    }

    fun removeTag(id: String, tag: String): Set<String> {
        val meta = read()
        val next = meta.tags.toMutableMap()
        val updated = next[id].orEmpty() - tag
        if (updated.isEmpty()) next.remove(id) else next[id] = updated
        write(meta.copy(tags = next))
        return updated
    }

    /** C5 归档：默认列表不含归档条目，用户可显式「显示归档」。 */
    fun archivedIds(): Set<String> = read().archived

    fun isArchived(id: String): Boolean = id in archivedIds()

    fun setArchived(id: String, archived: Boolean) {
        val meta = read()
        val next = meta.archived.toMutableSet()
        if (archived) next.add(id) else next.remove(id)
        write(meta.copy(archived = next))
    }
}
