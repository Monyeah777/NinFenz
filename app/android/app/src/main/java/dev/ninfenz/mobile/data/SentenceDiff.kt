package dev.ninfenz.mobile.data

/** 句级差异（A9 L5）：按句切分后做 LCS，返回增/删句数；不改正文。 */
data class SentenceDiffResult(val added: Int, val removed: Int, val unchanged: Int) {
    val different: Int get() = added + removed
}

object SentenceDiff {
    private val SPLIT = Regex("(?<=[。！？!?；;])")

    fun split(text: String): List<String> =
        text.split(SPLIT).map { it.trim() }.filter { it.isNotEmpty() }

    fun diff(before: String, after: String): SentenceDiffResult {
        val a = split(before)
        val b = split(after)
        val lcs = lcsLength(a, b)
        return SentenceDiffResult(
            added = b.size - lcs,
            removed = a.size - lcs,
            unchanged = lcs
        )
    }

    private fun lcsLength(a: List<String>, b: List<String>): Int {
        if (a.isEmpty() || b.isEmpty()) return 0
        // 句数上限保护：长文退化为“按集合对齐”，避免 O(n*m) 卡 UI。
        if (a.size * b.size > 250_000) {
            val set = a.toHashSet()
            return b.count { it in set }
        }
        var prev = IntArray(b.size + 1)
        var cur = IntArray(b.size + 1)
        for (i in a.indices) {
            for (j in b.indices) {
                cur[j + 1] = if (a[i] == b[j]) prev[j] + 1 else maxOf(prev[j + 1], cur[j])
            }
            val swap = prev
            prev = cur
            cur = swap
        }
        return prev[b.size]
    }
}
