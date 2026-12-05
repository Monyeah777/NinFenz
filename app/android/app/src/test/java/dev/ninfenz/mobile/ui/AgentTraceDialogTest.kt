package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import dev.ninfenz.mobile.data.AgentEvent
import dev.ninfenz.mobile.data.AgentTrace
import dev.ninfenz.mobile.ui.screens.AgentTraceDialog
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** D1 只读回放：默认不显示步骤，逐步前进显示 allowed/denied。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class AgentTraceDialogTest {
    @get:Rule
    val compose = createComposeRule()

    private val trace = AgentTrace(
        planId = "ap_demo",
        goal = "整理稿子",
        events = listOf(
            AgentEvent("s1", "draft.read", "allowed"),
            AgentEvent("s2", "draft.write", "denied", "NF-AG-006", "超出权限")
        )
    )

    @Test
    fun replayStepsForwardAndShowsDenied() {
        compose.setContent { NfTheme { AgentTraceDialog(traces = listOf(trace), onDismiss = {}) } }
        compose.onNodeWithTag("agent_trace_step_s1").assertDoesNotExist()
        compose.onNodeWithTag("agent_trace_next").performClick()
        compose.onNodeWithTag("agent_trace_step_s1").assertIsDisplayed()
        compose.onNodeWithTag("agent_trace_next").performClick()
        compose.onNodeWithTag("agent_trace_step_s2").assertIsDisplayed()
        compose.onNodeWithTag("agent_trace_count").assertIsDisplayed()
    }

    @Test
    fun emptyTracesShowHint() {
        compose.setContent { NfTheme { AgentTraceDialog(traces = emptyList(), onDismiss = {}) } }
        compose.onNodeWithTag("agent_trace_pick").assertDoesNotExist()
    }
}
