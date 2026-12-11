package dev.ninfenz.mobile.data

/** A5 建议 diff：字符级 LCS（短文本），产出“原文/建议”两侧分段，供 UI 高亮增删。 */
enum class DiffKind { SAME, REMOVED, ADDED }

data class DiffSpan(val text: String, val kind: DiffKind)

object WordDiff {
    private const val MAX_CELLS = 250_000

    fun diff(before: String, after: String): Pair<List<DiffSpan>, List<DiffSpan>> {
        if (before.isEmpty() && after.isEmpty()) return emptyList<DiffSpan>() to emptyList()
        if (before.length.toLong() * after.length > MAX_CELLS) {
            return listOf(DiffSpan(before, DiffKind.REMOVED)) to listOf(DiffSpan(after, DiffKind.ADDED))
        }
        val n = before.length
        val m = after.length
        val dp = Array(n + 1) { IntArray(m + 1) }
        for (i in n - 1 downTo 0) {
            for (j in m - 1 downTo 0) {
                dp[i][j] = if (before[i] == after[j]) {
                    dp[i + 1][j + 1] + 1
                } else {
                    maxOf(dp[i + 1][j], dp[i][j + 1])
                }
            }
        }
        val left = mutableListOf<DiffSpan>()
        val right = mutableListOf<DiffSpan>()
        var i = 0
        var j = 0
        while (i < n && j < m) {
            when {
                before[i] == after[j] -> {
                    append(left, before[i].toString(), DiffKind.SAME)
                    append(right, after[j].toString(), DiffKind.SAME)
                    i++
                    j++
                }
                dp[i + 1][j] >= dp[i][j + 1] -> {
                    append(left, before[i].toString(), DiffKind.REMOVED)
                    i++
                }
                else -> {
                    append(right, after[j].toString(), DiffKind.ADDED)
                    j++
                }
            }
        }
        while (i < n) { append(left, before[i].toString(), DiffKind.REMOVED); i++ }
        while (j < m) { append(right, after[j].toString(), DiffKind.ADDED); j++ }
        return left to right
    }

    private fun append(spans: MutableList<DiffSpan>, text: String, kind: DiffKind) {
        val last = spans.lastOrNull()
        if (last != null && last.kind == kind) {
            spans[spans.size - 1] = DiffSpan(last.text + text, kind)
        } else {
            spans += DiffSpan(text, kind)
        }
    }
}
