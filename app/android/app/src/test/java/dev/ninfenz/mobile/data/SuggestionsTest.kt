package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Test

private fun block(id: String, text: String, type: String = "paragraph") = buildJsonObject {
    put("id", id); put("type", type); put("text", text)
}

private val draftJson = buildJsonObject {
    put("schema", "nf-draft/1"); put("id", "d_s"); put("title", "建议"); put("lang", "zh")
    put("blocks", JsonArray(listOf(block("b_01", "第一句。第二句。"), block("b_02", "要赋能客户。"))))
    put("digest", "0".repeat(64))
}

class RuleSuggestionProviderTest {
    @Test
    fun selectionSuggestOnlyRewritesTheSlice() {
        val text = "开篇。第二句很长。需要被摘要。收尾。"
        val sel = TextSelection.locate(text, "第二句很长。需要被摘要。")!!
        val outcome = RuleSuggestionProvider.suggest(
            draftJson, block("b_01", text), SuggestAction.SUMMARIZE, null, sel
        )
        val ready = outcome as SuggestOutcome.Ready
        // 只把选区内的两句摘成首句，选区外的「开篇。」「收尾。」必须原样保留
        assertEquals("开篇。第二句很长。收尾。", ready.suggestion.after)
        assertTrue(ready.suggestion.rationale.startsWith("仅选区"))
    }

    @Test
    fun selectionOutsideBlockIsUnavailable() {
        val outcome = RuleSuggestionProvider.suggest(
            draftJson, block("b_01", "短文本"), SuggestAction.POLISH, null, TextSelection(3, 99)
        )
        assertTrue(outcome is SuggestOutcome.Unavailable)
        assertTrue((outcome as SuggestOutcome.Unavailable).message.contains("选区"))
    }

    @Test
    fun summarizeProducesValidSuggestion() {
        val outcome = RuleSuggestionProvider.suggest(
            draftJson, block("b_01", "第一句。第二句。"), SuggestAction.SUMMARIZE
        )
        val ready = outcome as SuggestOutcome.Ready
        assertEquals("第一句。", ready.suggestion.after)
        val json = ready.suggestion.json
        assertEquals("nf-suggestion/1", json["schema"]!!.jsonPrimitive.content)
        assertEquals("summarize", json["kind"]!!.jsonPrimitive.content)
        assertEquals("replace", json["patch"]!!.jsonObject["op"]!!.jsonPrimitive.content)
        assertEquals("b_01", json["patch"]!!.jsonObject["block"]!!.jsonObject["id"]!!.jsonPrimitive.content)
        assertTrue((json["confidence"]!!.jsonPrimitive.content.toInt()) in 0..100)
        assertTrue(json["id"]!!.jsonPrimitive.content.matches(Regex("^s_[a-z0-9][a-z0-9-]{1,62}$")))
    }

    @Test
    fun polishNormalizesPunctuationAndSpaces() {
        val outcome = RuleSuggestionProvider.suggest(
            draftJson, block("b_01", "甲  乙 ，丙。。"), SuggestAction.POLISH
        )
        assertEquals("甲 乙，丙。", (outcome as SuggestOutcome.Ready).suggestion.after)
    }

    @Test
    fun rewriteDropsBannedAndUnifiesGlossary() {
        val style = StyleProfile(
            id = "st_a", name = "克制",
            banned = listOf("赋能"),
            glossary = listOf("草稿" to listOf("底稿"))
        )
        val outcome = RuleSuggestionProvider.suggest(
            draftJson, block("b_02", "要赋能客户，底稿先放。"), SuggestAction.REWRITE, style
        )
        val after = (outcome as SuggestOutcome.Ready).suggestion.after
        assertTrue(after.contains("草稿"))
        assertTrue(!after.contains("赋能"))
        assertTrue(!after.contains("底稿"))
    }

    @Test
    fun expandAndTranslateAreUnavailable() {
        listOf(SuggestAction.EXPAND, SuggestAction.TRANSLATE, SuggestAction.CONTINUE).forEach { action ->
            val outcome = RuleSuggestionProvider.suggest(draftJson, block("b_01", "正文。"), action)
            assertTrue(outcome is SuggestOutcome.Unavailable)
            assertEquals("NF-AI-005", (outcome as SuggestOutcome.Unavailable).code)
        }
    }

    @Test
    fun blankBlockIsUnavailable() {
        val outcome = RuleSuggestionProvider.suggest(draftJson, block("b_01", "  "), SuggestAction.SUMMARIZE)
        assertTrue(outcome is SuggestOutcome.Unavailable)
    }
}

private class SuggestFakeBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    var lastSuggestion: JsonObject? = null

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        if (op != "suggestion-apply") {
            return CoreResponse.failure("NF-E-003", "unexpected $op", "fix")
        }
        lastSuggestion = payload["suggestion"] as? JsonObject
        val draft = payload["draft"] as JsonObject
        val blocks = draft["blocks"]!!.jsonArray.map { it.jsonObject }.toMutableList()
        val replacement = (lastSuggestion!!["patch"]!!.jsonObject["block"] as JsonObject)
        val id = replacement["id"]!!.jsonPrimitive.content
        val pos = blocks.indexOfFirst { it["id"]!!.jsonPrimitive.content == id }
        blocks[pos] = replacement
        val next = JsonObject(
            draft.toMutableMap().apply {
                this["blocks"] = JsonArray(blocks)
                this["digest"] = JsonPrimitive("9".repeat(64))
            }
        )
        return CoreResponse.ok(next)
    }
}

class DraftEditorSuggestTest {
    @Test
    fun applySuggestionWritesThroughCore() = runBlocking {
        val dir = Files.createTempDirectory("nf-suggest").toFile()
        val bridge = SuggestFakeBridge()
        val store = DraftStore(dir, bridge)
        store.save(draftJson)
        val session = DraftEditorSession(
            store,
            EditorRecoveryStore(dir),
            CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0,
            journalDispatcher = Dispatchers.Unconfined
        )
        assertTrue(session.open("d_s"))
        val outcome = session.suggest("b_01", SuggestAction.SUMMARIZE) as SuggestOutcome.Ready
        assertEquals(null, session.applySuggestion(outcome.suggestion.json))
        assertEquals("第一句。", session.state.value!!.blocks[0]["text"]!!.jsonPrimitive.content)
        assertEquals("9".repeat(64), store.load("d_s")!!["digest"]!!.jsonPrimitive.content)
        assertNotNull(bridge.lastSuggestion)
        assertEquals(EditorSaveState.Saved, session.state.value!!.save)
    }

    @Test
    fun rejectIsClientOnlyNoCoreCall() {
        // 拒绝在 UI 层只清预览；这里验证没有 apply 调用时草稿不变。
        val dir = Files.createTempDirectory("nf-suggest-2").toFile()
        val store = DraftStore(dir, SuggestFakeBridge())
        store.save(draftJson)
        val session = DraftEditorSession(
            store,
            EditorRecoveryStore(dir),
            CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0,
            journalDispatcher = Dispatchers.Unconfined
        )
        assertTrue(session.open("d_s"))
        val outcome = session.suggest("b_01", SuggestAction.SUMMARIZE) as SuggestOutcome.Ready
        assertNotNull(outcome.suggestion)
        assertEquals("第一句。第二句。", session.state.value!!.blocks[0]["text"]!!.jsonPrimitive.content)
    }
}
