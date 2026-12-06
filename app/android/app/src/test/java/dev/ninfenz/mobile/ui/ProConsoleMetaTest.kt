package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import dev.ninfenz.mobile.data.MetaSummary
import dev.ninfenz.mobile.ui.screens.ProConsoleScreen
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class ProConsoleMetaTest {
    @get:Rule
    val compose = createComposeRule()

    @Test
    fun metaTabListsInstalledObjects() {
        compose.setContent {
            NfTheme {
                ProConsoleScreen(
                    backend = "native",
                    abi = "nf-app-core/1",
                    capabilities = listOf("run"),
                    ops = emptyList(),
                    metaObjects = listOf(
                        MetaSummary("tool", "tool-canon", "1.0.0", "规范输出", true)
                    ),
                    onBack = {}
                )
            }
        }
        compose.onNodeWithText("Meta").performClick()
        compose.onNodeWithTag("meta_item_tool_tool-canon_1.0.0").assertExists()
    }
}
