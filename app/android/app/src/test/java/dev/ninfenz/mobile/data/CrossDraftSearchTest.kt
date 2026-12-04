package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class CrossDraftSearchTest {
    private fun block(id: String, text: String) = JsonObject(
        mapOf("id" to JsonPrimitive(id), "type" to JsonPrimitive("paragraph"), "text" to JsonPrimitive(text))
    )

    private val docs = listOf(
        CrossDraftDoc("d_01", "甲稿", listOf(block("b_01", "cat 和 CAT"), block("b_02", "无关"))),
        CrossDraftDoc("d_02", "乙稿", listOf(block("b_09", "concat")))
    )

    @Test
    fun findsAcrossDraftsAndCountsPerBlock() {
        val result = CrossDraftSearch.search(docs, "cat")
        assertEquals(2, result.hits.size)
        assertEquals(2, result.draftCount)
        assertEquals("d_01", result.hits[0].draftId)
        assertEquals(2, result.hits[0].count)
        assertTrue(result.hits[0].snippet.contains("cat", ignoreCase = true))
        assertEquals(3, result.totalHits)
        assertFalse(result.truncated)
    }

    @Test
    fun wholeWordAndCaseOptionsApply() {
        val whole = CrossDraftSearch.search(docs, "cat", wholeWord = true)
        assertEquals(1, whole.hits.size)
        assertEquals("d_01", whole.hits[0].draftId)
        val caseSensitive = CrossDraftSearch.search(docs, "CAT", ignoreCase = false)
        assertEquals(1, caseSensitive.hits.size)
        assertEquals(1, caseSensitive.hits[0].count)
    }

    @Test
    fun limitTruncatesButTotalStaysTruthful() {
        val result = CrossDraftSearch.search(docs, "cat", limit = 1)
        assertEquals(1, result.hits.size)
        assertEquals(3, result.totalHits)
        assertTrue(result.truncated)
        assertEquals(1, result.draftCount)
    }

    @Test
    fun blankQueryYieldsEmpty() {
        val result = CrossDraftSearch.search(docs, "")
        assertTrue(result.empty)
        assertEquals(0, result.totalHits)
    }
}
