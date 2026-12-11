package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** D2 高亮：大小写不敏感、多词、重叠合并。 */
class SearchHighlightTest {
    @Test
    fun findsCaseInsensitiveSpans() {
        val spans = SearchHighlight.spans("Alpha beta ALPHA", "alpha")
        assertEquals(2, spans.size)
        assertEquals(0, spans[0].start)
        assertEquals(11, spans[1].start)
    }

    @Test
    fun multipleTermsMergeOverlap() {
        val spans = SearchHighlight.spans("abcdef", "abc cde")
        assertEquals(1, spans.size)
        assertEquals(0, spans[0].start)
        assertEquals(5, spans[0].end)
    }

    @Test
    fun noMatchOrEmptyQueryYieldsNothing() {
        assertTrue(SearchHighlight.spans("abc", "").isEmpty())
        assertTrue(SearchHighlight.spans("abc", "zzz").isEmpty())
    }

    @Test
    fun highlightsCjkSubstring() {
        val spans = SearchHighlight.spans("番茄炒蛋的做法", "炒蛋")
        assertEquals(1, spans.size)
        assertEquals(2, spans[0].start)
    }
}
