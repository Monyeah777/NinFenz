package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.roundToInt

/** C4 V2：屏幕/打印同源版式模型（页宽/边距/缩放/列宽钳制）。 */
class PrintLayoutTest {
    @Test
    fun contentWidthIsPageMinusMargins() {
        assertEquals(794 - 76 * 2, PrintLayout.A4.contentWidthDp)
        assertEquals(816 - 96 * 2, PrintLayout.LETTER.contentWidthDp)
        assertEquals("版式 id 唯一", 3, PrintLayout.presets().map { it.id }.toSet().size)
        assertEquals(PrintLayout.LETTER, PrintLayout.byId("letter"))
        assertEquals("未知 id 回退 A4", PrintLayout.A4, PrintLayout.byId("nope"))
    }

    @Test
    fun fitZoomNeverEnlargesBeyondOne() {
        assertEquals(1f, ReaderColumn.fitZoom(1200, PrintLayout.A4))
        val phone = ReaderColumn.fitZoom(360, PrintLayout.A4)
        assertTrue("手机必须缩小整页", phone in 0.4f..0.46f)
        // widthDp 的缩放下限是 0.5（再小字就不可读），列宽按钳制后的缩放算。
        assertEquals("列宽 = 内容宽 × 钳制后的缩放", (PrintLayout.A4.contentWidthDp * 0.5f).roundToInt(),
            ReaderColumn.widthDp(1000, PrintLayout.A4, phone))
        assertEquals("列宽不超过屏幕", 360, ReaderColumn.widthDp(360, PrintLayout.A4, 1f))
    }

    @Test
    fun zoomIsClampedForColumnWidth() {
        assertEquals(
            (PrintLayout.A4.contentWidthDp * 0.5f).roundToInt(),
            ReaderColumn.widthDp(2000, PrintLayout.A4, 0.1f)
        )
        assertEquals(PrintLayout.A4.contentWidthDp, ReaderColumn.widthDp(2000, PrintLayout.A4, 3f))
    }
}
