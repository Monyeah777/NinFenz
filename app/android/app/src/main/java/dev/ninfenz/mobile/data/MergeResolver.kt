package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject

/**
 * A9 冲突逐条改选：core 合并时冲突一律保留 ours；这里按用户选择把某个块
 * 换成 theirs / 删除（对应侧为 null）。只改 blocks，digest 由后续编辑或保存重算。
 */
object MergeResolver {
    data class Outcome(val draft: JsonObject, val applied: Int)

    fun resolve(
        draft: JsonObject,
        conflicts: List<MergeConflict>,
        choices: Map<String, Boolean>
    ): Outcome {
        val blocks = (draft["blocks"] as? JsonArray)?.map { it as JsonObject }.orEmpty().toMutableList()
        var applied = 0
        conflicts.forEach { conflict ->
            val takeTheirs = choices[conflict.blockId] ?: return@forEach
            val chosen = if (takeTheirs) conflict.theirsBlock else conflict.oursBlock
            val index = blocks.indexOfFirst { (it["id"] as? kotlinx.serialization.json.JsonPrimitive)?.content == conflict.blockId }
            if (chosen == null) {
                if (index >= 0) {
                    blocks.removeAt(index)
                    applied++
                }
            } else if (index >= 0) {
                blocks[index] = chosen
                applied++
            } else {
                blocks.add(chosen)
                applied++
            }
        }
        val next = JsonObject(draft.toMutableMap().apply { this["blocks"] = JsonArray(blocks) })
        return Outcome(next, applied)
    }
}
