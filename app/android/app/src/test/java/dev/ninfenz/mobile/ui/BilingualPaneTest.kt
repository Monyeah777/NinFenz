package dev.ninfenz.mobile.ui

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import dev.ninfenz.mobile.data.BilingualRow
import dev.ninfenz.mobile.ui.screens.BilingualPane
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class BilingualPaneTest {
    @get:Rule
    val compose = createComposeRule()

    @Test
    fun typingTargetEnablesAcceptAndReturnsRow() {
        val rows = listOf(BilingualRow("b_01", "男主走进酒馆。", listOf("主角")))
        var targets = emptyMap<String, String>()
        var accepted: BilingualRow? = null
        compose.setContent {
            var values by remember { mutableStateOf(emptyMap<String, String>()) }
            NfTheme {
                BilingualPane(
                    rows = rows,
                    targets = values,
                    lang = "en",
                    onTargetChange = { id, value ->
                        values = values + (id to value)
                        targets = values
                    },
                    onAccept = { accepted = it }
                )
            }
        }
        compose.onNodeWithText("术语：主角").assertIsDisplayed()
        compose.onNodeWithTag("bilingual_target_b_01").performTextInput("The hero enters the tavern.")
        compose.waitForIdle()
        compose.onNodeWithTag("bilingual_accept_b_01").performClick()
        compose.waitForIdle()
        assertEquals("b_01", accepted?.blockId)
        assertEquals("The hero enters the tavern.", targets["b_01"])
    }
}
