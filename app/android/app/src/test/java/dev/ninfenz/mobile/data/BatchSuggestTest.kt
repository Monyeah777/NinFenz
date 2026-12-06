package dev.ninfenz.mobile.data

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** A5 V1：跨块批量生成建议（只生成；失败即停并保留已完成）。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class BatchSuggestTest {

    private fun ledger(): AiBudgetLedger {
        val prefs = ApplicationProvider.getApplicationContext<Context>()
            .getSharedPreferences("nf_ai_batch_" + System.nanoTime(), Context.MODE_PRIVATE)
        return AiBudgetLedger(prefs)
    }

    private fun router(fail: Boolean = false): AiRouter {
        val model = AiModel("m1", "", "https://h", "model-1")
        return AiRouter(
            pool = listOf(model),
            routes = mapOf(AiTask.SUGGEST to "m1"),
            budget = AiBudget(dailyTokens = 10_000, perCallTokens = 5_000),
            ledger = ledger(),
            chat = { _, _ ->
                if (fail) Result.failure(IllegalStateException("down"))
                else Result.success("{\"after\":\"润色后\",\"rationale\":\"r\"}")
            }
        )
    }

    private fun block(id: String, type: String, text: String) = buildJsonObject {
        put("id", id); put("type", type); put("text", text)
    }

    @Test
    fun generatesForProseBlocksOnly() = runBlocking {
        val blocks = listOf(
            block("b_01", "paragraph", "第一段。"),
            block("b_02", "heading", "标题"),
            block("b_03", "list", "列表项"),
            block("b_04", "paragraph", "  "),
        )
        val result = BatchSuggest.run(router(), blocks, SuggestAction.POLISH)
        assertEquals(2, result.done)
        assertTrue(!result.stopped)
        assertNull(result.failure)
        assertEquals(
            listOf("b_01", "b_03"),
            result.suggestions.map { suggestion ->
                val patch = suggestion.json["patch"] as JsonObject
                patch["block_id"]!!.toString().trim('"')
            }
        )
    }

    @Test
    fun failureStopsAndKeepsCompleted() = runBlocking {
        val blocks = listOf(block("b_01", "paragraph", "第一段。"), block("b_02", "paragraph", "第二段。"))
        val result = BatchSuggest.run(router(fail = true), blocks, SuggestAction.POLISH)
        assertEquals(0, result.done)
        assertEquals("b_01", result.failedBlockId)
        assertTrue(result.failure!!.contains("调用失败"))
    }

    @Test
    fun limitCapsGeneratedBlocks() = runBlocking {
        val blocks = (1..5).map { block("b_0" + it, "paragraph", "第" + it + "段。") }
        val result = BatchSuggest.run(router(), blocks, SuggestAction.POLISH, limit = 2)
        assertEquals(2, result.done)
    }
}
