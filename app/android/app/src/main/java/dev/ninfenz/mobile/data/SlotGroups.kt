package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull

/** B2 填槽分组：一章一组；归属不明的槽位落到 title=null 的「未分组」组。 */
data class SlotGroup(val title: String?, val fills: List<SlotFill>)

/**
 * 按 spec 的章节顺序分组：`sections[].slots` 是槽位 id 数组（SLT-xx），
 * 因此归属可确定；组内保持 fills 原顺序，未知槽位不丢、放到最后。
 */
object SlotGroups {
    fun group(spec: JsonObject?, fills: List<SlotFill>): List<SlotGroup> {
        if (fills.isEmpty()) return emptyList()
        val sections = (spec?.get("sections") as? JsonArray)
            ?.mapNotNull { it as? JsonObject }
            .orEmpty()
        if (sections.isEmpty()) return listOf(SlotGroup(null, fills))

        val slotSection = mutableMapOf<String, String>()
        val titlesInOrder = mutableListOf<String>()
        sections.forEach { section ->
            val title = (section["title"] as? JsonPrimitive)?.contentOrNull?.trim().orEmpty()
            if (title.isEmpty()) return@forEach
            if (title !in titlesInOrder) titlesInOrder.add(title)
            (section["slots"] as? JsonArray)?.forEach { element ->
                val id = (element as? JsonPrimitive)?.contentOrNull ?: return@forEach
                slotSection.putIfAbsent(id, title)
            }
        }

        val grouped = LinkedHashMap<String, MutableList<SlotFill>>()
        titlesInOrder.forEach { grouped[it] = mutableListOf() }
        val ungrouped = mutableListOf<SlotFill>()
        fills.forEach { fill ->
            val title = slotSection[fill.slotId]
            if (title != null) grouped.getOrPut(title) { mutableListOf() }.add(fill) else ungrouped.add(fill)
        }
        val result = grouped.filterValues { it.isNotEmpty() }
            .map { (title, items) -> SlotGroup(title, items) }
        return if (ungrouped.isEmpty()) result else result + SlotGroup(null, ungrouped)
    }
}
