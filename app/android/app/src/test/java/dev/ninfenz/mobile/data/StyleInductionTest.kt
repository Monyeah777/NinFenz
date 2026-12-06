package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** A7 V1：从样本归纳文风（只归纳句长上限与人称，不猜语气）。 */
class StyleInductionTest {

    @Test
    fun inducesSentenceCeilingAndPerson() {
        val sample = "他说，灯灭了。她没有回头。风从楼道尽头涌上来。他们在黑暗里等了很久。"
        val profile = StyleInduction.induce(sample, "s_induce", " 归纳风 ")
        assertTrue(profile != null)
        assertEquals("归纳风", profile!!.name)
        assertTrue("句长上限应落在 10..200", profile.maxSentence in 10..200)
        assertEquals("third", profile.person)
        assertTrue("语气不猜", profile.tone.isEmpty())
        assertTrue("禁词不猜", profile.banned.isEmpty())
        assertTrue("术语不猜", profile.glossary.isEmpty())
    }

    @Test
    fun tooShortSampleReturnsNull() {
        assertNull(StyleInduction.induce("只有一句。", "s_short", "太短"))
        assertNull(StyleInduction.induce("", "s_empty", "空"))
    }

    @Test
    fun firstPersonSampleIsInduced() {
        val sample = "我说过不要回头。我听见风。我数到三。"
        assertEquals("first", StyleInduction.induce(sample, "s_first", "第一人称")?.person)
    }
}
