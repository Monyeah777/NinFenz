package dev.ninfenz.mobile.data

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** B8 路由：按任务选主模型、失败回退、预算暂停、单次上限；全部用注入的假调用，不碰网络。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class AiRouterTest {

    private fun prefs() = ApplicationProvider.getApplicationContext<Context>()
        .getSharedPreferences("nf_ai_router_" + System.nanoTime(), Context.MODE_PRIVATE)

    private fun model(id: String, endpoint: String = "https://h") =
        AiModel(id = id, label = "", endpoint = endpoint, model = "model-$id")

    private class FakeChat {
        val calls = mutableListOf<String>()
        var fail: Set<String> = emptySet()
        var reply: String = "ok"

        suspend fun call(model: AiModel, messages: List<AiMessage>): Result<String> {
            calls += model.id
            return if (model.id in fail) Result.failure(IllegalStateException("down: " + model.id)) else Result.success(reply)
        }
    }

    private fun router(
        models: List<AiModel>,
        routes: Map<AiTask, String?> = emptyMap(),
        budget: AiBudget = AiBudget(),
        ledger: AiBudgetLedger = AiBudgetLedger(prefs()),
        chat: FakeChat = FakeChat()
    ) = AiRouter(models, routes, budget, ledger, chat::call)

    @Test
    fun routesToPrimaryAndRecordsUsage() = runBlocking {
        val ledger = AiBudgetLedger(prefs())
        val fake = FakeChat()
        fake.reply = "hello!"
        val r = router(listOf(model("m1"), model("m2")), routes = mapOf(AiTask.CHAT to "m2"), ledger = ledger, chat = fake)

        val outcome = r.send(AiTask.CHAT, listOf(AiMessage("user", "hi")))
        assertTrue(outcome is AiChatOutcome.Done)
        val done = outcome as AiChatOutcome.Done
        assertEquals("m2", done.model.id)
        assertEquals(listOf("m2"), fake.calls)
        assertTrue(done.attempts.isEmpty())
        assertEquals(AiStore.estimateTokens("hi") + AiStore.estimateTokens("hello!"), ledger.used())
        assertEquals(1, ledger.calls())
        assertEquals(ledger.used(), done.budgetUsed)
    }

    @Test
    fun fallsBackInPoolOrderAfterFailure() = runBlocking {
        val fake = FakeChat().apply { fail = setOf("m1") }
        val r = router(listOf(model("m1"), model("m2")), chat = fake)

        val outcome = r.send(AiTask.CHAT, listOf(AiMessage("user", "hi")))
        val done = outcome as AiChatOutcome.Done
        assertEquals("m2", done.model.id)
        assertEquals(listOf("m1", "m2"), fake.calls)
        assertEquals(1, done.attempts.size)
        assertEquals("m1", done.attempts[0].modelId)
        assertTrue(done.attempts[0].error.contains("down"))
    }

    @Test
    fun allModelsFailingReturnsFailedWithoutCharging() = runBlocking {
        val ledger = AiBudgetLedger(prefs())
        val fake = FakeChat().apply { fail = setOf("m1", "m2") }
        val r = router(listOf(model("m1"), model("m2")), ledger = ledger, chat = fake)

        val outcome = r.send(AiTask.CHAT, listOf(AiMessage("user", "hi")))
        assertTrue(outcome is AiChatOutcome.Failed)
        assertEquals(2, (outcome as AiChatOutcome.Failed).attempts.size)
        assertEquals(0, ledger.used())
        assertEquals(0, ledger.calls())
    }

    @Test
    fun pausedWhenDailyBudgetAlreadyUsedWithoutCalling() = runBlocking {
        val ledger = AiBudgetLedger(prefs())
        ledger.add(100)
        val fake = FakeChat()
        val r = router(listOf(model("m1")), budget = AiBudget(dailyTokens = 100, perCallTokens = 100), ledger = ledger, chat = fake)

        val outcome = r.send(AiTask.CHAT, listOf(AiMessage("user", "hi")))
        assertTrue(outcome is AiChatOutcome.Paused)
        assertTrue(fake.calls.isEmpty())
    }

    @Test
    fun pausedWhenThisCallWouldOverflowDailyBudget() = runBlocking {
        val ledger = AiBudgetLedger(prefs())
        ledger.add(8)
        val fake = FakeChat()
        val r = router(listOf(model("m1")), budget = AiBudget(dailyTokens = 10, perCallTokens = 10), ledger = ledger, chat = fake)

        // "abcdefghij" = 10 字符 → 3 tokens；8 + 3 > 10。
        val outcome = r.send(AiTask.CHAT, listOf(AiMessage("user", "abcdefghij")))
        assertTrue(outcome is AiChatOutcome.Paused)
        assertTrue(fake.calls.isEmpty())
    }

    @Test
    fun tooLargeWhenPromptExceedsPerCallLimit() = runBlocking {
        val fake = FakeChat()
        val r = router(listOf(model("m1")), budget = AiBudget(dailyTokens = 100, perCallTokens = 2), chat = fake)

        val outcome = r.send(AiTask.CHAT, listOf(AiMessage("user", "abcdefghij")))
        assertTrue(outcome is AiChatOutcome.TooLarge)
        assertTrue(fake.calls.isEmpty())
    }

    @Test
    fun unconfiguredModelsAreSkippedEntirely() = runBlocking {
        val fake = FakeChat()
        val r = router(listOf(model("m1", endpoint = " "), model("m2")), chat = fake)
        val outcome = r.send(AiTask.CHAT, listOf(AiMessage("user", "hi")))
        assertEquals("m2", (outcome as AiChatOutcome.Done).model.id)
        assertEquals(listOf("m2"), fake.calls)
    }

    @Test
    fun probeUsesItsOwnRoute() = runBlocking {
        val fake = FakeChat()
        val r = router(
            listOf(model("m1"), model("m2")),
            routes = mapOf(AiTask.CHAT to "m1", AiTask.PROBE to "m2"),
            chat = fake
        )
        r.send(AiTask.PROBE, listOf(AiMessage("user", "ping")))
        assertEquals(listOf("m2"), fake.calls)
    }

    @Test
    fun noConfiguredModelReportsTask() = runBlocking {
        val r = router(listOf(model("m1", endpoint = "")))
        val outcome = r.send(AiTask.CHAT, listOf(AiMessage("user", "hi")))
        assertEquals(AiTask.CHAT, (outcome as AiChatOutcome.NoModel).task)
    }
}
