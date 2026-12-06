package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * 旧项目 → Draft 读取投影（v3 §6.5）：只读 Spec/装配结果，生成一份正文草稿。
 *
 * - 有装配结果时以装配 Markdown 为准（文字内容最接近成品）；
 * - 否则按 Spec 节/槽投影：节标题成 heading，槽位成带 `slot_ref` 的空段落；
 * - 不写回项目、不改 Spec/Graph；投影是新增草稿，旧项目原样可读。
 */
class ProjectDraftProjector(
    private val store: DraftStore
) {
    /** 纯函数：Spec → 块（节标题 + 槽位空段落），可单测。 */
    fun blocksFromSpec(spec: JsonObject): List<JsonObject> {
        val sections = spec["sections"]?.jsonArray ?: return emptyList()
        val defaultLevel = spec["heading_level"]?.jsonPrimitive?.intOrNull ?: 1
        val sorted = sections.mapNotNull { it as? JsonObject }
            .sortedBy { it["order"]?.jsonPrimitive?.intOrNull ?: Int.MAX_VALUE }
        val blocks = mutableListOf<JsonObject>()
        var index = 0
        for (section in sorted) {
            val title = section["title"]?.jsonPrimitive?.contentOrNull.orEmpty()
            if (title.isBlank()) continue
            index += 1
            blocks += buildJsonObject {
                put("id", "b_" + index.toString().padStart(3, '0'))
                put("type", "heading")
                put("text", title)
                put("level", section["level"]?.jsonPrimitive?.intOrNull ?: defaultLevel)
            }
            val slots = section["slots"] as? JsonArray ?: continue
            for (slot in slots) {
                val slotId = (slot as? JsonPrimitive)?.contentOrNull ?: continue
                index += 1
                blocks += buildJsonObject {
                    put("id", "b_" + index.toString().padStart(3, '0'))
                    put("type", "paragraph")
                    put("text", "")
                    put("slot_ref", slotId)
                }
            }
        }
        return blocks
    }

    /**
     * 生成并落盘投影草稿；装配文字优先，其次 Spec 结构。
     * 返回 core 返回的 nf-draft/1，失败返回 null（不写半成品）。
     */
    suspend fun project(
        title: String,
        projectId: String,
        spec: JsonObject,
        assemblyMarkdown: String? = null
    ): JsonObject? {
        // 幂等：同一项目已有草稿（索引或可从草稿重建）时直接复用，不重复建稿。
        existingDraft(projectId)?.let { return it }
        val text = assemblyMarkdown?.takeIf { it.isNotBlank() }
        val blocks = if (text == null) blocksFromSpec(spec) else emptyList()
        if (text == null && blocks.isEmpty()) return null
        val payload = buildJsonObject {
            put("title", title.ifBlank { "项目草稿" })
            put("project_id", projectId)
            if (text != null) {
                put("text", text)
            } else {
                put("blocks", buildJsonArray { blocks.forEach { add(it) } })
            }
        }
        val result = runCatching { store.createFromPayload(payload) }.getOrNull() ?: return null
        return result
    }

    private fun existingDraft(projectId: String): JsonObject? {
        val index = DraftIndex(store.root)
        val entry = runCatching { index.load()[projectId] }.getOrNull()
            ?: runCatching { index.rebuild()[projectId] }.getOrNull()
            ?: return null
        val draft = store.load(entry.draftId) ?: return null
        val owner = draft["project_id"]?.jsonPrimitive?.contentOrNull
        return if (owner == projectId) draft else null
    }
}
