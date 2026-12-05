package dev.ninfenz.mobile.data

import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** A7 写作提示：禁词 + 术语别名，跳过代码/表格/公式/图表。 */
class StyleHintsTest {
    private val style = StyleProfile(
        id = "s1",
        name = "风格",
        banned = listOf("嗯"),
        glossary = listOf("主角" to listOf("男主", "主人公"))
    )

    @Test
    fun reportsBannedAndGlossaryAliases() {
        val hints = StyleHints.forBlock("paragraph", "嗯，男主走过来。", style)
        assertEquals(2, hints.size)
        assertEquals("嗯", hints[0].term)
        assertEquals("主角", hints[1].canonical)
    }

    @Test
    fun skipsNonProseBlocks() {
        listOf("code", "table", "math", "diagram").forEach { type ->
            assertTrue(type, StyleHints.forBlock(type, "嗯 男主", style).isEmpty())
        }
    }

    @Test
    fun noProfileOrBlankTextYieldsNothing() {
        assertTrue(StyleHints.forBlock("paragraph", "嗯", null).isEmpty())
        assertTrue(StyleHints.forBlock("paragraph", " ", style).isEmpty())
    }
}
