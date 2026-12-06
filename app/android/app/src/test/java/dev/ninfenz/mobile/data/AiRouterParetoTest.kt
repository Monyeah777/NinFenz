package dev.ninfenz.mobile.data

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import org.junit.Assert.assertEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** B8 V2：Pareto 画像接入回退顺序（主模型仍由任务路由决定；无画像保持池顺序）。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class AiRouterParetoTest {

    private fun prefs() = ApplicationProvider.getApplicationContext<Context>()
        .getSharedPreferences("nf_ai_pareto_" + System.nanoTime(), Context.MODE_PRIVATE)

    private fun model(
        id: String,
        quality: Double? = null,
        cost: Double? = null,
        latency: Int? = null,
    ) = AiModel(
        id = id, label = "", endpoint = "https://h", model = "model-$id",
        quality = quality, costPer1k = cost, latencyMs = latency,
    )

    private fun ids(r: AiRouter, task: AiTask = AiTask.CHAT) = r.candidates(task).map { it.id }

    @Test
    fun fallbackOrderFollowsQualityThenCostThenLatency() {
        val pool = listOf(
            model("a", quality = 0.7, cost = 5.0, latency = 900),
            model("b", quality = 0.9, cost = 8.0, latency = 1200),
            model("c", quality = 0.9, cost = 8.0, latency = 400),
        )
        val r = AiRouter(pool, mapOf(AiTask.CHAT to "a"), AiBudget(), AiBudgetLedger(prefs()), chat = { _, _ ->
            Result.success("ok")
        })
        assertEquals(listOf("a", "c", "b"), ids(r))
    }

    @Test
    fun noProfilesKeepsPoolOrder() {
        val pool = listOf(model("a"), model("b"), model("c"))
        val r = AiRouter(pool, mapOf(AiTask.CHAT to "a"), AiBudget(), AiBudgetLedger(prefs()), chat = { _, _ ->
            Result.success("ok")
        })
        assertEquals(listOf("a", "b", "c"), ids(r))
    }

    @Test
    fun primaryStaysTaskRoutedEvenIfNotBestQuality() {
        val pool = listOf(
            model("primary", quality = 0.2, cost = 0.1, latency = 100),
            model("better", quality = 0.95, cost = 3.0, latency = 800),
        )
        val r = AiRouter(pool, mapOf(AiTask.CHAT to "primary"), AiBudget(), AiBudgetLedger(prefs()), chat = { _, _ ->
            Result.success("ok")
        })
        assertEquals("主模型仍由任务路由决定", listOf("primary", "better"), ids(r))
    }
}
