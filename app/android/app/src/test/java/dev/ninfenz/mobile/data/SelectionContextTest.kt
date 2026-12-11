package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class SelectionContextTest {
    @Test
    fun slicesHalfOpenRange() {
        val sel = TextSelection(2, 5)
        assertEquals("cde", sel.sliceOf("abcdef"))
        assertEquals(3, sel.length)
    }

    @Test
    fun rejectsInvalidRanges() {
        assertNull(TextSelection(-1, 2).sliceOf("abc"))
        assertNull(TextSelection(0, 9).sliceOf("abc"))
        assertNull(TextSelection(2, 2).sliceOf("abc"))
        assertNull(TextSelection(2, 1).sliceOf("abc"))
        assertNull(TextSelection(1, 9).replaceIn("abc", "x"))
        assertEquals("x", TextSelection(0, 3).replaceIn("abc", "x"))
    }

    @Test
    fun replacesOnlySelection() {
        val sel = TextSelection(2, 5)
        assertEquals("abXYZf", sel.replaceIn("abcdef", "XYZ"))
    }

    @Test
    fun locatesFirstOccurrenceOnly() {
        val found = TextSelection.locate("酒馆里，酒馆外", "酒馆")
        assertEquals(TextSelection(0, 2), found)
        assertNull(TextSelection.locate("正文", "   "))
        assertNull(TextSelection.locate("正文", "不存在"))
    }
}
