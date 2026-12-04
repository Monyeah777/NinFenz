package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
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
    fun highlightRangesCoverSingleMatch() {
        val ranges = CrossDraftSearch.highlightRanges("abc cat def", "cat")
        assertEquals(listOf(4..6), ranges)
        val text = "abc cat def"
        assertEquals("cat", text.substring(ranges[0].first, ranges[0].last + 1))
    }

    @Test
    fun highlightRangesRespectCaseAndWholeWord() {
        val ins = CrossDraftSearch.highlightRanges("Cat cat CATALOG", "cat", ignoreCase = true, wholeWord = true)
        // 整词只命中前两个独立词，CATALOG 不算
        assertEquals(2, ins.size)
        assertEquals("Cat", "Cat cat CATALOG".substring(ins[0].first, ins[0].last + 1))
        val regex = CrossDraftSearch.highlightRanges("a1 b2 c3", "\\d", regex = true)
        assertEquals(3, regex.size)
    }

    @Test
    fun highlightRangesKeepAdjacentMatchesSeparateAndIgnoreEmptyQuery() {
        // "aaaa" 上找 "aa"：findAll 是非重叠的，得到 [0..1] 与 [2..3]，相邻但不相交，不合并
        assertEquals(listOf(0..1, 2..3), CrossDraftSearch.highlightRanges("aaaa", "aa"))
        assertTrue(CrossDraftSearch.highlightRanges("abc", "").isEmpty())
        assertTrue(CrossDraftSearch.highlightRanges("abc", "zzz").isEmpty())
    }

    private class FakeBridge(private val response: CoreResponse) : CoreBridge {
        override val backendName = "fake"
        override fun abiVersion() = "nf-app-core/1"
        var seen: Pair<String, JsonObject>? = null
        override suspend fun call(op: String, payload: JsonObject): CoreResponse {
            seen = op to payload
            return response
        }
    }

    @Test
    fun viaCoreMapsHitsAndKeepsLocalBlockIds() = runBlocking {
        val bridge = FakeBridge(
            CoreResponse.ok(
                buildJsonObject {
                    put("schema", "nf-search/1")
                    put("query", "cat")
                    put("total", 2)
                    put("truncated", false)
                    put("hits", kotlinx.serialization.json.JsonArray(listOf(
                        buildJsonObject {
                            put("id", "d_01")
                            put("score", 3)
                            put("snippet", "cat 和 CAT")
                        }
                    )))
                }
            )
        )
        val result = CrossDraftSearch.viaCore(bridge, docs, "cat")
        assertEquals("fulltext-search", bridge.seen!!.first)
        assertEquals(SearchSource.CORE, result.source)
        assertEquals(1, result.hits.size)
        assertEquals("d_01", result.hits[0].draftId)
        assertEquals("b_01", result.hits[0].blockId)
        assertEquals(2, result.totalHits)
    }

    @Test
    fun viaCoreFallsBackWhenCoreFails() = runBlocking {
        val bridge = FakeBridge(CoreResponse.failure("NF-E-003", "op 不存在", "升级"))
        val result = CrossDraftSearch.viaCore(bridge, docs, "cat")
        assertEquals(SearchSource.OFFLINE, result.source)
        assertEquals(2, result.hits.size)
        assertEquals(3, result.totalHits)
    }

    @Test
    fun regexQuerySkipsCoreAndStaysOffline() = runBlocking {
        val bridge = FakeBridge(CoreResponse.ok(buildJsonObject { put("schema", "nf-search/1") }))
        val result = CrossDraftSearch.viaCore(bridge, docs, "c.t", regex = true)
        assertEquals(SearchSource.OFFLINE, result.source)
        assertEquals(2, result.hits.size)
        assertEquals(null, bridge.seen)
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
