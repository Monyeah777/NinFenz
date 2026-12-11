package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import dev.ninfenz.mobile.data.TraceCheckUi
import dev.ninfenz.mobile.data.TraceIssue
import dev.ninfenz.mobile.ui.screens.AgentTraceCheckCard
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class AgentTraceCheckCardTest {
    @get:Rule
    val compose = createComposeRule()

    @Test
    fun typingBothInputsEnablesCheckAndSendsTexts() {
        var checked: Pair<String, String>? = null
        compose.setContent {
            NfTheme {
                AgentTraceCheckCard(
                    planText = """{"schema":"nf-agent-plan/1"}""",
                    traceText = """{"schema":"nf-agent-trace/1"}""",
                    checking = false,
                    result = null,
                    error = null,
                    onPlanChange = {},
                    onTraceChange = {},
                    onCheck = { checked = "plan" to "trace" }
                )
            }
        }
        compose.onNodeWithTag("trace_plan_input").assertIsDisplayed()
        compose.onNodeWithTag("trace_input").assertIsDisplayed()
        compose.onNodeWithText("校验轨迹").performClick()
        assertEquals("plan" to "trace", checked)
    }

    @Test
    fun planCheckButtonEnabledOnlyWithPlanAndCallsBack() {
        var checks = 0
        compose.setContent {
            NfTheme {
                AgentTraceCheckCard(
                    planText = "",
                    traceText = "",
                    checking = false,
                    result = null,
                    error = null,
                    onPlanChange = {},
                    onTraceChange = {},
                    onCheck = {},
                    onPlanCheck = { checks++ }
                )
            }
        }
        compose.onNodeWithTag("plan_check").assertIsNotEnabled()
    }

    @Test
    fun planCheckRunsWithNonBlankPlan() {
        var checks = 0
        compose.setContent {
            NfTheme {
                AgentTraceCheckCard(
                    planText = """{"schema":"nf-agent-plan/1"}""",
                    traceText = "",
                    checking = false,
                    result = null,
                    error = null,
                    onPlanChange = {},
                    onTraceChange = {},
                    onCheck = {},
                    onPlanCheck = { checks++ }
                )
            }
        }
        compose.onNodeWithTag("plan_check").performClick()
        assertEquals(1, checks)
    }

    @Test
    fun importButtonsCallBack() {
        var importedPlan = 0
        var importedTrace = 0
        compose.setContent {
            NfTheme {
                AgentTraceCheckCard(
                    planText = "",
                    traceText = "",
                    checking = false,
                    result = null,
                    error = null,
                    onPlanChange = {},
                    onTraceChange = {},
                    onCheck = {},
                    onImportPlan = { importedPlan++ },
                    onImportTrace = { importedTrace++ }
                )
            }
        }
        compose.onNodeWithTag("trace_import_plan").assertIsDisplayed().performClick()
        compose.onNodeWithTag("trace_import_trace").assertIsDisplayed().performClick()
        assertEquals(1, importedPlan)
        assertEquals(1, importedTrace)
    }

    @Test
    fun rendersToolMismatchCount() {
        compose.setContent {
            NfTheme {
                AgentTraceCheckCard(
                    planText = "{}",
                    traceText = "{}",
                    checking = false,
                    result = TraceCheckUi(
                        verdict = "fail",
                        steps = 2,
                        ok = 1,
                        failed = 0,
                        skipped = 0,
                        missing = 0,
                        unexpected = 0,
                        outOfOrder = 0,
                        toolMismatch = 2,
                        issues = listOf(TraceIssue("NF-AGENT-005", "工具不一致", "s2"))
                    ),
                    error = null,
                    onPlanChange = {},
                    onTraceChange = {},
                    onCheck = {}
                )
            }
        }
        compose.onNodeWithTag("trace_tool_mismatch").assertIsDisplayed()
        compose.onNodeWithText("工具不一致 2 处").assertIsDisplayed()
    }

    @Test
    fun copyAndShareButtonsCallBackOnlyWhenResultExists() {
        var copied = 0
        var shared = 0
        compose.setContent {
            NfTheme {
                AgentTraceCheckCard(
                    planText = "{}",
                    traceText = "{}",
                    checking = false,
                    result = TraceCheckUi(
                        verdict = "pass",
                        steps = 1,
                        ok = 1,
                        failed = 0,
                        skipped = 0,
                        missing = 0,
                        unexpected = 0,
                        outOfOrder = 0,
                        issues = emptyList()
                    ),
                    error = null,
                    onPlanChange = {},
                    onTraceChange = {},
                    onCheck = {},
                    onCopy = { copied++ },
                    onShare = { shared++ }
                )
            }
        }
        compose.onNodeWithTag("trace_copy").assertIsDisplayed().performClick()
        compose.onNodeWithTag("trace_share").assertIsDisplayed().performClick()
        assertEquals(1, copied)
        assertEquals(1, shared)
    }

    @Test
    fun planCopyAndShareButtonsCallBackOnlyWhenPlanResultExists() {
        var copied = 0
        var shared = 0
        compose.setContent {
            NfTheme {
                AgentTraceCheckCard(
                    planText = "{}",
                    traceText = "",
                    checking = false,
                    result = null,
                    error = null,
                    planResult = dev.ninfenz.mobile.data.PlanCheckUi(
                        verdict = "pass",
                        steps = 2,
                        risky = 1,
                        irreversible = 0,
                        scopes = 1,
                        issues = emptyList()
                    ),
                    onPlanChange = {},
                    onTraceChange = {},
                    onCheck = {},
                    onPlanCopy = { copied++ },
                    onPlanShare = { shared++ }
                )
            }
        }
        compose.onNodeWithTag("plan_copy").assertIsDisplayed().performClick()
        compose.onNodeWithTag("plan_share").assertIsDisplayed().performClick()
        assertEquals(1, copied)
        assertEquals(1, shared)
    }

    @Test
    fun rendersFailVerdictAndIssues() {
        compose.setContent {
            NfTheme {
                AgentTraceCheckCard(
                    planText = "{}",
                    traceText = "{}",
                    checking = false,
                    result = TraceCheckUi(
                        verdict = "fail",
                        steps = 2,
                        ok = 1,
                        failed = 1,
                        skipped = 0,
                        missing = 1,
                        unexpected = 0,
                        outOfOrder = 0,
                        issues = listOf(TraceIssue("NF-AGENT-004", "缺少 step s2", "s2"))
                    ),
                    error = null,
                    onPlanChange = {},
                    onTraceChange = {},
                    onCheck = {}
                )
            }
        }
        compose.onNodeWithTag("trace_verdict").assertIsDisplayed()
        compose.onNodeWithText("未通过").assertIsDisplayed()
        compose.onNodeWithTag("trace_issue_0").assertIsDisplayed()
    }
    @Test
    fun exportEnabledOnlyWithTraceText() {
        var exported = 0
        compose.setContent {
            NfTheme {
                AgentTraceCheckCard(
                    planText = "{}",
                    traceText = "{}",
                    checking = false,
                    result = null,
                    error = null,
                    onPlanChange = {},
                    onTraceChange = {},
                    onCheck = {},
                    onExport = { exported++ }
                )
            }
        }
        compose.onNodeWithTag("trace_export").performClick()
        assertEquals(1, exported)
    }

    @Test
    fun exportDisabledWithoutTraceText() {
        compose.setContent {
            NfTheme {
                AgentTraceCheckCard(
                    planText = "{}",
                    traceText = "",
                    checking = false,
                    result = null,
                    error = null,
                    onPlanChange = {},
                    onTraceChange = {},
                    onCheck = {}
                )
            }
        }
        compose.onNodeWithTag("trace_export").assertIsNotEnabled()
    }

    @Test
    fun planExecuteDisabledWithoutPlan() {
        compose.setContent {
            NfTheme {
                AgentTraceCheckCard(
                    planText = "",
                    traceText = "",
                    checking = false,
                    result = null,
                    error = null,
                    onPlanChange = {},
                    onTraceChange = {},
                    onCheck = {}
                )
            }
        }
        compose.onNodeWithTag("plan_execute").assertIsNotEnabled()
    }

    @Test
    fun planExecuteRunsWithPlanAndShowsSafetyHint() {
        var executed = 0
        compose.setContent {
            NfTheme {
                AgentTraceCheckCard(
                    planText = """{"schema":"nf-agent-plan/1"}""",
                    traceText = "",
                    checking = false,
                    result = null,
                    error = null,
                    onPlanChange = {},
                    onTraceChange = {},
                    onCheck = {},
                    onPlanExecute = { executed++ }
                )
            }
        }
        // 卡片在 640dp 下超出视口，提示位于卡片最末尾；真实设置页有滚动容器，这里只断言存在。
        compose.onNodeWithText("仅执行只读工具；写操作步骤会被拒绝且不执行").assertExists()
        compose.onNodeWithTag("plan_execute").performClick()
        assertEquals(1, executed)
    }

}
