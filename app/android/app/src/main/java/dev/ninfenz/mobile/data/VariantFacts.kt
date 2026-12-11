package dev.ninfenz.mobile.data

/**
 * B4 V2：多形态一致校验（事实点 + 禁词），只读、确定性、可解释。
 *
 * 事实点取「数字、引号内专名、拉丁词」三类——不猜语义，只保可核对的东西：
 * 摘要/问答/卡片等变体不该丢 base 里的数字与专名。禁词来自当前风格档案，命中即报。
 */
data class VariantFidelity(
    val variantId: String,
    val missingFacts: List<String>,
    val bannedHits: List<String>,
) {
    val clean: Boolean get() = missingFacts.isEmpty() && bannedHits.isEmpty()
}

object VariantFacts {

    private val LATIN = Regex("[A-Za-z][A-Za-z0-9_-]{1,}")
    private val NUMBER = Regex("\\d+(?:\\.\\d+)?%?")
    private val QUOTED = Regex("[「『《\"]([^」』》\"]{2,20})[」』》\"]")

    fun factsOf(text: String): List<String> {
        val out = LinkedHashSet<String>()
        QUOTED.findAll(text).forEach { m -> out += m.groupValues[1].trim() }
        NUMBER.findAll(text).forEach { out += it.value }
        LATIN.findAll(text).forEach { out += it.value }
        return out.filter { it.isNotBlank() }.take(40)
    }

    /**
     * 对每个变体比对 base 的事实点；命中禁词也报。变体文本为空时跳过（没有内容就谈不上丢事实）。
     */
    fun check(
        baseText: String,
        variants: List<Pair<String, String>>,
        banned: List<String> = emptyList(),
    ): List<VariantFidelity> {
        val facts = factsOf(baseText)
        return variants.map { (id, text) ->
            val missing = if (text.isBlank()) emptyList() else facts.filterNot { text.contains(it) }
            val hits = if (text.isBlank()) emptyList() else banned.filter { it.isNotBlank() && text.contains(it) }
            VariantFidelity(id, missing.take(20), hits.distinct().take(20))
        }
    }
}
