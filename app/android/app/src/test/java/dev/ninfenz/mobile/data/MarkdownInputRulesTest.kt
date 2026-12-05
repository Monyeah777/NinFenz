package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** A4 输入规则：行首标记转块；非行首/有内容/非末尾一律不触发。 */
class MarkdownInputRulesTest {

    @Test
    fun headingLevels() {
        assertEquals(1, MarkdownInputRules.apply("# ", 2)!!.headingLevel)
        assertEquals(3, MarkdownInputRules.apply("### ", 4)!!.headingLevel)
        assertEquals("heading", MarkdownInputRules.apply("## ", 3)!!.type)
        assertNull("七级不是标题", MarkdownInputRules.apply("####### ", 8))
    }

    @Test
    fun listQuoteAndCode() {
        assertEquals("list", MarkdownInputRules.apply("- ", 2)!!.type)
        assertEquals("list", MarkdownInputRules.apply("* ", 2)!!.type)
        assertEquals("list", MarkdownInputRules.apply("1. ", 3)!!.type)
        assertEquals("quote", MarkdownInputRules.apply("> ", 2)!!.type)
        assertEquals("code", MarkdownInputRules.apply("```", 3)!!.type)
    }

    @Test
    fun onlyAtLineStartAndEndOfText() {
        assertNull(MarkdownInputRules.apply("a# ", 3))
        assertNull("标记后还有内容", MarkdownInputRules.apply("# hi", 2))
        assertNull("光标不在末尾", MarkdownInputRules.apply("# hi", 1))
        assertNull(MarkdownInputRules.apply("", 0))
    }

    @Test
    fun ruleResultStripsMarker() {
        val result = MarkdownInputRules.apply("# ", 2)!!
        assertEquals("", result.text)
        assertEquals(0, result.cursor)
        assertTrue(result.type.isNotBlank())
    }
}
