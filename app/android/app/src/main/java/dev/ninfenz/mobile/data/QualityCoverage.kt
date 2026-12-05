package dev.ninfenz.mobile.data

/** B7 覆盖建议（文档级）：标题后是否有正文；不替代 A3 的逐节覆盖计算。 */
data class QualityCoverage(
    val headings: Int,
    val covered: Int,
    val missing: List<String>
) {
    val percent: Int get() = if (headings == 0) 100 else covered * 100 / headings
}

object QualityCoverageCalculator {
    fun fromBlocks(blocks: List<kotlinx.serialization.json.JsonObject>): QualityCoverage {
        val headingTexts = mutableListOf<String>()
        val covered = mutableListOf<Boolean>()
        blocks.forEachIndexed { index, block ->
            val type = block.textOrNull("type") ?: "paragraph"
            if (type != "heading") return@forEachIndexed
            val title = block.textOrNull("text").orEmpty().trim()
            headingTexts += title
            val next = blocks.getOrNull(index + 1)
            covered += !next?.textOrNull("text").isNullOrBlank() &&
                (next?.textOrNull("type") ?: "paragraph") != "heading"
        }
        val missing = headingTexts.filterIndexed { i, _ -> covered.getOrNull(i) != true }
        return QualityCoverage(headingTexts.size, covered.count { it }, missing)
    }
}
