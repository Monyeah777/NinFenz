package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class QualityCoverageTest {
    private fun block(type: String, text: String) = JsonObject(
        mapOf("id" to JsonPrimitive("b_1"), "type" to JsonPrimitive(type), "text" to JsonPrimitive(text))
    )

    @Test
    fun countsHeadingsWithFollowingBody() {
        val coverage = QualityCoverageCalculator.fromBlocks(
            listOf(
                block("heading", "第一章"),
                block("paragraph", "正文"),
                block("heading", "第二章"),
                block("heading", "第三章"),
                block("paragraph", "正文")
            )
        )
        assertEquals(3, coverage.headings)
        assertEquals(2, coverage.covered)
        assertEquals(listOf("第二章"), coverage.missing)
        assertEquals(66, coverage.percent)
    }

    @Test
    fun emptyDraftIsFullyCovered() {
        val coverage = QualityCoverageCalculator.fromBlocks(emptyList())
        assertEquals(0, coverage.headings)
        assertEquals(100, coverage.percent)
        assertTrue(coverage.missing.isEmpty())
    }
}
