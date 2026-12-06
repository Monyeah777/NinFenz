package dev.ninfenz.mobile.data

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** A10 在线翻译 provider：语言 prompt、围栏清理、失败原因；用假调用不碰网络。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class AiTranslateTest {

    private fun ledger(): AiBudgetLedger {
        val prefs = ApplicationProvider.getApplicationContext<Context>()
            .getSharedPreferences("nf_ai_translate_" + System.nanoTime(), Context.MODE_PRIVATE)
        return AiBudgetLedger(prefs, { 1_700_000_000_000L })
    }

    private fun router(reply: String, ledger: AiBudgetLedger = ledger()): AiRouter {
        val model = AiModel("m1", "", "https://h", "model-1")
        return AiRouter(
            pool = listOf(model),
            routes = mapOf(AiTask.TRANSLATE to "m1"),
            budget = AiBudget(dailyTokens = 10_000, perCallTokens = 5_000),
            ledger = ledger,
            chat = { _, _ -> Result.success(reply) }
        )
    }

    @Test
    fun requestTargetsEnglishOrJapanese() {
        assertTrue(AiTranslate.request("你好", "en").last().content.isNotBlank())
        val en = AiTranslate.request("你好", "en").first().content
        val ja = AiTranslate.request("你好", "ja").first().content
        assertTrue(en.contains("English"))
        assertTrue(ja.contains("Japanese"))
    }

    @Test
    fun requestCarriesTermsAndStyleConstraints() {
        val style = StyleProfile(
            id = "s1", name = "报告风", tone = "dry", person = "third",
            maxSentence = 30, banned = listOf("非常")
        )
        val messages = AiTranslate.request(
            "原文", "en", style = style, terms = listOf("灯", " 灯 ", "钥匙")
        )
        val system = messages.first { it.role == "system" }.content
        assertTrue(system, system.contains("must_use_terms=灯|钥匙"))
        assertTrue(system, system.contains("tone=dry"))
        assertTrue(system, system.contains("person=third"))
        assertTrue(system, system.contains("banned=非常"))
        assertTrue(system, system.contains("verbatim"))
    }

    @Test
    fun requestWithoutStyleOrTermsStaysSimple() {
        val system = AiTranslate.request("原文", "ja").first { it.role == "system" }.content
        assertTrue(system.contains("Japanese"))
        assertTrue("没有约束就不写约束段", !system.contains("must_use_terms"))
    }

    @Test
    fun normalizeStripsFences() {
        assertEquals("hello", AiTranslate.normalize("```\nhello\n```"))
        assertEquals("hello", AiTranslate.normalize("```en\nhello\n```"))
        assertNull(AiTranslate.normalize("   "))
    }

    @Test
    fun translateReturnsTextFromModel() = runBlocking {
        val result = AiTranslate.translate(router("hello there"), "你好", "en")
        assertEquals("hello there", result.text)
        assertNull(result.failure)
    }

    @Test
    fun blankModelReplyFails() = runBlocking {
        val result = AiTranslate.translate(router("   "), "你好", "en")
        assertNull(result.text)
        assertTrue(result.failure!!.contains("空译文"))
    }

    @Test
    fun pausedBudgetFailsClosed() = runBlocking {
        val ledger = ledger()
        ledger.add(10_000)
        val result = AiTranslate.translate(router("x", ledger), "你好", "en")
        assertNull(result.text)
        assertTrue(result.failure!!.contains("预算"))
    }

    @Test
    fun blankSourceFailsWithoutCall() = runBlocking {
        val result = AiTranslate.translate(router("x"), "   ", "en")
        assertNull(result.text)
        assertTrue(result.failure!!.contains("没有可翻译"))
    }
}
