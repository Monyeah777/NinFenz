package dev.ninfenz.mobile.share

import android.graphics.BitmapFactory
import androidx.test.core.app.ApplicationProvider
import dev.ninfenz.mobile.data.ShareCard
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config
import org.robolectric.annotation.GraphicsMode

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class ShareCardRendererTest {
    @Test
    fun rendersPngWithCardWidth() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        val card = ShareCard(
            title = "雨夜手稿",
            excerpt = "暴雨落在城里的屋檐上，主角用一盏灯换来十分钟安全。",
            footer = "NF · 本地写作"
        )
        val file = ShareCardRenderer.render(context, card)
        assertTrue(file.isFile)
        assertTrue(file.name.endsWith(".png"))
        val bytes = file.readBytes()
        // PNG 魔数
        assertEquals(0x89.toByte(), bytes[0])
        assertEquals('P'.code.toByte(), bytes[1])
        val bitmap = BitmapFactory.decodeFile(file.absolutePath)
        assertEquals(ShareCardRenderer.WIDTH, bitmap.width)
        assertTrue("卡片高度应 >= 200px，实际 ${bitmap.height}", bitmap.height >= 200)
        bitmap.recycle()
    }

    @Test
    @GraphicsMode(GraphicsMode.Mode.NATIVE)
    fun watermarkChangesRenderedBytesWithoutBreakingPng() {
        val context = ApplicationProvider.getApplicationContext<android.content.Context>()
        val card = ShareCard(title = "雨夜手稿", excerpt = "暴雨落在屋檐上。", footer = "NF · 本地写作")
        val plain = ShareCardRenderer.render(context, card).readBytes()
        val marked = ShareCardRenderer.render(context, card, "NF · 本地生成").readBytes()
        assertTrue("有/无水印的 PNG 字节必须不同", !plain.contentEquals(marked))
        val bitmap = BitmapFactory.decodeByteArray(marked, 0, marked.size)
        assertEquals(ShareCardRenderer.WIDTH, bitmap.width)
        bitmap.recycle()

        // 空白水印等同没水印（不画空文本）
        val blank = ShareCardRenderer.render(context, card, "   ").readBytes()
        assertTrue("空白水印不应改变画面", blank.contentEquals(plain))
    }
}
