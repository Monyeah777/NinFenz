package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * A6 导出的纯逻辑：装配稿 + 引用图片 → 最终 markdown。
 *
 * 放置规则（确定、可解释）：
 * 1. 锚点优先取该 image 块**前一个非空、非 image 的块**的文本；没有则退而取 image 块自身的
 *    原始 text（只要它不是 data-URI）。取锚点前 40 个字符，在装配稿里找**首个**包含它的段落。
 * 2. 命中 → 图片紧跟该段落之后；未命中 → 退回文末追加，并计入 `appendedAtEnd`。
 * 3. 装配稿里已含同一 data-URI 的不再插入；blocks 里重复的同一图片只插一次（保持首次出现顺序）。
 *    判定用子串匹配——正文里把同一 data-URI 当示例写着也会被当成"已含图"，这是保守取舍。
 *
 * `skipped` 只统计「引用图解析失败」（素材缺失/超限/空字节），已含图与重复图不计数。
 */
object DraftExport {
    data class ExpandResult(
        val markdown: String,
        val appended: Int,
        val skipped: Int,
        val skippedNames: List<String> = emptyList()
    )

    /** 放置结果：`inline` 是插到锚点段落后的数量，`appendedAtEnd` 是找不到锚点退回文末的数量。 */
    data class PlacementResult(
        val markdown: String,
        val inline: Int,
        val appendedAtEnd: Int,
        val skipped: Int,
        val skippedNames: List<String> = emptyList()
    )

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
        store: AssetStore
    ): PlacementResult {
        val anchors = anchorTexts(blocks)
        val stats = AssetReferenceImages.expandWithStats(blocks, store)
        val seen = mutableSetOf<String>()
        var out = markdown
        var inline = 0
        var appendedAtEnd = 0
        stats.blocks.forEachIndexed { index, block ->
            if (block.textOrNull("type") != "image") return@forEachIndexed
            val image = block.textOrNull("text")?.takeIf { it.startsWith("![") } ?: return@forEachIndexed
            if (image in out) return@forEachIndexed
            if (!seen.add(image)) return@forEachIndexed
            val anchor = anchors.getOrNull(index)
            val inserted = insertAfterAnchor(out, anchor, image)
            if (inserted != null) {
                out = inserted
                inline++
            } else {
                out = if (out.isBlank()) image else out + "\n\n" + image
                appendedAtEnd++
            }
        }
        return PlacementResult(out, inline, appendedAtEnd, stats.skipped, stats.skippedNames)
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
