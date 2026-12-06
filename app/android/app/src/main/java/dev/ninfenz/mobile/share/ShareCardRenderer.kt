package dev.ninfenz.mobile.share

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.Typeface
import android.text.Layout
import android.text.StaticLayout
import android.text.TextPaint
import dev.ninfenz.mobile.data.ShareCard
import java.io.File
import java.io.FileOutputStream

/**
 * C6 分享图片卡片：白底卡片 + 左侧色条 + 标题/摘要/页脚，输出 PNG 到 cache/shared/。
 * 只画文字，不嵌正文图片；高度按实际排版计算，给 Robolectric 的 0 测量留兜底。
 */
object ShareCardRenderer {
    const val WIDTH = 1080

    private const val PADDING = 64f
    private const val ACCENT = 0xFF3A6DF0.toInt()
    private const val TEXT = 0xFF1A1A1A.toInt()
    private const val MUTED = 0xFF6B6B6B.toInt()

    fun render(context: Context, card: ShareCard, watermark: String? = null): File {
        val textWidth = (WIDTH - PADDING * 2).toInt()
        val titlePaint = TextPaint(Paint.ANTI_ALIAS_FLAG).apply {
            color = TEXT
            textSize = 56f
            typeface = Typeface.DEFAULT_BOLD
        }
        val bodyPaint = TextPaint(Paint.ANTI_ALIAS_FLAG).apply {
            color = TEXT
            textSize = 36f
        }
        val footerPaint = TextPaint(Paint.ANTI_ALIAS_FLAG).apply {
            color = MUTED
            textSize = 28f
        }
        val title = layout(card.title, titlePaint, textWidth)
        val body = layout(card.excerpt, bodyPaint, textWidth)
        val footer = layout(card.footer, footerPaint, textWidth)

        val titleHeight = atLeast(title.height.toFloat(), titlePaint.textSize * 1.4f)
        val bodyHeight = atLeast(body.height.toFloat(), bodyPaint.textSize * 1.4f)
        val footerHeight = atLeast(footer.height.toFloat(), footerPaint.textSize * 1.4f)
        val height = (PADDING * 2 + titleHeight + 32 + bodyHeight + 48 + footerHeight).toInt()

        val bitmap = Bitmap.createBitmap(WIDTH, height, Bitmap.Config.ARGB_8888)
        val canvas = Canvas(bitmap)
        canvas.drawColor(Color.WHITE)
        canvas.drawRect(0f, 0f, 16f, height.toFloat(), Paint().apply { color = ACCENT })

        var y = PADDING
        canvas.save(); canvas.translate(PADDING, y); title.draw(canvas); canvas.restore()
        y += titleHeight + 32
        canvas.save(); canvas.translate(PADDING, y); body.draw(canvas); canvas.restore()
        y += bodyHeight + 48
        canvas.save(); canvas.translate(PADDING, y); footer.draw(canvas); canvas.restore()

        // C6 V2 水印：右下角半透明署名（可选；不遮挡正文，不写死作者）。
        val mark = watermark?.trim().orEmpty()
        if (mark.isNotEmpty()) {
            val paint = TextPaint(Paint.ANTI_ALIAS_FLAG).apply {
                color = MUTED
                alpha = 90
                textSize = 26f
            }
            val markLayout = layout(mark.take(40), paint, textWidth)
            canvas.save()
            canvas.translate(WIDTH - PADDING - textWidth, height - PADDING - markLayout.height)
            markLayout.draw(canvas)
            canvas.restore()
        }

        val name = "card-" + Integer.toHexString(card.hashCode()) + ".png"
        val file = File(ShareExporter.sharedDir(context), name)
        FileOutputStream(file).use { out -> bitmap.compress(Bitmap.CompressFormat.PNG, 100, out) }
        bitmap.recycle()
        return file
    }

    private fun atLeast(value: Float, floor: Float): Float = if (value <= 1f) floor else value

    private fun layout(text: String, paint: TextPaint, width: Int): StaticLayout =
        StaticLayout.Builder
            .obtain(text, 0, text.length, paint, width)
            .setAlignment(Layout.Alignment.ALIGN_NORMAL)
            .setLineSpacing(0f, 1.2f)
            .build()
}
