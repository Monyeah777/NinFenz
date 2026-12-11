package dev.ninfenz.mobile.data

import kotlin.math.abs

/** 大纲一节：标题 + 块引用（A3 约束求解的输出）。 */
data class OutlineSection(val title: String, val blockIds: List<String>)

/**
 * A3 L5：约束式大纲（切分求解）。
 *
 * 目标：把块序列切成 ≤maxSections 节、节内不超过 maxChars、尽量均衡（与目标长度的平方偏差最小），
 * 且**所有块恰好出现一次**（覆盖率 100%）。纯函数、确定性（同输入同输出）。
 *
 * 用的是精确 DP（块数 × 节数）；v2 原写 beam search，这里用同等约束下的精确解替代，
 * 换来“不可能约束也能证明不可行”，复杂度可控（500 块 × 6 节量级）。
 * 标题取该节第一块前 16 字——这里解决的是切分约束，不生成标题。
 */
object OutlineSolver {

    data class Constraints(
        val maxSections: Int = 6,
        val maxCharsPerSection: Int = 5_000
    )

    fun solve(blocks: List<Pair<String, String>>, constraints: Constraints = Constraints()): List<OutlineSection> {
        if (blocks.isEmpty()) return emptyList()
        val n = blocks.size
        val maxSections = constraints.maxSections.coerceIn(1, n)
        val maxChars = constraints.maxCharsPerSection.coerceAtLeast(1)
        val prefix = IntArray(n + 1)
        for (i in 0 until n) prefix[i + 1] = prefix[i] + blocks[i].second.length
        val total = prefix[n]
        val target = total.toDouble() / maxSections
        val inf = Double.MAX_VALUE
        val dp = Array(maxSections + 1) { DoubleArray(n + 1) { inf } }
        val prev = Array(maxSections + 1) { IntArray(n + 1) { -1 } }
        dp[0][0] = 0.0
        for (k in 1..maxSections) {
            for (i in 1..n) {
                for (j in 0 until i) {
                    if (dp[k - 1][j] == inf) continue
                    val chars = prefix[i] - prefix[j]
                    if (chars > maxChars) continue
                    val diff = chars - target
                    val cost = dp[k - 1][j] + diff * diff
                    if (cost < dp[k][i]) {
                        dp[k][i] = cost
                        prev[k][i] = j
                    }
                }
            }
        }
        var bestK = -1
        var bestCost = inf
        for (k in 1..maxSections) {
            if (dp[k][n] < bestCost || (dp[k][n] == bestCost && k < bestK)) {
                bestCost = dp[k][n]
                bestK = k
            }
        }
        if (bestK < 0) {
            // 有单块超上限：无法在不拆块的前提下满足，退化为每块一节（仍 100% 覆盖）。
            return blocks.mapIndexed { index, (id, text) ->
                OutlineSection(text.trim().take(16).ifBlank { "第 ${index + 1} 节" }, listOf(id))
            }
        }
        val sections = mutableListOf<OutlineSection>()
        var k = bestK
        var i = n
        while (k > 0) {
            val j = prev[k][i]
            if (j < 0) break
            val ids = blocks.subList(j, i).map { it.first }
            val title = blocks[j].second.trim().take(16).ifBlank { "第 ${sections.size + 1} 节" }
            sections += OutlineSection(title, ids)
            i = j
            k -= 1
        }
        return sections.reversed()
    }

    /** 均衡度（越小越均衡）；UI/测试可用。 */
    fun balance(sections: List<OutlineSection>, lengths: Map<String, Int>): Int {
        if (sections.isEmpty()) return 0
        val values = sections.map { section -> section.blockIds.sumOf { lengths[it] ?: 0 } }
        val mean = values.average()
        return values.sumOf { abs(it - mean).toInt() }
    }
}
