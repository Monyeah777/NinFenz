package dev.ninfenz.mobile.data

/**
 * B7 长句拆分：把超过 [maxChars] 的句子在逗号/顿号/分号处拆成两句（确定性、不调模型）。
 *
 * 只在窗口内找标点；找不到时退化为在 `maxChars` 处硬切（英文优先退到空格）。
 * 终止标点（。！？!?）保留；拆出的前半句用「。」收尾。
 */
object LongSentence {
    private const val DELIMITERS = "，、；,;"
    private const val TERMINATORS = "。！？!?"

    fun split(text: String, maxChars: Int): Pair<String, Int> {
        if (maxChars <= 0 || text.length <= maxChars) return text to 0
        val out = StringBuilder()
        var splits = 0
        var start = 0
        var index = 0
        while (index < text.length) {
            if (text[index] in TERMINATORS) {
                val sentence = text.substring(start, index + 1)
                val (rewritten, count) = splitOne(sentence, maxChars)
                out.append(rewritten)
                splits += count
                start = index + 1
            }
            index++
        }
        out.append(text.substring(start))
        return out.toString() to splits
    }

    private fun splitOne(sentence: String, maxChars: Int): Pair<String, Int> {
        var remaining = sentence
        val output = StringBuilder()
        var splits = 0
        while (remaining.length > maxChars) {
            val windowEnd = maxChars.coerceAtMost(remaining.length - 1)
            var boundary = -1
            for (pos in windowEnd downTo (maxChars / 2).coerceAtLeast(1)) {
                if (remaining[pos] in DELIMITERS) {
                    boundary = pos
                    break
                }
            }
            if (boundary < 0) {
                boundary = windowEnd
                for (pos in windowEnd downTo (maxChars / 2).coerceAtLeast(1)) {
                    if (remaining[pos] == ' ') {
                        boundary = pos
                        break
                    }
                }
            }
            val head = remaining.substring(0, boundary).trimEnd('，', '、', '；', ',', ';', ' ')
            if (head.isEmpty()) break
            output.append(head).append('。')
            remaining = remaining.substring(boundary + 1).trimStart(' ', '，', '、', '；', ',', ';')
            splits++
        }
        output.append(remaining)
        return output.toString() to splits
    }
}
