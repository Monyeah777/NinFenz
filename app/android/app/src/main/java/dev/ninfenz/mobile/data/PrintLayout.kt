package dev.ninfenz.mobile.data

import kotlin.math.min
import kotlin.math.roundToInt

/**
 * C4 V2：屏幕/打印同源排版的共享版式模型。
 *
 * 阅读页与打印预览都从同一份 Markdown + 同一个 [PrintLayout] 取几何（页宽/页边距/字号/行高），
 * 屏幕上「打印版式」把正文列宽钳到页面内容宽度，因此屏幕上看到的折行位置与打印页面同源。
 * 真正的 PDF 分页由平台打印/导出器负责（不在本模型内假装实现）。
 */
data class PrintLayout(
    val id: String,
    /** 页面宽度（dp @96dpi 近似；A4 = 794dp）。 */
    val pageWidthDp: Int,
    /** 左右页边距（dp）。 */
    val marginDp: Int,
    /** 正文字号缩放（相对屏幕默认）。 */
    val fontScale: Float,
    /** 行高倍数。 */
    val lineHeight: Float,
) {
    /** 页面内容宽度 = 页宽 - 左右边距。 */
    val contentWidthDp: Int get() = (pageWidthDp - marginDp * 2).coerceAtLeast(1)

    companion object {
        val A4 = PrintLayout("a4", pageWidthDp = 794, marginDp = 76, fontScale = 1.0f, lineHeight = 1.6f)
        val LETTER = PrintLayout("letter", pageWidthDp = 816, marginDp = 96, fontScale = 1.0f, lineHeight = 1.6f)
        val SCREEN = PrintLayout("screen", pageWidthDp = 360, marginDp = 16, fontScale = 1.0f, lineHeight = 1.7f)

        fun presets(): List<PrintLayout> = listOf(A4, LETTER, SCREEN)

        fun byId(id: String?): PrintLayout = presets().firstOrNull { it.id == id } ?: A4
    }
}

/** 把页面版式投到屏幕：列宽 = min(屏幕宽, 内容宽 × 缩放)；缩放在 0.5–1.0 之间钳制。 */
object ReaderColumn {
    /** 从屏幕宽度算「整页缩放到屏宽」的比例（不超过 1）。 */
    fun fitZoom(screenWidthDp: Int, layout: PrintLayout = PrintLayout.A4): Float =
        min(1f, screenWidthDp.coerceAtLeast(1).toFloat() / layout.pageWidthDp.coerceAtLeast(1))

    fun widthDp(screenWidthDp: Int, layout: PrintLayout, zoom: Float = 1f): Int {
        val safeZoom = zoom.coerceIn(0.5f, 1.0f)
        val scaled = (layout.contentWidthDp * safeZoom).roundToInt()
        return min(screenWidthDp.coerceAtLeast(1), scaled.coerceAtLeast(1))
    }
}
