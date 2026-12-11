package dev.ninfenz.mobile.data

/**
 * Quick 起稿的标题建议（v3 F1 顶尖化）：从用户素材里取一个可读标题，而不是全部叫「快速草稿」。
 *
 * 规则（确定性、可单测）：
 * 1. 跳过空行；去掉行首 `#` 与列表符号；
 * 2. 取第一句（中文 。！？ / 英文 .!? 断句）；
 * 3. 去首尾空白；超过 maxLen 截断并加省略号；
 * 4. 全空回退 [FALLBACK]。
 */
object QuickTitles {
    const val FALLBACK = "快速草稿"
    private val SENTENCE_END = Regex("[。！？!?，,；;.]")

    fun suggest(text: String, maxLen: Int = 30): String {
        val firstLine = text.lineSequence()
            .map { it.trim() }
            .firstOrNull { it.isNotBlank() }
            ?: return FALLBACK
        val cleanedLine = firstLine.trimStart('#', '-', '*', '>', ' ').trim()
        if (cleanedLine.isBlank()) return FALLBACK
        val firstSentence = cleanedLine.split(SENTENCE_END).firstOrNull { it.isNotBlank() }?.trim()
            ?: cleanedLine
        val title = firstSentence.ifBlank { cleanedLine }
        if (title.length <= maxLen) return title
        return title.take(maxLen).trimEnd() + "…"
    }
}
