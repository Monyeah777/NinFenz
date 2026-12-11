package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * C2 V2：编辑器界面状态（上次的面板 + 正文滚动位置），按草稿 id 存本机。
 *
 * 只存「位置」，不存正文草稿——正文真源仍是 draft.json；坏文件/坏条目跳过不抛。
 * 上限 [MAX] 篇，超出淘汰最旧（updated 小者）。
 */
class EditorUiStateStore(private val filesDir: File) {
    data class State(val pane: String, val scrollIndex: Int, val updatedAt: Long)

    companion object {
        const val MAX = 200
        const val SCHEMA = "nf-editor-ui/1"
    }

    private fun file(): File = File(filesDir, "editor-ui.json")

    fun load(draftId: String): State? = loadAll()[draftId]

    fun save(draftId: String, pane: String, scrollIndex: Int, at: Long = System.currentTimeMillis()) {
        if (draftId.isBlank()) return
        val all = loadAll().toMutableMap()
        all[draftId] = State(pane, scrollIndex.coerceAtLeast(0), at)
        val kept = all.entries.sortedByDescending { it.value.updatedAt }.take(MAX).associate { it.key to it.value }
        write(kept)
    }

    fun clear(draftId: String) {
        val all = loadAll().toMutableMap()
        if (all.remove(draftId) != null) write(all)
    }

    private fun loadAll(): Map<String, State> {
        val f = file()
        if (!f.isFile) return emptyMap()
        return runCatching {
            val root = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
            if (root["schema"]?.jsonPrimitive?.contentOrNull != SCHEMA) return emptyMap()
            val entries = root["drafts"] as? JsonObject ?: return emptyMap()
            entries.mapNotNull { (id, element) ->
                val obj = element as? JsonObject ?: return@mapNotNull null
                val pane = obj["pane"]?.jsonPrimitive?.contentOrNull ?: return@mapNotNull null
                val scroll = obj["scroll"]?.jsonPrimitive?.contentOrNull?.toIntOrNull()
                    ?: return@mapNotNull null
                val at = obj["updated_at"]?.jsonPrimitive?.contentOrNull?.toLongOrNull() ?: 0L
                id to State(pane, scroll.coerceAtLeast(0), at)
            }.toMap()
        }.getOrDefault(emptyMap())
    }

    private fun write(entries: Map<String, State>) {
        val root = buildJsonObject {
            put("schema", SCHEMA)
            put("drafts", buildJsonObject {
                entries.forEach { (id, state) ->
                    put(id, buildJsonObject {
                        put("pane", state.pane)
                        put("scroll", state.scrollIndex)
                        put("updated_at", state.updatedAt)
                    })
                }
            })
        }
        AtomicFiles.writeText(file(), root.toString())
    }
}
