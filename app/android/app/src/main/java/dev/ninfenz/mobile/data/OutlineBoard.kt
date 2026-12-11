package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** 大纲项：章节标题 + 覆盖的块（顺序即正文顺序）。 */
data class OutlineItem(
    val id: String,
    val title: String,
    val level: Int = 1,
    val blockIds: List<String> = emptyList()
)

/**
 * 大纲的纯逻辑：解析/序列化/增删合并拆分/排序。
 * 不做 IO、不调 core；落盘由 DraftStore.outline-apply 完成。
 */
object OutlineOps {
    fun parse(container: JsonObject): List<OutlineItem> {
        val arr = container["outline"] as? JsonArray ?: return emptyList()
        return arr.mapIndexedNotNull { index, element ->
            val obj = element as? JsonObject ?: return@mapIndexedNotNull null
            val title = obj["title"]?.jsonPrimitive?.contentOrNull?.trim().orEmpty()
            if (title.isEmpty()) return@mapIndexedNotNull null
            OutlineItem(
                id = obj["id"]?.jsonPrimitive?.contentOrNull ?: "o_${index + 1}",
                title = title,
                level = (obj["level"]?.jsonPrimitive?.intOrNull ?: 1).coerceIn(1, 6),
                blockIds = (obj["block_ids"] as? JsonArray)
                    ?.mapNotNull { (it as? JsonPrimitive)?.contentOrNull }
                    ?: emptyList()
            )
        }
    }

    fun toJson(items: List<OutlineItem>): JsonArray = buildJsonArray {
        items.forEachIndexed { index, item ->
            add(
                buildJsonObject {
                    put("id", item.id.ifBlank { "o_${index + 1}" })
                    put("title", item.title)
                    put("level", item.level.coerceIn(1, 6))
                    put(
                        "block_ids",
                        buildJsonArray { item.blockIds.forEach { add(JsonPrimitive(it)) } }
                    )
                }
            )
        }
    }

    fun moveUp(items: List<OutlineItem>, index: Int): List<OutlineItem> {
        if (index <= 0 || index >= items.size) return items
        return items.toMutableList().also { it.add(index - 1, it.removeAt(index)) }
    }

    fun moveDown(items: List<OutlineItem>, index: Int): List<OutlineItem> {
        if (index < 0 || index >= items.size - 1) return items
        return items.toMutableList().also { it.add(index + 1, it.removeAt(index)) }
    }

    fun rename(items: List<OutlineItem>, index: Int, title: String): List<OutlineItem> {
        val clean = title.trim()
        if (clean.isEmpty() || index !in items.indices) return items
        return items.toMutableList().also { it[index] = it[index].copy(title = clean) }
    }

    fun remove(items: List<OutlineItem>, index: Int): List<OutlineItem> {
        if (index !in items.indices || items.size <= 1) return items
        return items.toMutableList().also { it.removeAt(index) }
    }

    /** 与下一章合并：块按顺序拼接，标题保留两章信息。 */
    fun mergeWithNext(items: List<OutlineItem>, index: Int): List<OutlineItem> {
        if (index < 0 || index >= items.size - 1) return items
        val head = items[index]
        val next = items[index + 1]
        val merged = head.copy(
            title = "${head.title} / ${next.title}",
            blockIds = head.blockIds + next.blockIds
        )
        return items.toMutableList().also {
            it[index] = merged
            it.removeAt(index + 1)
        }
    }

    /** 拆成两章：块按中点切；至少 2 块才可拆。 */
    fun split(items: List<OutlineItem>, index: Int): List<OutlineItem> {
        if (index !in items.indices) return items
        val item = items[index]
        if (item.blockIds.size < 2) return items
        val cut = item.blockIds.size / 2
        val left = item.copy(blockIds = item.blockIds.take(cut))
        val right = item.copy(
            id = item.id + "-b",
            title = "${item.title} · 2",
            blockIds = item.blockIds.drop(cut)
        )
        return items.toMutableList().also {
            it[index] = left
            it.add(index + 1, right)
        }
    }

    fun blockCount(items: List<OutlineItem>): Int = items.sumOf { it.blockIds.size }

    fun same(a: List<OutlineItem>, b: List<OutlineItem>): Boolean =
        a.size == b.size && a.indices.all { i ->
            a[i].title == b[i].title &&
                a[i].level == b[i].level &&
                a[i].blockIds == b[i].blockIds
        }
}

/** A3 大纲覆盖率：逐节已写标记 + 汇总（常驻在编辑器大纲面板）。 */
data class OutlineCoverage(
    val writtenFlags: List<Boolean>,
    /** 每节正文字数权重；缺省时按节数等权。 */
    val weights: List<Int> = emptyList()
) {
    val total: Int get() = writtenFlags.size
    val written: Int get() = writtenFlags.count { it }
    val percent: Int get() = if (total == 0) 0 else (written * 100 / total).coerceIn(0, 100)
    /** A3 字数加权覆盖率：已写节的正文字数 / 全部节的正文字数。 */
    val weightedPercent: Int
        get() {
            if (total == 0) return 0
            if (weights.size != total || weights.sum() <= 0) return percent
            val covered = writtenFlags.indices.filter { writtenFlags[it] }
                .sumOf { weights.getOrElse(it) { 1 } }
            return (covered * 100 / weights.sum()).coerceIn(0, 100)
        }
    val complete: Boolean get() = total > 0 && written == total
}

/**
 * 覆盖率判定（只读、确定性）：一节算「已写」= 它有至少一段非空正文。
 * 优先用 outline 的 block_ids；没有 block_ids 时按标题匹配下一个同级/更高级标题前的块。
 */
object OutlineCoverageCalculator {
    fun compute(items: List<OutlineItem>, blocks: List<JsonObject>): OutlineCoverage {
        if (items.isEmpty()) return OutlineCoverage(emptyList())
        val byId = blocks.associateBy { it.blockId() }
        val flags = mutableListOf<Boolean>()
        val weights = mutableListOf<Int>()
        items.forEach { item ->
            val body = bodyBlocks(item, blocks, byId)
            val text = body.filter { it.type() != "heading" }.joinToString("") { it.text() }
            flags += text.isNotBlank()
            weights += text.length.coerceAtLeast(1)
        }
        return OutlineCoverage(flags, weights)
    }

    private fun bodyBlocks(
        item: OutlineItem,
        blocks: List<JsonObject>,
        byId: Map<String, JsonObject>
    ): List<JsonObject> {
        val direct = item.blockIds.mapNotNull { byId[it] }
        if (direct.isNotEmpty()) return direct
        if (item.blockIds.isNotEmpty()) return emptyList()
        val start = blocks.indexOfFirst { it.type() == "heading" && it.text().trim() == item.title }
        if (start < 0) return emptyList()
        return blocks.drop(start + 1)
            .takeWhile {
                !(it.type() == "heading" &&
                    (it["level"]?.jsonPrimitive?.contentOrNull?.toIntOrNull() ?: 2) <= item.level)
            }
    }
}
