package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** B7 长句拆分：标点处优先、无标点硬切、上限内不动、终止符保留。 */
class LongSentenceTest {

    @Test
    fun splitsAtComma() {
        val text = "第一段很长很长，第二段也很长很长。"
        val (out, count) = LongSentence.split(text, 10)
        assertEquals(1, count)
        assertTrue(out.contains("。"))
        assertTrue(out.length >= text.length)
    }

    @Test
    fun keepsShortTextUntouched() {
        val text = "短句。"
        assertEquals(text to 0, LongSentence.split(text, 10))
    }

    @Test
    fun hardCutsWithoutDelimiter() {
        val text = "abcdefghijklmnop。"
        val (out, count) = LongSentence.split(text, 10)
        assertEquals(1, count)
        assertTrue(out.endsWith("。"))
    }

    @Test
    fun splitsMultipleSentences() {
        val text = "甲甲甲甲，乙乙乙乙。丙丙丙丙，丁丁丁丁。"
        val (_, count) = LongSentence.split(text, 4)
        assertTrue(count >= 2)
    }

    @Test
    fun nonPositiveMaxIsNoOp() {
        assertEquals("长句" to 0, LongSentence.split("长句", 0))
    }
}
