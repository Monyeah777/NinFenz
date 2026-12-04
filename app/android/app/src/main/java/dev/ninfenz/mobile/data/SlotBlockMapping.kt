package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * A6：把「草稿块」映射到「装配槽位 id」。
 *
 * 与 core `quick_assemble` 的生成顺序严格一致（app/core/src/ops/quick.rs）：
 * 按 blocks 顺序取 **非 heading 且带 `text` 字符串** 的块，依次对应 spec.slots 的顺序；
 * heading 与没有 text 字段的块不消耗槽位。槽位耗尽后剩余块没有归属（null）。
 */
object SlotBlockMapping {
    fun assign(blocks: List<JsonObject>, slots: List<String>): Map<Int, String> {
        val out = LinkedHashMap<Int, String>()
        var next = 0
        blocks.forEachIndexed { index, block ->
            if (textOf(block) == null) return@forEachIndexed
            if (next >= slots.size) return@forEachIndexed
            out[index] = slots[next]
            next++
        }
        return out
    }

    /** 非 heading 且带 text 的块才算「进槽位的块」；与 core 的 filter_map 条件同源。 */
    fun textOf(block: JsonObject): String? {
        val type = (block["type"] as? JsonPrimitive)?.content ?: "paragraph"
        if (type == "heading") return null
        return (block["text"] as? JsonPrimitive)?.content
    }
}
