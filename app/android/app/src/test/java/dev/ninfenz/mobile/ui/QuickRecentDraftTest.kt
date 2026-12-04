package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import dev.ninfenz.mobile.data.DraftSummary
import dev.ninfenz.mobile.data.QuickState
import dev.ninfenz.mobile.ui.screens.QuickScreen
import dev.ninfenz.mobile.ui.theme.NfTheme
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class QuickRecentDraftTest {
    @get:Rule
    val compose = createComposeRule()

    @Test
    fun recentDraftOpensEditorTarget() {
        var opened: String? = null
        compose.setContent {
            NfTheme {
                QuickScreen(
                    state = QuickState.Idle,
                    onRun = {},
                    onReset = {},
                    recentDrafts = listOf(DraftSummary("d_01", "上次的草稿", 2, 0L)),
                    onOpenDraft = { opened = it },
                    onBack = {}
                )
            }
        }
        compose.onNodeWithText("最近草稿").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("上次的草稿").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("上次的草稿").performScrollTo().performClick()
        assertEquals("d_01", opened)
    }

    @Test
    fun quickTopLevelHasThreePrimaryActions() {
        var read = 0
        var publish = 0
        compose.setContent {
            NfTheme {
                QuickScreen(
                    state = QuickState.Idle,
                    onRun = {},
                    onReset = {},
                    onRead = { read++ },
                    onPublish = { publish++ },
                    onBack = null
                )
            }
        }
        compose.onNodeWithTag("quick_action_read").performClick()
        compose.onNodeWithTag("quick_action_publish").performClick()
        assertEquals(1, read)
        assertEquals(1, publish)
        compose.onNodeWithText("从素材开始").performScrollTo().assertIsDisplayed()
        compose.onNodeWithText("继续上次").performScrollTo().assertIsDisplayed()
    }
}
