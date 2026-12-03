package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject

/** A10 双语对照一行：源文 + 命中的术语（目标文由用户输入，本机不做机器翻译）。 */
data class BilingualRow(
    val blockId: String,
    val source: String,
    val glossaryTerms: List<String>
)

/**
 * A10 双语对照骨架：只挑有正文的块，标注源文里命中的术语（term 或其别名），
 * 目标文完全由用户输入——离线、无模型，不伪造翻译。
 */
object BilingualPlan {
    fun rows(
        blocks: List<JsonObject>,
        glossary: List<Pair<String, List<String>>>,
        limit: Int = 50
    ): List<BilingualRow> = blocks.mapNotNull { block ->
        if (block.type() == "heading") return@mapNotNull null
        val source = block.text().trim()
        if (source.isEmpty()) return@mapNotNull null
        val terms = glossary.mapNotNull { (term, aliases) ->
            if (source.contains(term) || aliases.any { it.isNotBlank() && source.contains(it) }) term else null
        }.distinct()
        BilingualRow(block.blockId(), source, terms)
    }.take(limit.coerceAtLeast(1))
}
