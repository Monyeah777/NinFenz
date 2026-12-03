package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

class CapturedSelectionTest {
    @Test
    fun capturesSliceAndLength() {
        val captured = CapturedSelection.of("b_01", "开篇。第二句。", 3, 7)!!
        assertEquals("b_01", captured.blockId)
        assertEquals("第二句。", captured.text)
        assertEquals(4, captured.length)
    }

    @Test
    fun collapsedOrInvalidRangeIsNull() {
        assertNull("光标不算选区", CapturedSelection.of("b_01", "正文", 2, 2))
        assertNull(CapturedSelection.of("b_01", "正文", 3, 1))
        assertNull(CapturedSelection.of("b_01", "正文", 0, 9))
        assertNull(CapturedSelection.of("", "正文", 0, 1))
    }

    @Test
    fun blankSliceIsNull() {
        assertNull(CapturedSelection.of("b_01", "a   b", 1, 4))
    }
}
