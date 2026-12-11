package dev.ninfenz.mobile.data

import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AssetImageResolverTest {
    private fun store(): AssetStore = AssetStore(Files.createTempDirectory("nf-img").toFile())

    @Test
    fun producesMarkdownThatParsesBackIntoAnImageBlock() {
        val store = store()
        val png = byteArrayOf(0x89.toByte(), 0x50, 0x4E, 0x47, 1, 2, 3)
        val (asset, _) = store.putBytes("首页.png", "image/png", png)
        val (markdown, failed) = AssetImageResolver.embed(store, asset)
        assertNull(failed)
        assertTrue(markdown!!.startsWith("![首页.png](data:image/png;base64,"))
        val block = PdfMarkdown.blocks(markdown!!).first()
        assertNotNull("解析回来必须还是图片块", block.image)
        assertEquals("首页.png", block.text)
    }

    @Test
    fun tooLargeImageIsRejectedWithoutEncoding() {
        val store = store()
        val big = ByteArray(AssetImageResolver.MAX_EMBED_BYTES + 1)
        val (asset, _) = store.putBytes("大图.png", "image/png", big)
        val (markdown, failed) = AssetImageResolver.embed(store, asset)
        assertNull(markdown)
        assertTrue(failed!!.contains("过大"))
    }

    @Test
    fun emptyBytesAreRejected() {
        val store = store()
        val (asset, _) = store.putBytes("空图.png", "image/png", ByteArray(0))
        val (markdown, failed) = AssetImageResolver.embed(store, asset)
        assertNull(markdown)
        assertTrue(failed!!.contains("为空"))
    }

    @Test
    fun exactlyLimitBytesIsAllowed() {
        val store = store()
        val bytes = ByteArray(AssetImageResolver.MAX_EMBED_BYTES)
        val (asset, _) = store.putBytes("临界.png", "image/png", bytes)
        val (markdown, failed) = AssetImageResolver.embed(store, asset)
        assertNull(failed)
        assertTrue(markdown!!.startsWith("![临界.png](data:image/png;base64,"))
    }

    @Test
    fun nonImageAndMissingBytesAreRejected() {
        val store = store()
        val (textAsset, _) = store.putText("文本", "正文")
        assertTrue(AssetImageResolver.embed(store, textAsset).second!!.contains("不是图片"))
        val ghost = Asset("a_missing", "image", "缺图", "0".repeat(64), 1, "image/png")
        assertTrue(AssetImageResolver.embed(store, ghost).second!!.contains("缺失"))
    }
}
