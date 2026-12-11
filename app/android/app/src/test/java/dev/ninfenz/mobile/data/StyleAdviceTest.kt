package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class StyleAdviceTest {
    private val thirdPerson = StyleProfile("s1", "报告", person = "third")
    private val formal = StyleProfile("s2", "公文", tone = "formal")

    @Test
    fun flagsPersonDrift() {
        val advice = StyleAdviceHints.forBlock("paragraph", "我站在门口，看见灯灭了。", thirdPerson)
        assertEquals(1, advice.size)
        assertEquals("person", advice.single().kind)
        assertEquals("third", advice.single().expected)
        assertEquals("first", advice.single().detected)
        assertTrue(StyleAdviceHints.forBlock("paragraph", "他站在门口。", thirdPerson).isEmpty())
    }

    @Test
    fun flagsCasualToneForFormalProfile() {
        val advice = StyleAdviceHints.forBlock("paragraph", "这样就行啦。", formal)
        assertEquals("tone", advice.single().kind)
        assertTrue(StyleAdviceHints.forBlock("paragraph", "这样即可。", formal).isEmpty())
    }

    @Test
    fun skipsNonProseAndMissingProfile() {
        assertTrue(StyleAdviceHints.forBlock("code", "我", thirdPerson).isEmpty())
        assertTrue(StyleAdviceHints.forBlock("paragraph", "我", null).isEmpty())
    }
}
