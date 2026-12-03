package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class ShareCardTest {
    @Test
    fun stripsMarkdownMarkersAndCollapsesWhitespace() {
        val md = "# 标题\n\n- 列表项\n\n> 引用\n\n**加粗**与`代码` 和 [链接](https://x.y)\n\n```\ncode\n```"
        val plain = ShareCardModel.plainText(md)
        assertFalse(plain.contains("#"))
        assertFalse(plain.contains("**"))
        assertFalse(plain.contains("https://x.y"))
        assertTrue(plain.contains("链接"))
        assertFalse(plain.contains("code"))
        assertFalse(plain.contains("\n"))
    }

    @Test
    fun truncatesLongBodyWithEllipsis() {
        val long = "字".repeat(ShareCardModel.MAX_CHARS + 50)
        val card = ShareCardModel.from(long, "标题")
        assertEquals(ShareCardModel.MAX_CHARS + 1, card.excerpt.length)
        assertTrue(card.excerpt.endsWith("…"))
    }

    @Test
    fun blankTitleAndBodyFallBack() {
        val card = ShareCardModel.from("   ", "  ")
        assertEquals("未命名", card.title)
        assertEquals("（空白）", card.excerpt)
        assertEquals("NF · 本地写作", card.footer)
    }

    @Test
    fun keepsShortProseAsIs() {
        val card = ShareCardModel.from("一句话正文。", "小标题")
        assertEquals("一句话正文。", card.excerpt)
        assertEquals("小标题", card.title)
    }
}
