package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** B5 CSV/多文件输入：引号/转义/换行、列选择、坏引号拒绝、文件名去扩展名。 */
class CsvInputTest {

    @Test
    fun parsesPlainRowsAndCrlf() {
        val rows = CsvInput.parse("a,b\r\nc,d\r\n")!!
        assertEquals(listOf(listOf("a", "b"), listOf("c", "d")), rows)
    }

    @Test
    fun parsesQuotedCommaAndEscapedQuote() {
        val rows = CsvInput.parse("\"a,b\",\"say \"\"hi\"\"\"")!!
        assertEquals(listOf(listOf("a,b", "say \"hi\"")), rows)
    }

    @Test
    fun parsesNewlineInsideQuotes() {
        val rows = CsvInput.parse("\"line1\nline2\",x")!!
        assertEquals(listOf(listOf("line1\nline2", "x")), rows)
    }

    @Test
    fun rejectsUnbalancedQuote() {
        assertNull(CsvInput.parse("\"oops"))
    }

    @Test
    fun labelsPicksColumnAndSkipsHeader() {
        val text = "title,desc\n一,说明\n二,说明2\n"
        assertEquals(listOf("一", "二"), CsvInput.labels(text, column = 0, hasHeader = true))
        assertEquals(listOf("title", "一", "二"), CsvInput.labels(text, column = 0))
    }

    @Test
    fun labelsDropsBlanksAndDuplicates() {
        val labels = CsvInput.labels("a\n\n a \nb\n")!!
        assertEquals(listOf("a", "b"), labels)
    }

    @Test
    fun fileLabelsStripExtensionAndDedupe() {
        assertEquals(
            listOf("第一章", "第二章"),
            CsvInput.fileLabels(listOf("/tmp/第一章.md", "C:\\docs\\第二章.txt", "第一章.md"))
        )
    }
}
