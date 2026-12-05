package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class OutlineCoverageTest {
    private fun block(id: String, type: String, text: String, level: Int? = null) = JsonObject(
        buildMap {
            put("id", JsonPrimitive(id))
            put("type", JsonPrimitive(type))
            put("text", JsonPrimitive(text))
            if (level != null) put("level", JsonPrimitive(level))
        }
    )

    @Test
    fun countsSectionsWithBodyByBlockIds() {
        val items = listOf(
            OutlineItem("o_1", "一", 1, listOf("b_01", "b_02")),
            OutlineItem("o_2", "二", 1, listOf("b_03")),
            OutlineItem("o_3", "三", 1, emptyList())
        )
        val blocks = listOf(
            block("b_01", "heading", "一", 1),
            block("b_02", "paragraph", "有正文"),
            block("b_03", "paragraph", "   ")
        )
        val coverage = OutlineCoverageCalculator.compute(items, blocks)
        assertEquals(3, coverage.total)
        assertEquals(1, coverage.written)
        assertEquals(33, coverage.percent)
        assertEquals(listOf(true, false, false), coverage.writtenFlags)
        assertFalse(coverage.complete)
    }

    @Test
    fun fallsBackToTitleMatchingWhenBlockIdsMissing() {
        val items = listOf(
            OutlineItem("o_1", "开篇", 1),
            OutlineItem("o_2", "收束", 1)
        )
        val blocks = listOf(
            block("b_01", "heading", "开篇", 1),
            block("b_02", "paragraph", "正文"),
            block("b_03", "heading", "收束", 1)
        )
        val coverage = OutlineCoverageCalculator.compute(items, blocks)
        assertEquals(2, coverage.total)
        assertEquals(1, coverage.written)
        assertEquals(listOf(true, false), coverage.writtenFlags)
    }

    @Test
    fun emptyOutlineIsZeroAndNotComplete() {
        val coverage = OutlineCoverageCalculator.compute(emptyList(), emptyList())
        assertEquals(0, coverage.total)
        assertEquals(0, coverage.percent)
        assertFalse(coverage.complete)
        assertTrue(coverage.writtenFlags.isEmpty())
    }

    @Test
    fun allWrittenIsComplete() {
        val items = listOf(OutlineItem("o_1", "一", 1, listOf("b_02")))
        val coverage = OutlineCoverageCalculator.compute(
            items,
            listOf(block("b_01", "heading", "一", 1), block("b_02", "paragraph", "正文"))
        )
        assertTrue(coverage.complete)
        assertEquals(100, coverage.percent)
    }

    @Test
    fun weightedPercentReflectsBodyLength() {
        val items = listOf(
            OutlineItem("o_1", "一", 1, listOf("b_01", "b_02")),
            OutlineItem("o_2", "二", 1, listOf("b_03")),
            OutlineItem("o_3", "三", 1, listOf("b_04"))
        )
        val blocks = listOf(
            block("b_01", "heading", "一", 1),
            block("b_02", "paragraph", "十个字正文内容在这里"),
            block("b_03", "paragraph", ""),
            block("b_04", "paragraph", " ")
        )
        val coverage = OutlineCoverageCalculator.compute(items, blocks)
        assertEquals(33, coverage.percent)
        assertTrue("weighted=${coverage.weightedPercent}", coverage.weightedPercent > 33)
        assertEquals(3, coverage.weights.size)
    }
}
