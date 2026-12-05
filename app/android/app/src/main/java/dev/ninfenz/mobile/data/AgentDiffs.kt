package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/** 一次任务对某份草稿造成的块级差异（v2 §1.2 结果验收）。 */
data class AgentDraftDiff(
    val draftId: String,
    val added: Int,
    val removed: Int,
    val changed: Int,
    val moved: Int
) {
    val total: Int get() = added + removed + changed + moved
}

/** 用 core `draft-diff` 对比任务前后快照；任一侧缺失返回 null（不伪造差异）。 */
object AgentDiffs {

    suspend fun summarize(bridge: CoreBridge, draftId: String, before: JsonObject, after: JsonObject): AgentDraftDiff? {
        val response = bridge.call("draft-diff", kotlinx.serialization.json.buildJsonObject {
            put("from", before)
            put("to", after)
        })
        val result = response.resultObject() ?: return null
        val changes = result["changes"] as? JsonArray ?: return null
        var added = 0
        var removed = 0
        var changed = 0
        var moved = 0
        for (element in changes) {
            val op = (element as? JsonObject)?.get("op")?.jsonPrimitive?.contentOrNull ?: continue
            when (op) {
                "added" -> added += 1
                "removed" -> removed += 1
                "changed" -> changed += 1
                "moved" -> moved += 1
            }
        }
        return AgentDraftDiff(draftId, added, removed, changed, moved)
    }
}
