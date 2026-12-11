package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performKeyInput
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.test.pressKey
import androidx.compose.ui.input.key.Key
import dev.ninfenz.mobile.model.CommandPalette
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@OptIn(ExperimentalTestApi::class)
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class CommandPaletteDialogTest {
    @get:Rule
    val compose = createComposeRule()

    private val items = listOf(
        CommandPalette.Item("import", "导入"),
        CommandPalette.Item("search", "搜索"),
        CommandPalette.Item("settings", "设置")
    )

    private fun render(onRun: (String) -> Unit) {
        compose.setContent {
            NfTheme {
                CommandPalettePanel(items = items, onDismiss = {}, onRun = onRun)
            }
        }
        compose.waitForIdle()
    }

    @Test
    fun clickingRunsCommand() {
        var ran: String? = null
        render { ran = it }
        compose.onNodeWithText("搜索").performClick()
        assertEquals("search", ran)
    }

    @Test
    fun typingFiltersItems() {
        render {}
        compose.onNodeWithTag("command_query").performTextInput("搜索")
        compose.waitForIdle()
        compose.onNodeWithTag("command_item_search").assertExists()
        compose.onNodeWithTag("command_item_settings").assertDoesNotExist()
    }

    @Test
    fun naturalLanguagePhraseRunsCommand() {
        var ran: String? = null
        render { ran = it }
        val query = compose.onNodeWithTag("command_query")
        query.performTextInput("打开设置")
        compose.waitForIdle()
        compose.onNodeWithTag("command_nl_hint", useUnmergedTree = true).assertIsDisplayed()
        query.performKeyInput { pressKey(Key.Enter) }
        assertEquals("settings", ran)
    }

    @Test
    fun arrowKeysAndEnterRunSelectedCommand() {
        var ran: String? = null
        render { ran = it }
        val query = compose.onNodeWithTag("command_query")
        query.performClick()
        query.performKeyInput { pressKey(Key.DirectionDown) }
        query.performKeyInput { pressKey(Key.DirectionDown) }
        query.performKeyInput { pressKey(Key.Enter) }
        assertEquals("settings", ran)
    }
}
