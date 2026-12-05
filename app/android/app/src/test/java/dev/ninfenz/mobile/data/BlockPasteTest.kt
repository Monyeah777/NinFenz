package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** A4 粘贴拆分：标题/引用/列表/代码/多段。 */
class BlockPasteTest {

    @Test
    fun splitsParagraphsByBlankLine() {
        val blocks = BlockPaste.split("第一段\n\n第二段")
        assertEquals(2, blocks.size)
        assertEquals("paragraph", blocks[0].type)
        assertEquals("第一段", blocks[0].text)
        assertEquals("第二段", blocks[1].text)
    }

    @Test
    fun headingAndQuoteKeepSemantics() {
        val blocks = BlockPaste.split("# 标题\n\n> 引用一\n> 引用二")
        assertEquals("heading", blocks[0].type)
        assertEquals(1, blocks[0].level)
        assertEquals("标题", blocks[0].text)
        assertEquals("quote", blocks[1].type)
        assertEquals("引用一\n引用二", blocks[1].text)
    }

    @Test
    fun listsBecomeOneBlockPerItem() {
        val blocks = BlockPaste.split("- 甲\n- 乙\n1. 丙")
        assertEquals(3, blocks.size)
        assertTrue(blocks.all { it.type == "list" })
        assertEquals(listOf("甲", "乙", "丙"), blocks.map { it.text })
    }

    @Test
    fun fencedCodeStaysOneBlock() {
        val blocks = BlockPaste.split("```kt\nval a = 1\n```")
        assertEquals(1, blocks.size)
        assertEquals("code", blocks[0].type)
        assertEquals("val a = 1", blocks[0].text)
    }

    @Test
    fun blankInputYieldsNothing() {
        assertTrue(BlockPaste.split("  \n\n ").isEmpty())
    }
}
