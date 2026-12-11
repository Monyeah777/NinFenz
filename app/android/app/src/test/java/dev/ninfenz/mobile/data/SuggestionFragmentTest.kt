package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SuggestionFragmentTest {
    private fun draft() = buildJsonObject {
        put("schema", "nf-draft/1"); put("id", "d_01"); put("title", "t"); put("lang", "zh")
        put("blocks", JsonArray(listOf(block())))
        put("digest", "0".repeat(64))
    }

    private fun block() = buildJsonObject {
        put("id", "b_01"); put("type", "paragraph")
        put("text", "开篇。第二句很长，需要摘。第三句也长。收尾。")
    }

    private fun ready(outcome: SuggestOutcome): SuggestionDraft =
        (outcome as? SuggestOutcome.Ready)?.suggestion
            ?: error("expected Ready, was $outcome")

    @Test
    fun selectionModeKeepsFragmentAndOnlyTouchesSlice() {
        val full = (block()["text"] as JsonPrimitive).content
        val selection = TextSelection.locate(full, "第二句很长，需要摘。第三句也长。")!!
        val suggestion = ready(
            RuleSuggestionProvider.suggest(draft(), block(), SuggestAction.SUMMARIZE, null, selection)
        )
        assertTrue("选区模式必须带 fragment", suggestion.fragment != null)
        assertEquals(selection, suggestion.selection)
        // after 是回填整块：选区外字节原样保留
        assertTrue(suggestion.after.startsWith("开篇。"))
        assertTrue(suggestion.after.endsWith("收尾。"))
        assertEquals(selection.replaceIn(full, suggestion.fragment!!), suggestion.after)
        assertTrue(suggestion.rationale.contains("仅选区"))
    }

    @Test
    fun wholeBlockModeHasNoFragment() {
        val suggestion = ready(
            RuleSuggestionProvider.suggest(draft(), block(), SuggestAction.SUMMARIZE, null, null)
        )
        assertNull(suggestion.fragment)
        assertNull(suggestion.selection)
    }
}
