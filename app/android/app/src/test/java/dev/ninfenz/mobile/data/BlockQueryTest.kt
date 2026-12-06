package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

/** A12 V1：结构查询（标题级/块类型/文本交集，解析不了就不猜）。 */
class BlockQueryTest {

    private fun block(id: String, type: String, text: String, level: Int? = null) = buildJsonObject {
        put("id", id); put("type", type); put("text", text)
        if (level != null) put("level", level)
    }

    private fun blocks() = listOf(
        block("b_01", "heading", "开篇", 1),
        block("b_02", "paragraph", "夜里的灯灭了。"),
        block("b_03", "heading", "转折", 2),
        block("b_04", "quote", "她说：别回头。"),
        block("b_05", "list", "一、二、三"),
        block("b_06", "heading", "收束", 2),
    )

    @Test
    fun filtersHeadingLevel() {
        val h2 = BlockQuery.match(blocks(), "h2")
        assertEquals(listOf("b_03", "b_06"), h2.map { it.blockId })
        assertEquals(listOf("b_01"), BlockQuery.match(blocks(), "level:1").map { it.blockId })
    }

    @Test
    fun filtersByTypeAndCombinesWithText() {
        assertEquals(listOf("b_04"), BlockQuery.match(blocks(), "type:quote").map { it.blockId })
        assertEquals(
            listOf("b_02", "b_04"),
            BlockQuery.match(blocks(), "type:paragraph,quote").map { it.blockId }
        )
        assertEquals(listOf("b_02"), BlockQuery.match(blocks(), "type:paragraph text:灯").map { it.blockId })
        assertEquals(listOf("b_03", "b_06"), BlockQuery.match(blocks(), "type:heading h2").map { it.blockId })
    }

    @Test
    fun dslSupportsLevelRangesAndExclusion() {
        assertEquals(listOf("b_03", "b_06"), BlockQuery.match(blocks(), "level>=2").map { it.blockId })
        assertEquals(listOf("b_01"), BlockQuery.match(blocks(), "level<=1").map { it.blockId })
        assertEquals(listOf("b_03", "b_06"), BlockQuery.match(blocks(), "level>1").map { it.blockId })
        assertEquals(
            "排除类型后只留正文段落/引用",
            listOf("b_02", "b_04"),
            BlockQuery.match(blocks(), "-type:heading,list").map { it.blockId }
        )
        assertEquals(
            "not:type: 等价写法",
            listOf("b_02"),
            BlockQuery.match(blocks(), "not:type:heading,quote,list").map { it.blockId }
        )
        assertTrue("区间无交集时不猜", BlockQuery.match(blocks(), "level>=2 level<=1").isEmpty())
    }

    @Test
    fun emptyOrUnknownQueryReturnsNothing() {
        assertTrue(BlockQuery.match(blocks(), "").isEmpty())
        assertTrue(BlockQuery.match(blocks(), "   ").isEmpty())
        assertTrue("未知类型不猜", BlockQuery.match(blocks(), "type:video").isEmpty())
        assertTrue("未知语法不猜", BlockQuery.match(blocks(), "foo:bar").isEmpty())
        assertTrue("越界层级不猜", BlockQuery.match(blocks(), "level:9").isEmpty())
    }

    @Test
    fun hitsCarryTypeAndLevelForUi() {
        val hits = BlockQuery.match(blocks(), "h1")
        assertEquals(1, hits.size)
        assertEquals("heading", hits[0].type)
        assertEquals(1, hits[0].level)
        assertEquals("开篇", hits[0].text)
    }
}
