package dev.ninfenz.mobile.ui.screens

import android.content.Context
import android.content.SharedPreferences
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextClearance
import androidx.compose.ui.test.performTextInput
import androidx.test.core.app.ApplicationProvider
import dev.ninfenz.mobile.data.AiBudget
import dev.ninfenz.mobile.data.AiBudgetLedger
import dev.ninfenz.mobile.data.AiModel
import dev.ninfenz.mobile.data.AiRouter
import dev.ninfenz.mobile.data.AiStore
import dev.ninfenz.mobile.data.AiTask
import dev.ninfenz.mobile.ui.theme.NfTheme
import java.util.Collections
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** B8 用户可见行为：预算显示、回退提示、超预算暂停（不发请求）、设置页可管理模型/路由/预算。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class AiChatScreenTest {

    @get:Rule
    val compose = createComposeRule()

    private fun prefs(): SharedPreferences {
        val prefs = ApplicationProvider.getApplicationContext<Context>()
            .getSharedPreferences(AiStore.PREFS_NAME, Context.MODE_PRIVATE)
        prefs.edit().clear().commit()
        return prefs
    }

    private fun model(id: String) = AiModel(id = id, label = "", endpoint = "https://h", model = "model-$id")

    private fun router(
        models: List<AiModel>,
        prefs: SharedPreferences,
        calls: MutableList<String>,
        fail: Set<String> = emptySet(),
        reply: String = "hi there",
        budget: AiBudget = AiBudget(dailyTokens = 1_000, perCallTokens = 500)
    ): AiRouter {
        val routes = mapOf(AiTask.CHAT to models.first().id)
        return AiRouter(
            pool = models,
            routes = routes,
            budget = budget,
            ledger = AiBudgetLedger(prefs),
            chat = { model, _ ->
                calls += model.id
                if (model.id in fail) Result.failure(IllegalStateException("down")) else Result.success(reply)
            }
        )
    }

    @Test
    fun sendFallsBackAndShowsNotice() {
        val prefs = prefs()
        AiStore(prefs).saveModels(listOf(model("m1"), model("m2")))
        val calls = Collections.synchronizedList(mutableListOf<String>())
        val r = router(listOf(model("m1"), model("m2")), prefs, calls, fail = setOf("m1"))

        compose.setContent { NfTheme { AiChatScreen(onClose = {}, router = r) } }

        compose.onNodeWithTag("ai_budget_line").assertIsDisplayed()
        compose.onNodeWithTag("ai_input").performTextInput("hello")
        compose.onNodeWithTag("ai_send").performClick()
        compose.waitUntil(5_000) { calls.size == 2 }

        compose.onNodeWithText("hi there").assertIsDisplayed()
        compose.onNodeWithTag("ai_fallback_notice").assertExists()
        assertEquals(listOf("m1", "m2"), calls.toList())
    }

    @Test
    fun pausedBudgetBlocksSendingWithoutCalling() {
        val prefs = prefs()
        val models = listOf(model("m1"))
        AiStore(prefs).saveModels(models)
        AiStore(prefs).saveBudget(AiBudget(dailyTokens = 100, perCallTokens = 100))
        AiBudgetLedger(prefs).add(100)
        val calls = Collections.synchronizedList(mutableListOf<String>())
        val r = router(models, prefs, calls, budget = AiBudget(dailyTokens = 100, perCallTokens = 100))

        compose.setContent { NfTheme { AiChatScreen(onClose = {}, router = r) } }

        compose.onNodeWithTag("ai_paused").assertIsDisplayed()
        compose.onNodeWithTag("ai_input").performTextInput("hello")
        compose.onNodeWithTag("ai_send").assertIsNotEnabled()
        assertEquals(0, calls.size)
    }

    @Test
    fun settingsPanelListsModelsRoutesAndBudget() {
        val prefs = prefs()
        AiStore(prefs).saveModels(listOf(model("m1"), model("m2")))
        val calls = Collections.synchronizedList(mutableListOf<String>())
        val r = router(listOf(model("m1"), model("m2")), prefs, calls)

        compose.setContent { NfTheme { AiChatScreen(onClose = {}, router = r) } }
        compose.onNodeWithTag("ai_settings_toggle").performClick()

        compose.onNodeWithTag("ai_settings_panel").assertExists()
        compose.onNodeWithTag("ai_model_row_m1").assertExists()
        compose.onNodeWithTag("ai_model_row_m2").assertExists()
        compose.onNodeWithTag("ai_route_row_" + AiTask.CHAT.key).assertExists()
        compose.onNodeWithTag("ai_route_row_" + AiTask.PROBE.key).assertExists()
        compose.onNodeWithTag("ai_budget_daily").assertExists()
        compose.onNodeWithTag("ai_budget_per_call").assertExists()
    }

    @Test
    fun addingModelPersistsIntoPool() {
        val prefs = prefs()
        AiStore(prefs).saveModels(listOf(model("m1")))
        val calls = Collections.synchronizedList(mutableListOf<String>())
        val r = router(listOf(model("m1")), prefs, calls)

        compose.setContent { NfTheme { AiChatScreen(onClose = {}, router = r) } }
        compose.onNodeWithTag("ai_settings_toggle").performClick()

        compose.onNodeWithTag("ai_add_endpoint").performScrollTo().performTextInput("https://new")
        compose.onNodeWithTag("ai_add_model").performScrollTo().performTextInput("next-model")
        compose.onNodeWithTag("ai_model_add").performScrollTo().performClick()
        compose.waitForIdle()

        val models = AiStore(prefs).models()
        assertEquals(2, models.size)
        assertEquals("next-model", models[1].model)
    }

    @Test
    fun routeChangePersistsPerTask() {
        val prefs = prefs()
        AiStore(prefs).saveModels(listOf(model("m1"), model("m2")))
        val calls = Collections.synchronizedList(mutableListOf<String>())
        val r = router(listOf(model("m1"), model("m2")), prefs, calls)

        compose.setContent { NfTheme { AiChatScreen(onClose = {}, router = r) } }
        compose.onNodeWithTag("ai_settings_toggle").performClick()
        compose.onNodeWithTag("ai_route_button_" + AiTask.CHAT.key).performScrollTo().performClick()
        compose.onNodeWithTag("ai_route_option_" + AiTask.CHAT.key + "_m2").performClick()
        compose.waitForIdle()

        assertEquals("m2", AiStore(prefs).routes()[AiTask.CHAT])
    }

    @Test
    fun budgetSaveReplacesDailyLimit() {
        val prefs = prefs()
        AiStore(prefs).saveModels(listOf(model("m1")))
        val calls = Collections.synchronizedList(mutableListOf<String>())
        val r = router(listOf(model("m1")), prefs, calls)

        compose.setContent { NfTheme { AiChatScreen(onClose = {}, router = r) } }
        compose.onNodeWithTag("ai_settings_toggle").performClick()
        compose.onNodeWithTag("ai_budget_daily").performScrollTo().performTextClearance()
        compose.onNodeWithTag("ai_budget_daily").performTextInput("1234")
        compose.onNodeWithTag("ai_budget_save").performScrollTo().performClick()
        compose.waitForIdle()

        assertEquals(1234, AiStore(prefs).budget().dailyTokens)
    }
}
