package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * A6 导出的纯逻辑：装配稿 + 引用图片 → 最终 markdown。
 *
 * 放置规则：
 * 1. **精确路径**（优先）：core `quick-assemble` 返回 `placements[{slot,start,end}]`（UTF-16 偏移），
 *    配合 [SlotBlockMapping] 得到「图片块 → 槽位」后，把图片插到该槽位 `end` 之后；
 *    多个精确插入按偏移**从后往前**做，避免前一次插入移动后一次的位置。
 * 2. **近似回退**：没有 placements / 槽位未映射 / 偏移非法时，沿用「锚点前 40 字 + 首个包含它的段落」。
 * 3. 仍找不到 → 文末追加，并计入 `appendedAtEnd`。
 * 4. 装配稿里已含同一 data-URI 的不再插入；blocks 里重复的同一图片只插一次（保持首次出现顺序）。
 *
 * `skipped` 只统计「引用图解析失败」（素材缺失/超限/空字节），已含图、重复图、回退都不计数。
 */
object DraftExport {
    data class ExpandResult(
        val markdown: String,
        val appended: Int,
        val skipped: Int,
        val skippedNames: List<String> = emptyList()
    )

    /** 放置结果：`inline` 是精确落位的数量，`appendedAtEnd` 是退回文末的数量。 */
    data class PlacementResult(
        val markdown: String,
        val inline: Int,
        val appendedAtEnd: Int,
        val skipped: Int,
        val skippedNames: List<String> = emptyList()
    )

    /** core 的槽位位置（UTF-16 code unit，可直接用于 String.substring）。 */
    data class Placement(val slot: String, val start: Int, val end: Int)

    fun parsePlacements(result: JsonObject): List<Placement> {
        val arr = result["placements"] as? JsonArray ?: return emptyList()
        return arr.mapNotNull { element ->
            val obj = element as? JsonObject ?: return@mapNotNull null
            val slot = (obj["slot"] as? JsonPrimitive)?.content ?: return@mapNotNull null
            val start = (obj["start"] as? JsonPrimitive)?.content?.toIntOrNull() ?: return@mapNotNull null
            val end = (obj["end"] as? JsonPrimitive)?.content?.toIntOrNull() ?: return@mapNotNull null
            if (start < 0 || end < start) null else Placement(slot, start, end)
        }
    }

    fun withReferenceImages(markdown: String, blocks: List<JsonObject>, store: AssetStore): String =
        expandWithPlacement(markdown, blocks, store).markdown

    fun expandWithStats(
        markdown: String,
        blocks: List<JsonObject>,
        store: AssetStore
    ): ExpandResult {
        val placed = expandWithPlacement(markdown, blocks, store)
        return ExpandResult(
            markdown = placed.markdown,
            appended = placed.inline + placed.appendedAtEnd,
            skipped = placed.skipped,
            skippedNames = placed.skippedNames
        )
    }

    fun expandWithPlacement(
        markdown: String,
        blocks: List<JsonObject>,
        store: AssetStore,
        slotByBlock: Map<Int, String> = emptyMap(),
        placements: List<Placement> = emptyList()
    ): PlacementResult {
        val anchors = anchorTexts(blocks)
        val stats = AssetReferenceImages.expandWithStats(blocks, store)
        val seen = mutableSetOf<String>()
        // 先把「可以精确落位」的图片按块顺序收起来（重复图/已含图在这里就被过滤掉）。
        val exact = mutableListOf<Triple<Int, String, Placement>>()
        val fallbacks = mutableListOf<Pair<Int, String>>()
        stats.blocks.forEachIndexed { index, block ->
            if (block.textOrNull("type") != "image") return@forEachIndexed
            val image = block.textOrNull("text")?.takeIf { it.startsWith("![") } ?: return@forEachIndexed
            if (image in markdown) return@forEachIndexed
            if (!seen.add(image)) return@forEachIndexed
            val slot = slotByBlock[index]
            val placement = slot?.let { s -> placements.firstOrNull { it.slot == s } }
            if (placement != null && placement.end <= markdown.length) {
                exact += Triple(index, image, placement)
            } else {
                fallbacks += index to image
            }
        }
        var out = markdown
        // 从后往前插，避免前一次插入把后一次的位置推走。
        // 同一槽位（同一 end）多图时，按块序号**倒序**插入：后插入的落在更靠前的位置，
        // 于是最终文档顺序与块顺序一致（倒序插入是「从后往前」策略在等偏移下的必然结果）。
        exact.sortedWith(
            compareByDescending<Triple<Int, String, Placement>> { it.third.end }
                .thenByDescending { it.first }
        ).forEach { (_, image, placement) ->
            out = insertAtOffset(out, placement.end, image)
        }
        var inline = exact.size
        var appendedAtEnd = 0
        fallbacks.forEach { (index, image) ->
            val inserted = insertAfterAnchor(out, anchors.getOrNull(index), image)
            if (inserted != null) {
                out = inserted
                inline++
            } else {
                out = if (out.isBlank()) image else out + PARAGRAPH_SEP + image
                appendedAtEnd++
            }
        }
        return PlacementResult(out, inline, appendedAtEnd, stats.skipped, stats.skippedNames)
    }

    private fun insertAtOffset(markdown: String, offset: Int, image: String): String {
        val at = offset.coerceIn(0, markdown.length)
        val before = markdown.substring(0, at)
        val after = markdown.substring(at)
        val prefix = when {
            before.isEmpty() || before.endsWith(PARAGRAPH_SEP) -> ""
            before.endsWith("\n") -> "\n"
            else -> PARAGRAPH_SEP
        }
        val suffix = when {
            after.isEmpty() || after.startsWith(PARAGRAPH_SEP) -> ""
            after.startsWith("\n") -> "\n"
            else -> PARAGRAPH_SEP
        }
        return before + prefix + image + suffix + after
    }

    /** 每个下标对应「若该块是 image，应该找什么文本当锚点」。 */
    private fun anchorTexts(blocks: List<JsonObject>): List<String?> {
        val out = mutableListOf<String?>()
        var previousText: String? = null
        blocks.forEach { block ->
            val type = block.textOrNull("type").orEmpty()
            val text = block.textOrNull("text").orEmpty().trim()
            if (type == "image") {
                val own = text.takeIf { it.isNotEmpty() && !it.startsWith("data:") && !it.startsWith("![") }
                out += (previousText ?: own)
            } else {
                if (text.isNotEmpty()) previousText = text
                out += null
            }
        }
        return out
    }

    /** 命中首个包含锚点前缀的段落 → 把图片插到该段之后；未命中返回 null。 */
    private fun insertAfterAnchor(markdown: String, anchor: String?, image: String): String? {
        val needle = anchor?.trim()?.take(ANCHOR_CHARS).orEmpty()
        if (needle.isEmpty()) return null
        val paragraphs = markdown.split(PARAGRAPH_SEP)
        val at = paragraphs.indexOfFirst { it.contains(needle) }
        if (at < 0) return null
        val next = paragraphs.toMutableList().apply { add(at + 1, image) }
        return next.joinToString(PARAGRAPH_SEP)
    }

    private fun JsonObject.textOrNull(key: String): String? =
        (this[key] as? JsonPrimitive)?.content

    private const val ANCHOR_CHARS = 40
    private const val PARAGRAPH_SEP = "\n\n"
}
