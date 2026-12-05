package dev.ninfenz.mobile.data

import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** B7 可忽略：本地持久化、去重、严重级排序、显示已忽略。 */
class QualityIgnoreTest {
    private fun issue(code: String, severity: String = "warn", block: String? = "b_01") =
        QualityIssue(code, severity, "readability", block, "msg")

    @Test
    fun ignoreAndRestoreRoundTrip() {
        val dir = Files.createTempDirectory("nf-quality-ignore").toFile()
        val store = QualityIgnoreStore(dir)
        assertTrue(store.load("d_01").isEmpty())
        store.ignore("d_01", issue("QL-001"))
        assertEquals(1, store.load("d_01").size)
        store.restore("d_01", issue("QL-001"))
        assertTrue(store.load("d_01").isEmpty())
    }

    @Test
    fun visibleDedupesAndSortsBySeverity() {
        val issues = listOf(
            issue("QL-002", "info"),
            issue("QL-001", "warn"),
            issue("QL-001", "warn"), // 同 block+code 重复
            issue("QL-003", "error")
        )
        val visible = QualityFilter.visible(issues, emptySet())
        assertEquals(3, visible.size)
        assertEquals("QL-003", visible[0].code)
        assertEquals("QL-001", visible[1].code)
        assertEquals("QL-002", visible[2].code)
    }

    @Test
    fun ignoredHiddenUnlessShowIgnored() {
        val issues = listOf(issue("QL-001"), issue("QL-002"))
        val ignored = setOf(issue("QL-001").key())
        assertEquals(listOf("QL-002"), QualityFilter.visible(issues, ignored).map { it.code })
        assertEquals(2, QualityFilter.visible(issues, ignored, showIgnored = true).size)
    }

    @Test
    fun severityFilterLimitsVisible() {
        val issues = listOf(
            issue("QL-001", "warn"),
            issue("QL-002", "error"),
            issue("QL-003", "info")
        )
        assertEquals(listOf("QL-002"), QualityFilter.visible(issues, emptySet(), severity = "error").map { it.code })
    }
}
