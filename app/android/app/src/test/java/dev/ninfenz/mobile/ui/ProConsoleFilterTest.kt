package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import dev.ninfenz.mobile.ui.screens.ProConsoleScreen
import dev.ninfenz.mobile.ui.screens.ProOp
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class ProConsoleFilterTest {
    @get:Rule
    val compose = createComposeRule()

    @Test
    fun filtersAuditPackAndAgentOps() {
        compose.setContent {
            NfTheme {
                ProConsoleScreen(
                    backend = "native",
                    abi = "nf-app-core/1",
                    capabilities = listOf("audit", "pack", "run"),
                    ops = listOf(
                        ProOp("assemble", "run"),
                        ProOp("audit-append", "audit"),
                        ProOp("pack-verify", "pack"),
                        ProOp("agent-plan-check", "project")
                    ),
                    onBack = {}
                )
            }
        }
        fun count(text: String) = compose.onAllNodesWithText(text, substring = true).fetchSemanticsNodes().size

        assertEquals(1, count("assemble"))

        compose.onNodeWithText("审计/证据").performClick()
        assertEquals(1, count("audit-append"))
        assertEquals(0, count("assemble"))

        compose.onNodeWithText("Pack/配方").performClick()
        assertEquals(1, count("pack-verify"))

        compose.onNodeWithText("Agent/轨迹").performClick()
        assertEquals(1, count("agent-plan-check"))
    }
}
