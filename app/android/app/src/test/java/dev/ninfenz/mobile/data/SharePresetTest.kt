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
    fun idRoundTrip() {
        assertEquals(ShareTextPreset.TITLED, ShareTextPreset.fromId("titled"))
        assertEquals(ShareTextPreset.PLAIN, ShareTextPreset.fromId("unknown"))
    }
}
