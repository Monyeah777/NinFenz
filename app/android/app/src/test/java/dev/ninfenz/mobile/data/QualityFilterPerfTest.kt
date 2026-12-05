package dev.ninfenz.mobile.data

import org.junit.Assert.assertTrue
import org.junit.Test

/** B7 展示层预算：10k 条问题去重/排序/过滤。 */
class QualityFilterPerfTest {
    @Test
    fun tenThousandIssuesFilterUnderBudget() {
        val issues = (0 until 10_000).map { i ->
            QualityIssue(
                code = "QL-00" + (i % 5),
                severity = if (i % 7 == 0) "error" else "warn",
                kind = "readability",
                blockId = "b_%05d".format(i % 3_000),
                message = "第 $i 条"
            )
        }
        val start = System.nanoTime()
        val visible = QualityFilter.visible(issues, emptySet())
        val elapsedMs = (System.nanoTime() - start) / 1_000_000
        assertTrue("10k 问题过滤 ${elapsedMs}ms", elapsedMs < 500)
        assertTrue(visible.isNotEmpty())
    }
}
