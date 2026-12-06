package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class QuickBriefTest {
    @Test
    fun parsesTitleGenreLengthAudience() {
        val brief = QuickBrief.parse("标题：《灯灭之后》，写一篇 800 字的科幻小说，给初中生看")
        assertEquals("灯灭之后", brief.title)
        assertEquals("小说", brief.genre)
        assertEquals(800, brief.targetChars)
        assertEquals("初中生看", brief.audience)
        assertTrue(brief.summary().contains("800"))
    }

    @Test
    fun handlesEnglishWordsAndPlainBrief() {
        val brief = QuickBrief.parse("Write a 1200 words report for managers")
        assertEquals(1200, brief.targetChars)
        assertEquals("报告", brief.genre)
        assertEquals("managers", brief.audience)
        assertNull(brief.title)
    }

    @Test
    fun absentFieldsStayNull() {
        val brief = QuickBrief.parse("随便写点什么")
        assertTrue(brief.empty)
        assertEquals("", brief.summary())
    }

    @Test
    fun rejectsUnreasonableLength() {
        assertNull(QuickBrief.parse("写 3 字").targetChars)
        assertNull(QuickBrief.parse("写 999999 字").targetChars)
    }
}
