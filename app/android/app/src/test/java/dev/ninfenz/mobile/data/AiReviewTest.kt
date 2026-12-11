package dev.ninfenz.mobile.data

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** B7 V2：LLM 评审只走已配置模型；无模型/失败时给明确原因，不伪造结论。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class AiReviewTest {

    private fun router(reply: Result<String>): AiRouter {
        val ctx = ApplicationProvider.getApplicationContext<Context>()
        val prefs = ctx.getSharedPreferences(AiStore.PREFS_NAME, Context.MODE_PRIVATE)
        prefs.edit().clear().commit()
        val model = AiModel(
            id = "m1", label = "测试模型", endpoint = "http://127.0.0.1:1", model = "test"
        )
        return AiRouter(
            pool = listOf(model),
            routes = mapOf(AiTask.CHAT to "m1"),
            budget = AiBudget(dailyTokens = 10_000, perCallTokens = 4_000),
            ledger = AiBudgetLedger(prefs),
            chat = { _, _ -> reply },
        )
    }

    @Test
    fun returnsReviewTextOnSuccess() = runBlocking {
        val (note, failure) = AiReview.review(router(Result.success("1. 开头太长\n2. 人称混用")), "正文")
        assertNull(failure)
        assertTrue(note!!.contains("人称混用"))
    }

    @Test
    fun surfacesFailureInsteadOfFakeReview() = runBlocking {
        val (note, failure) = AiReview.review(router(Result.failure(IllegalStateException("502"))), "正文")
        assertNull(note)
        assertTrue("失败要带原因：$failure", !failure.isNullOrBlank())
    }

    @Test
    fun blankTextIsRejectedBeforeCallingModel() = runBlocking {
        val (note, failure) = AiReview.review(router(Result.success("x")), "   ")
        assertNull(note)
        assertTrue(!failure.isNullOrBlank())
    }
}
