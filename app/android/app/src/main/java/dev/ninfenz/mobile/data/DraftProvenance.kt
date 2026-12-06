package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject

/**
 * A2 V2：段落级溯源。
 *
 * 对每个块，找**最短**的、规范化后包含该块文本的素材原文；找不到就是未溯源。
 * 纯字面包含，不做语义猜测；多素材时优先更短的来源（更具体的出处）。
 */
object DraftProvenance {
    data class Hit(val blockId: String, val source: SourceTextStore.Source)
    data class Report(val hits: List<Hit>, val total: Int) {
        val attributed: Int get() = hits.size
        val unmatched: Int get() = total - hits.size
        fun sourceOf(blockId: String): SourceTextStore.Source? = hits.firstOrNull { it.blockId == blockId }?.source
    }

    fun attribute(blocks: List<JsonObject>, sources: List<SourceTextStore.Source>): Report {
        val eligible = sources.filter { it.text.isNotBlank() }
        val hits = mutableListOf<Hit>()
        blocks.forEach { block ->
            val id = block.blockId()
            val text = normalize(block.text())
            if (text.isEmpty()) return@forEach
            val match = eligible
                .filter { it.digest.isNotBlank() && normalize(it.text).contains(text) }
                .minByOrNull { it.text.length }
                ?: return@forEach
            hits += Hit(id, match)
        }
        return Report(hits, blocks.size)
    }

    private fun normalize(text: String): String = text.trim().replace(Regex("""\s+"""), " ")
}
