package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import dev.ninfenz.mobile.data.AgentTrace
import dev.ninfenz.mobile.ui.screens.AgentPlanDialog
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotNull
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** D1 v1 计划编辑：填目标 → 校验 → 生成 allowed trace。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class AgentPlanDialogTest {
    @get:Rule
    val compose = createComposeRule()

    @Test
    fun savesValidPlanAsTrace() {
        var saved: AgentTrace? = null
        compose.setContent { NfTheme { AgentPlanDialog(onDismiss = {}, onSaved = { saved = it }) } }
        compose.onNodeWithTag("agent_plan_goal").performTextInput("整理结构")
        compose.onNodeWithTag("agent_plan_save").performClick()
        compose.waitForIdle()
        assertNotNull(saved)
        assertEquals(1, saved!!.allowed)
        assertEquals(0, saved!!.denied)
    }
}
