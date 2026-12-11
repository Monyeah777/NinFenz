package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** A7 套用整篇：确定性规则（删禁词/统一术语），跳过代码与结构块。 */
class StyleApplierTest {

    private fun block(id: String, type: String, text: String) = JsonObject(
        mapOf(
            "id" to JsonPrimitive(id),
            "type" to JsonPrimitive(type),
            "text" to JsonPrimitive(text)
        )
    )

    private fun profile(
        banned: List<String> = emptyList(),
        glossary: List<Pair<String, List<String>>> = emptyList()
    ) = StyleProfile(id = "s1", name = "风格", banned = banned, glossary = glossary)

    @Test
    fun removesBannedWordsCaseInsensitivelyAndTidiesSpaces() {
        val result = StyleApplier.apply(
            listOf(block("b_01", "paragraph", "Hello BAD world")),
            profile(banned = listOf("bad"))
        )
        assertEquals("Hello world", result.blocks[0].textOrNull("text"))
        assertEquals(1, result.bannedRemoved)
        assertEquals(1, result.changedBlocks)
    }

    @Test
    fun unifiesGlossaryAliases() {
        val result = StyleApplier.apply(
            listOf(block("b_01", "paragraph", "男主和男一号")),
            profile(glossary = listOf("主角" to listOf("男主", "男一号")))
        )
        assertEquals("主角和主角", result.blocks[0].textOrNull("text"))
        assertEquals(2, result.glossaryFixed)
    }

    @Test
    fun skipsCodeTableMathAndImageBlocks() {
        val blocks = listOf(
            block("b_01", "code", "BAD"),
            block("b_02", "table", "| BAD |"),
            block("b_03", "math", "BAD^2"),
            block("b_04", "image", "BAD alt")
        )
        val result = StyleApplier.apply(blocks, profile(banned = listOf("bad")))
        assertFalse(result.changed)
        assertEquals(blocks, result.blocks)
    }

    @Test
    fun appliesToHeadingListAndQuote() {
        val result = StyleApplier.apply(
            listOf(
                block("b_01", "heading", "BAD 标题"),
                block("b_02", "list", "BAD 项"),
                block("b_03", "quote", "BAD 引用")
            ),
            profile(banned = listOf("bad"))
        )
        assertEquals(3, result.bannedRemoved)
        assertTrue(result.blocks.all { !it.textOrNull("text")!!.contains("BAD", ignoreCase = true) })
    }

    @Test
    fun noProfileOrEmptyRulesLeavesBlocksUntouched() {
        val blocks = listOf(block("b_01", "paragraph", "原样"))
        assertFalse(StyleApplier.apply(blocks, null).changed)
        assertFalse(StyleApplier.apply(blocks, profile()).changed)
        assertEquals(blocks, StyleApplier.apply(blocks, null).blocks)
    }

    @Test
    fun countsMultipleOccurrences() {
        val result = StyleApplier.apply(
            listOf(block("b_01", "paragraph", "bad bad BAD")),
            profile(banned = listOf("bad"))
        )
        assertEquals(3, result.bannedRemoved)
        assertEquals("", result.blocks[0].textOrNull("text"))
    }
}
