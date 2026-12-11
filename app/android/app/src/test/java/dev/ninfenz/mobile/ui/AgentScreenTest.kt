package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import dev.ninfenz.mobile.ui.screens.AgentScreen
import dev.ninfenz.mobile.ui.theme.NfTheme
import java.nio.file.Files
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** Agent 工作台：生成计划 → 步骤可见；执行停在审批；拒绝落状态。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class AgentScreenTest {
    @get:Rule
    val compose = createComposeRule()

    private fun dir() = Files.createTempDirectory("nf-agent-screen").toFile()

    @Test
    fun planShowsSteps() {
        compose.setContent { NfTheme { AgentScreen(dir(), onBack = {}) } }
        compose.onNodeWithTag("agent_goal").performTextInput("把这份草稿导出成 docx")
        compose.onNodeWithTag("agent_plan").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("read_draft", substring = true).assertExists()
        compose.onNodeWithText("export", substring = true).assertExists()
        compose.onNodeWithTag("agent_move_down_s1").assertExists()
        compose.onNodeWithTag("agent_cycle_tool_s2").assertExists()
        compose.onNodeWithTag("agent_step_once").assertExists()
        compose.onNodeWithTag("agent_args_s2").assertExists()
        compose.onNodeWithTag("agent_delete_s2").assertExists()
        compose.onNodeWithTag("agent_save_plan").assertExists()
    }

    @Test
    fun unknownGoalShowsClarify() {
        compose.setContent { NfTheme { AgentScreen(dir(), onBack = {}) } }
        compose.onNodeWithTag("agent_goal").performTextInput("随便做点什么")
        compose.onNodeWithTag("agent_plan").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("需要澄清", substring = true).assertExists()
    }

    @Test
    fun runStopsAtApprovalAndDenyIsRecorded() {
        compose.setContent { NfTheme { AgentScreen(dir(), onBack = {}) } }
        compose.onNodeWithTag("agent_goal").performTextInput("把这份草稿导出成 docx")
        compose.onNodeWithTag("agent_plan").performClick()
        compose.waitForIdle()
        // 没有草稿时先跳过 read_draft，让执行走到 export 的审批停等。
        compose.onNodeWithTag("agent_skip_s1").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("agent_run").performClick()
        compose.waitForIdle()
        compose.waitUntil(5_000) {
            compose.onAllNodesWithTag("agent_approval").fetchSemanticsNodes().isNotEmpty()
        }
        compose.onNodeWithText("将导出到本机导出目录").assertExists()
        compose.onNodeWithTag("agent_approve_deny").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("已拒绝", substring = true).assertExists()
    }
}
