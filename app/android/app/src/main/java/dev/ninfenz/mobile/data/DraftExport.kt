package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject

/**
 * A6 导出的纯逻辑：装配稿 + 引用图片 → 最终 markdown（图片追加文末）。
 * 去重口径：装配稿里已含同一 data-URI 的不再追加；blocks 里重复的同一图片只追加一次
 * （保持首次出现顺序）。判定用子串匹配——正文里若把同一 data-URI 当示例写着，
 * 也会被当成"已含图"而跳过追加，这是刻意的保守取舍。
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

    fun withReferenceImages(markdown: String, blocks: List<JsonObject>, store: AssetStore): String =
        expandWithStats(markdown, blocks, store).markdown

    fun expandWithStats(
        markdown: String,
        blocks: List<JsonObject>,
        store: AssetStore
    ): ExpandResult {
        val stats = AssetReferenceImages.expandWithStats(blocks, store)
        val images = stats.blocks
            .filter { (it["type"] as? kotlinx.serialization.json.JsonPrimitive)?.content == "image" }
            .mapNotNull { block ->
                (block["text"] as? kotlinx.serialization.json.JsonPrimitive)?.content
                    ?.takeIf { it.startsWith("![") }
            }
        val seen = mutableSetOf<String>()
        val pending = images.filter { image -> image !in markdown && seen.add(image) }
        val out = if (pending.isEmpty()) markdown else markdown + "\n\n" + pending.joinToString("\n\n")
        return ExpandResult(out, pending.size, stats.skipped, stats.skippedNames)
    }
}
