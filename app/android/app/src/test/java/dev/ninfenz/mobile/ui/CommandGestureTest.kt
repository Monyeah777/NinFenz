package dev.ninfenz.mobile.ui

import androidx.compose.material3.Text
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.swipeDown
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** C8 手机手势：顶部下拉打开命令面板；短拖不触发。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class CommandGestureTest {
    @get:Rule
    val compose = createComposeRule()

    private fun render(onOpen: () -> Unit) {
        compose.setContent {
            NfTheme {
                NfCommandGestureBox(onOpen = onOpen) { Text("内容") }
            }
        }
    }

    @Test
    fun pullDownFromTopOpensPalette() {
        var opened = 0
        render { opened++ }
        compose.onNodeWithTag("command_gesture").performTouchInput {
            swipeDown(startY = 60f, endY = 420f)
        }
        compose.waitForIdle()
        assertEquals(1, opened)
    }

    @Test
    fun smallDragDoesNothing() {
        var opened = 0
        render { opened++ }
        compose.onNodeWithTag("command_gesture").performTouchInput {
            swipeDown(startY = 60f, endY = 150f)
        }
        compose.waitForIdle()
        assertEquals(0, opened)
    }
}
