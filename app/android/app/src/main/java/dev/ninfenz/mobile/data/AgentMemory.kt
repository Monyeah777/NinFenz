package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** Agent 的本地记忆（v2 §2.7）：风格/术语/禁词/最近命令；不碰密钥与正文全文。 */
data class AgentMemorySnapshot(
    val styleName: String? = null,
    val tone: String = "",
    val person: String = "",
    val terms: Int = 0,
    val banned: Int = 0,
    val recentCommands: List<String> = emptyList()
) {
    val empty: Boolean get() = styleName == null && terms == 0 && banned == 0 && recentCommands.isEmpty()
}

class AgentMemory(private val filesDir: File) {

    fun load(): AgentMemorySnapshot {
        val styles = runCatching { StyleStore(filesDir).list() }.getOrDefault(emptyList())
        val active = styles.sortedBy { it.id }.firstOrNull()
        val recent = runCatching { CommandHistoryStore(filesDir).load() }.getOrDefault(emptyList())
        return AgentMemorySnapshot(
            styleName = active?.name,
            tone = active?.tone.orEmpty(),
            person = active?.person.orEmpty(),
            terms = active?.glossary?.size ?: 0,
            banned = active?.banned?.size ?: 0,
            recentCommands = recent
        )
    }

    /** 不给模型看密钥/全文：这里只产出可展示的计数与风格名。 */
    fun summary(): String {
        val memory = load()
        if (memory.empty) return ""
        return buildString {
            memory.styleName?.let { append("style=").append(it) }
            if (memory.terms > 0) append(" terms=").append(memory.terms)
            if (memory.banned > 0) append(" banned=").append(memory.banned)
            if (memory.recentCommands.isNotEmpty()) append(" recent=").append(memory.recentCommands.size)
        }.trim()
    }
}
