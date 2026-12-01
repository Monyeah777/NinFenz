package dev.ninfenz.mobile.share

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 分享入口的解析（`ShareReceiverActivity` 是对外导出的组件——这里吃到的是**不可信输入**）。
 *
 * 为什么要有这层单测：解析是纯函数，但它的输入来自任意 App 的 Intent。
 * 没有用例的话，"空文本被当成一条内容""未知 action 被瞎猜成 SEND" 这类问题
 * 只会在真机上以"导入了一条空白"的形式出现。
 */
class SharePayloadParserTest {

    private fun parse(
        action: String?,
        mime: String? = "text/plain",
        text: CharSequence? = null,
        uris: List<String> = emptyList(),
        processText: CharSequence? = null
    ) = SharePayloadParser.parse(action, mime, text, uris, processText)

    @Test
    fun sendWithTextOnlyMakesOneItem() {
        val p = parse("android.intent.action.SEND", text = "一段素材")
        assertEquals(SharePayloadParser.KIND_SEND, p.kind)
        assertEquals(1, p.count)
        assertEquals("一段素材", p.items[0].text)
        assertEquals("text/plain", p.items[0].mime)
        assertNull(p.items[0].uri)
        assertTrue(p.hasText)
    }

    @Test
    fun sendWithTextAndStreamMakesTwoItems() {
        val p = parse(
            "android.intent.action.SEND", text = "说明",
            uris = listOf("content://x/1")
        )
        assertEquals(2, p.count)
        assertEquals("content://x/1", p.items[1].uri)
    }

    @Test
    fun sendMultipleKeepsEveryUri() {
        val p = parse(
            "android.intent.action.SEND_MULTIPLE",
            mime = "image/png",
            uris = listOf("content://x/1", "content://x/2", "content://x/3")
        )
        assertEquals(SharePayloadParser.KIND_SEND_MULTIPLE, p.kind)
        assertEquals(3, p.count)
        assertEquals("image/png", p.items[0].mime)
    }

    @Test
    fun blankTextIsNotAnItem() {
        val p = parse("android.intent.action.SEND", text = "   ", uris = listOf("content://x/1"))
        assertEquals("空白文本不该变成一条内容", 1, p.count)
        assertNull(p.items[0].text)
        assertFalse(p.hasText)
    }

    @Test
    fun viewCarriesUriOnly() {
        val p = parse("android.intent.action.VIEW", mime = "application/pdf", uris = listOf("content://d/9"))
        assertEquals(SharePayloadParser.KIND_VIEW, p.kind)
        assertEquals(1, p.count)
        assertEquals("content://d/9", p.items[0].uri)
        assertNull(p.items[0].text)
    }

    @Test
    fun processTextBecomesAnItemAndKeepsRawText() {
        val p = parse("android.intent.action.PROCESS_TEXT", processText = "划词内容")
        assertEquals(SharePayloadParser.KIND_PROCESS_TEXT, p.kind)
        assertEquals(1, p.count)
        assertEquals("划词内容", p.items[0].text)
        assertEquals("划词内容", p.processText)
    }

    @Test
    fun unknownActionIsNotGuessed() {
        val p = parse("android.intent.action.ANSWER", text = "x", uris = listOf("content://x/1"))
        assertEquals("unknown", p.kind)
        assertEquals("未知 action 不该猜成可导入的内容", 0, p.count)
    }

    @Test
    fun summaryNamesTheKindAndTypes() {
        val p = parse("android.intent.action.SEND_MULTIPLE", mime = "image/png", uris = listOf("content://x/1"))
        val line = p.summary()
        assertTrue("摘要应体现入口类型：$line", line.contains("SEND_MULTIPLE"))
        assertTrue("摘要应体现 MIME：$line", line.contains("image/png"))
        assertTrue("摘要应体现条目数：$line", line.contains("条目"))
    }
}
