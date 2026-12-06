package dev.ninfenz.mobile.data

import android.content.Context
import androidx.test.core.app.ApplicationProvider
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** B8 设置存取：模型池、任务路由、预算；旧单模型配置只读迁移。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
class AiStoreTest {

    private fun prefs() = ApplicationProvider.getApplicationContext<Context>()
        .getSharedPreferences("nf_ai_store_" + System.nanoTime(), Context.MODE_PRIVATE)

    private fun model(id: String, model: String = "model-$id", endpoint: String = "https://h") =
        AiModel(id = id, label = "", endpoint = endpoint, model = model)

    @Test
    fun poolRoundTripsAllFields() {
        val prefs = prefs()
        val store = AiStore(prefs)
        store.saveModels(
            listOf(
                AiModel("m1", "主力", "https://a/v1", "fast", "sk-a", 4),
                AiModel("m2", "", "https://b", "slow", "", 12)
            )
        )
        val loaded = AiStore(prefs).models()
        assertEquals(2, loaded.size)
        assertEquals("主力", loaded[0].label)
        assertEquals("https://a/v1", loaded[0].endpoint)
        assertEquals("fast", loaded[0].model)
        assertEquals("sk-a", loaded[0].apiKey)
        assertEquals(4, loaded[0].temperature)
        assertEquals("slow", loaded[1].displayName)
        assertTrue(loaded[1].isConfigured)
    }

    @Test
    fun profileFieldsSurviveRoundTrip() {
        val prefs = prefs()
        AiStore(prefs).saveModels(
            listOf(AiModel("m1", "", "https://h", "m", quality = 0.9, costPer1k = 2.5, latencyMs = 800))
        )
        val model = AiStore(prefs).models().single()
        assertEquals(0.9, model.quality!!, 0.0001)
        assertEquals(2.5, model.costPer1k!!, 0.0001)
        assertEquals(800, model.latencyMs)
        assertTrue(model.hasProfile)
    }

    @Test
    fun legacySingleConfigIsMigratedReadOnly() {
        val prefs = prefs()
        AiConfigStore(prefs).save(AiConfig(endpoint = "https://legacy", model = "old"))
        val store = AiStore(prefs)

        val models = store.models()
        assertEquals(1, models.size)
        assertEquals("m1", models[0].id)
        assertEquals("https://legacy", models[0].endpoint)
        assertEquals("old", models[0].model)
        // 只读迁移：读一次不得写回池。
        assertNull(prefs.getString("models_json", null))
    }

    @Test
    fun deletingAllModelsDoesNotResurrectLegacyConfig() {
        val prefs = prefs()
        AiConfigStore(prefs).save(AiConfig(endpoint = "https://legacy", model = "old"))
        val store = AiStore(prefs)
        store.saveModels(emptyList())
        assertTrue(AiStore(prefs).models().isEmpty())
    }

    @Test
    fun routesDefaultToFirstConfiguredModel() {
        val prefs = prefs()
        val store = AiStore(prefs)
        store.saveModels(listOf(model("m1", endpoint = "  "), model("m2")))
        val routes = store.routes()
        assertEquals("m2", routes[AiTask.CHAT])
        assertEquals("m2", routes[AiTask.PROBE])
    }

    @Test
    fun explicitRoutePersistsAndStaleRouteFallsBack() {
        val prefs = prefs()
        val store = AiStore(prefs)
        store.saveModels(listOf(model("m1"), model("m2")))
        store.saveRoutes(mapOf(AiTask.CHAT to "m2", AiTask.PROBE to "m2"))
        assertEquals("m2", AiStore(prefs).routes()[AiTask.CHAT])

        store.saveModels(listOf(model("m1")))
        assertEquals("m1", AiStore(prefs).routes()[AiTask.CHAT])
    }

    @Test
    fun budgetDefaultsAndClamps() {
        val prefs = prefs()
        val store = AiStore(prefs)
        assertEquals(AiBudget.DEFAULT, store.budget())
        store.saveBudget(AiBudget(dailyTokens = -5, perCallTokens = 99_999_999))
        assertEquals(0, AiStore(prefs).budget().dailyTokens)
        assertEquals(10_000_000, AiStore(prefs).budget().perCallTokens)
    }

    @Test
    fun resetConfigKeepsBudgetLedger() {
        val prefs = prefs()
        val store = AiStore(prefs)
        store.saveModels(listOf(model("m1")))
        AiBudgetLedger(prefs).add(321)
        store.resetConfig()
        assertTrue(AiStore(prefs).models().isEmpty())
        assertEquals(321, AiBudgetLedger(prefs).used())
    }

    @Test
    fun nextIdSkipsExisting() {
        assertEquals("m3", AiStore.nextId(listOf(model("m1"), model("m2"))))
        assertEquals("m4", AiStore.nextId(listOf(model("m1"), model("m3"))))
    }

    @Test
    fun estimateTokensRoundsUp() {
        assertEquals(0, AiStore.estimateTokens(""))
        assertEquals(1, AiStore.estimateTokens("abc"))
        assertEquals(2, AiStore.estimateTokens("abcde"))
        assertEquals(2, AiStore.estimateTokens("abcdefgh"))
    }
}
