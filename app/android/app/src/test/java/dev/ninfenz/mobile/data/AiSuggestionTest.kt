package dev.ninfenz.mobile.data

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** A5 在线建议：prompt 契约、宽松解析、选区语义、失败原因；全部用假调用，不碰网络。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class AiSuggestionTest {

    private fun ledger(now: () -> Long = { 1_700_000_000_000L }): AiBudgetLedger {
        val prefs = ApplicationProvider.getApplicationContext<Context>()
            .getSharedPreferences("nf_ai_suggest_" + System.nanoTime(), Context.MODE_PRIVATE)
        return AiBudgetLedger(prefs, now)
    }

    private fun router(
        ledger: AiBudgetLedger = ledger(),
        budget: AiBudget = AiBudget(dailyTokens = 10_000, perCallTokens = 5_000),
        reply: String = "{\"after\":\"beta\",\"rationale\":\"r\"}"
    ): AiRouter {
        val model = AiModel("m1", "", "https://h", "model-1")
        return AiRouter(
            pool = listOf(model),
            routes = mapOf(AiTask.SUGGEST to "m1"),
            budget = budget,
            ledger = ledger,
            chat = { _, _ -> Result.success(reply) }
        )
    }

    private fun suggestion(
        router: AiRouter,
        full: String = "alpha",
        selection: TextSelection? = null,
        action: SuggestAction = SuggestAction.POLISH,
        reply: String? = null
    ) = runBlocking {
        AiSuggestion.suggest(
            router = router,
            draftId = "d_1",
            blockId = "b_1",
            blockType = "paragraph",
            level = null,
            action = action,
            full = full,
            selection = selection
        )
    }

    @Test
    fun requestCarriesActionLanguageAndStyle() {
        val messages = AiSuggestion.request(
            SuggestAction.POLISH,
            "正文",
            lang = "ja",
            style = StyleProfile("s1", "风格", tone = "calm", banned = listOf("禁词"))
        )
        val user = messages.last()
        assertEquals("user", user.role)
        assertTrue(user.content.contains("polish"))
        assertTrue(user.content.contains("Language: ja"))
        assertTrue(user.content.contains("tone=calm"))
        assertTrue(user.content.contains("banned=禁词"))
        assertTrue(user.content.contains("正文"))
    }

    @Test
    fun continueActionAsksForAppendedFullText() {
        val user = AiSuggestion.request(SuggestAction.CONTINUE, "灯灭了。")
            .first { it.role == "user" }.content
        assertTrue(user, user.contains("continue the text"))
        assertTrue("续写必须要求回整段（原文+新增）", user.contains("full original text"))
    }

    @Test
    fun parseToleratesFencesAndProse() {
        val parsed = AiSuggestion.parse(
            "好的：\n```json\n{\"after\": \"alpha beta\", \"rationale\": \"合并\"}\n```\n完成"
        )
        assertEquals("alpha beta", parsed?.first)
        assertEquals("合并", parsed?.second)
    }

    @Test
    fun parseRejectsMissingAfter() {
        assertNull(AiSuggestion.parse("{\"rationale\":\"x\"}"))
        assertNull(AiSuggestion.parse("not json"))
    }

    @Test
    fun suggestBuildsSuggestionJsonFromReply() {
        val result = suggestion(router(), full = "alpha")
        val draft = result.suggestion!!
        assertNull(result.failure)
        assertEquals("polish", draft.kind)
        assertEquals("alpha", draft.before)
        assertEquals("beta", draft.after)
        assertEquals("r", draft.rationale)
        assertEquals("m1", draft.json["source"]!!.jsonObject["model"]!!.jsonPrimitive.content)
        assertEquals(60, draft.json["confidence"]!!.jsonPrimitive.content.toInt())
        val block = draft.json["patch"]!!.jsonObject["block"]!!.jsonObject
        assertEquals("beta", block["text"]!!.jsonPrimitive.content)
    }

    @Test
    fun selectionModeReplacesOnlySelection() {
        val result = suggestion(router(), full = "hello world", selection = TextSelection(6, 11))
        val draft = result.suggestion!!
        assertEquals("hello beta", draft.after)
        assertEquals("beta", draft.fragment)
        assertEquals(TextSelection(6, 11), draft.selection)
    }

    @Test
    fun invalidSelectionFailsClosed() {
        val result = suggestion(router(), full = "abc", selection = TextSelection(2, 9))
        assertNull(result.suggestion)
        assertTrue(result.failure!!.contains("选区"))
    }

    @Test
    fun pausedBudgetFailsWithoutCalling() {
        val ledger = ledger()
        ledger.add(10_000)
        var calls = 0
        val router = AiRouter(
            pool = listOf(AiModel("m1", "", "https://h", "model-1")),
            routes = emptyMap(),
            budget = AiBudget(dailyTokens = 10_000, perCallTokens = 5_000),
            ledger = ledger,
            chat = { _, _ -> calls++; Result.success("{\"after\":\"x\"}") }
        )
        val result = suggestion(router)
        assertNull(result.suggestion)
        assertTrue(result.failure!!.contains("预算"))
        assertEquals(0, calls)
    }

    @Test
    fun invalidJsonFailsWithReason() {
        val result = suggestion(router(reply = "抱歉，做不到"))
        assertNull(result.suggestion)
        assertTrue(result.failure!!.contains("格式"))
    }

    @Test
    fun noChangeFailsWithReason() {
        val result = suggestion(router(reply = "{\"after\":\"alpha\"}"), full = "alpha")
        assertNull(result.suggestion)
        assertTrue(result.failure!!.contains("实际改动"))
    }
}
