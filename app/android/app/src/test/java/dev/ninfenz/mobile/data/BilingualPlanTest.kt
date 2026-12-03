package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class BilingualPlanTest {
    private fun block(id: String, type: String, text: String) = JsonObject(
        buildMap {
            put("id", JsonPrimitive(id))
            put("type", JsonPrimitive(type))
            put("text", JsonPrimitive(text))
        }
    )

    private val glossary = listOf("主角" to listOf("男主"), "酒馆" to emptyList<String>())

    @Test
    fun keepsBodyBlocksAndFlagsGlossaryTerms() {
        val rows = BilingualPlan.rows(
            listOf(
                block("b_01", "heading", "第一章"),
                block("b_02", "paragraph", "男主走进酒馆。"),
                block("b_03", "paragraph", "  ")
            ),
            glossary
        )
        assertEquals(1, rows.size)
        val row = rows[0]
        assertEquals("b_02", row.blockId)
        assertEquals("男主走进酒馆。", row.source)
        assertTrue(row.glossaryTerms.contains("主角"))
        assertTrue(row.glossaryTerms.contains("酒馆"))
    }

    @Test
    fun glossaryTermsAbsentLeaveEmptyList() {
        val rows = BilingualPlan.rows(listOf(block("b_01", "paragraph", "普通正文")), glossary)
        assertEquals(1, rows.size)
        assertTrue(rows[0].glossaryTerms.isEmpty())
    }

    @Test
    fun respectsLimit() {
        val blocks = (1..10).map { block("b_%02d".format(it), "paragraph", "正文 $it") }
        assertEquals(3, BilingualPlan.rows(blocks, glossary, limit = 3).size)
    }
}
