package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class QuickTitlesTest {

    @Test
    fun usesFirstHeadingWithoutMarkers() {
        assertEquals("雨夜边境", QuickTitles.suggest("# 雨夜边境\n\n正文"))
        assertEquals("开篇", QuickTitles.suggest("## 开篇\n内容"))
    }

    @Test
    fun stopsAtSentencePunctuation() {
        assertEquals("灯灭之前", QuickTitles.suggest("灯灭之前，别回头。第二句"))
        assertEquals("Hello world", QuickTitles.suggest("Hello world. Another sentence"))
    }

    @Test
    fun truncatesLongLineWithEllipsis() {
        val title = QuickTitles.suggest("这是一个非常非常长的标题".repeat(10), maxLen = 12)
        assertTrue(title.length <= 13)
        assertTrue(title.endsWith("…"))
    }

    @Test
    fun blankTextFallsBack() {
        assertEquals(QuickTitles.FALLBACK, QuickTitles.suggest(""))
        assertEquals(QuickTitles.FALLBACK, QuickTitles.suggest("\n \n"))
        assertEquals(QuickTitles.FALLBACK, QuickTitles.suggest("###"))
    }
}
