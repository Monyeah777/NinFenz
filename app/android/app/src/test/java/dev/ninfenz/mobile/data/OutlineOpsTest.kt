package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class OutlineOpsTest {
    private fun item(id: String, title: String, blocks: List<String>, level: Int = 1) =
        OutlineItem(id = id, title = title, level = level, blockIds = blocks)

    private fun sample() = listOf(
        item("o_01", "开篇", listOf("b_01", "b_02")),
        item("o_02", "方法", listOf("b_03")),
        item("o_03", "结论", listOf("b_04"))
    )

    @Test
    fun parseAndSerializeRoundTrip() {
        val draft = buildJsonObject {
            put("outline", buildJsonArray {
                add(buildJsonObject {
                    put("id", "o_01"); put("title", "开篇"); put("level", 1)
                    put("block_ids", buildJsonArray { add(kotlinx.serialization.json.JsonPrimitive("b_01")) })
                })
            })
        }
        val parsed = OutlineOps.parse(draft)
        assertEquals(1, parsed.size)
        assertEquals("开篇", parsed[0].title)
        val json = OutlineOps.toJson(parsed)
        assertEquals("b_01", json[0].jsonObject["block_ids"]!!.jsonArray[0].jsonPrimitive.content)
    }

    @Test
    fun parseSkipsBlankAndDefaults() {
        val draft = buildJsonObject {
            put("outline", buildJsonArray {
                add(buildJsonObject { put("title", "无块章节") })
                add(buildJsonObject { put("title", "  ") })
            })
        }
        val parsed = OutlineOps.parse(draft)
        assertEquals(1, parsed.size)
        assertEquals(1, parsed[0].level)
        assertTrue(parsed[0].blockIds.isEmpty())
    }

    @Test
    fun moveUpDownRespectsBounds() {
        val items = sample()
        assertEquals(listOf("o_02", "o_01", "o_03"), OutlineOps.moveUp(items, 1).map { it.id })
        assertEquals(listOf("o_01", "o_03", "o_02"), OutlineOps.moveDown(items, 1).map { it.id })
        assertEquals(items, OutlineOps.moveUp(items, 0))
        assertEquals(items, OutlineOps.moveDown(items, 2))
    }

    @Test
    fun renameRejectsBlank() {
        val items = sample()
        assertEquals("新标题", OutlineOps.rename(items, 0, "  新标题 ")[0].title)
        assertEquals(items, OutlineOps.rename(items, 0, "   "))
    }

    @Test
    fun mergeConcatenatesBlocksAndKeepsBothTitles() {
        val merged = OutlineOps.mergeWithNext(sample(), 0)
        assertEquals(2, merged.size)
        assertEquals(listOf("b_01", "b_02", "b_03"), merged[0].blockIds)
        assertTrue(merged[0].title.contains("开篇"))
        assertTrue(merged[0].title.contains("方法"))
    }

    @Test
    fun splitNeedsTwoBlocks() {
        val split = OutlineOps.split(sample(), 0)
        assertEquals("3 章拆一章 → 4 章", 4, split.size)
        assertEquals(listOf("b_01"), split[0].blockIds)
        assertEquals(listOf("b_02"), split[1].blockIds)
        assertEquals("单块章节不能拆", sample(), OutlineOps.split(sample(), 1))
    }

    @Test
    fun removeKeepsAtLeastOneItem() {
        val one = listOf(item("o_01", "唯一", listOf("b_01")))
        assertEquals(one, OutlineOps.remove(one, 0))
        assertEquals(2, OutlineOps.remove(sample(), 0).size)
    }

    @Test
    fun sameComparesOrderAndBlocks() {
        assertTrue(OutlineOps.same(sample(), sample()))
        assertFalse(OutlineOps.same(sample(), OutlineOps.moveUp(sample(), 1)))
    }

    @Test
    fun movingTenChaptersKeepsEverySection() {
        var items = (1..10).map { OutlineItem("o_$it", "第${it}章", 1) }
        for (i in 9 downTo 1) { items = OutlineOps.moveUp(items, i) }
        assertEquals(10, items.size)
        assertEquals("第10章", items.first().title)
        assertEquals("第9章", items.last().title)
        assertEquals((1..9).map { "第${it}章" }, items.drop(1).map { it.title })
    }
}
