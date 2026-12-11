package dev.ninfenz.mobile.data

/**
 * D2 高亮：把查询词在标题/摘要里的命中位置算出来（大小写不敏感、按空白分词、重叠区间合并）。
 *
 * 只返回区间，不依赖 Compose；UI 侧据此拼 AnnotatedString 加粗/着色。
 */
object SearchHighlight {
    data class Span(val start: Int, val end: Int)

    fun spans(text: String, query: String): List<Span> {
        if (text.isEmpty()) return emptyList()
        val terms = query.trim().split(Regex("""\s+""")).filter { it.isNotBlank() }
        if (terms.isEmpty()) return emptyList()
        val lower = text.lowercase()
        val ranges = mutableListOf<Span>()
        for (term in terms) {
            val needle = term.lowercase()
            var from = 0
            while (from <= lower.length - needle.length) {
                val index = lower.indexOf(needle, from)
                if (index < 0) break
                ranges += Span(index, index + needle.length)
                from = index + needle.length
            }
        }
        if (ranges.isEmpty()) return emptyList()
        val sorted = ranges.sortedBy { it.start }
        val merged = mutableListOf<Span>()
        for (span in sorted) {
            val last = merged.lastOrNull()
            if (last != null && span.start <= last.end) {
                merged[merged.size - 1] = Span(last.start, maxOf(last.end, span.end))
            } else {
                merged += span
            }
        }
        return merged
    }
}
