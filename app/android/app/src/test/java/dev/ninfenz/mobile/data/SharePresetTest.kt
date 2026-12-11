package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Test

class SharePresetTest {
    @Test
    fun plainKeepsOnlyBody() {
        assertEquals("正文", SharePreset.render(ShareTextPreset.PLAIN, "标题", " 正文 "))
    }

    @Test
    fun titledPrefixesHeading() {
        assertEquals("# 标题\n\n正文", SharePreset.render(ShareTextPreset.TITLED, "标题", "正文"))
    }

    @Test
    fun blankTitleFallsBackToBodyForTitled() {
        assertEquals("正文", SharePreset.render(ShareTextPreset.TITLED, "  ", "正文"))
    }

    @Test
    fun maxCharsTruncatesBodyOnly() {
        val text = "一二三四五六七八九十"
        assertEquals("一二三…", SharePreset.render(ShareTextPreset.PLAIN, "", text, maxChars = 3))
        assertEquals("# 标题\n\n一二三…", SharePreset.render(ShareTextPreset.TITLED, "标题", text, maxChars = 3))
        assertEquals(text, SharePreset.render(ShareTextPreset.PLAIN, "", text, maxChars = 0))
        assertEquals(text, SharePreset.render(ShareTextPreset.PLAIN, "", text, maxChars = 20))
    }

    @Test
    fun idRoundTrip() {
        assertEquals(ShareTextPreset.TITLED, ShareTextPreset.fromId("titled"))
        assertEquals(ShareTextPreset.PLAIN, ShareTextPreset.fromId("unknown"))
    }
}
