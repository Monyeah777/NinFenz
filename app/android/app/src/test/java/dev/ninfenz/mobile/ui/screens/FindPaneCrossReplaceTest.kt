package dev.ninfenz.mobile.ui.screens

import androidx.compose.runtime.mutableStateOf
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import dev.ninfenz.mobile.data.CrossDraftHit
import dev.ninfenz.mobile.data.CrossDraftResult
import dev.ninfenz.mobile.ui.theme.NfTheme
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** A12 全库替换：确认前不调用、取消不发、确认带同一套查找语义参数。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class FindPaneCrossReplaceTest {

    @get:Rule
    val compose = createComposeRule()

    private fun blocks() = listOf(
        buildJsonObject {
            put("id", "b_1")
            put("type", "paragraph")
            put("text", "alpha")
        }
    )

    private fun cross() = CrossDraftResult(
        hits = listOf(CrossDraftHit("d1", "Draft 1", "b_1", "alpha", 2)),
        draftCount = 1,
        totalHits = 2,
        truncated = false
    )

    @Test
    fun confirmFlowCallsReplaceWithSameFlagsAndShowsNotice() {
        var calls = 0
        var captured: List<String>? = null
        val notice = mutableStateOf<String?>(null)
        compose.setContent {
            NfTheme {
                FindPane(
                    blocks = blocks(),
                    onReplaceAll = { _, _, _, _, _ -> 0 },
                    onSetHeadingLevel = { 0 },
                    crossResults = cross(),
                    onSearchAll = { _, _, _, _ -> },
                    crossReplaceNotice = notice.value,
                    onReplaceAllDrafts = { query, replacement, _, _, _ ->
                        calls++
                        captured = listOf(query, replacement)
                        notice.value = "已替换 2 处 · 1 篇"
                    }
                )
            }
        }

        compose.onNodeWithTag("find_query").performTextInput("alpha")
        compose.onNodeWithTag("find_replacement").performTextInput("beta")
        compose.onNodeWithTag("find_scope_all").performClick()

        compose.onNodeWithTag("find_cross_replace_all").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("find_cross_replace_all").performScrollTo().performClick()
        compose.onNodeWithText("取消").assertIsDisplayed()

        // 取消：不发任何替换调用。
        compose.onNodeWithTag("find_cross_replace_cancel").performClick()
        assertEquals(0, calls)

        compose.onNodeWithTag("find_cross_replace_all").performClick()
        compose.onNodeWithTag("find_cross_replace_confirm").performClick()
        assertEquals(1, calls)
        assertEquals(listOf("alpha", "beta"), captured)
        compose.onNodeWithTag("find_cross_replace_notice").performScrollTo().assertIsDisplayed()
    }

    @Test
    fun buttonHiddenWithoutReplacementOrHits() {
        compose.setContent {
            NfTheme {
                FindPane(
                    blocks = blocks(),
                    onReplaceAll = { _, _, _, _, _ -> 0 },
                    onSetHeadingLevel = { 0 },
                    crossResults = cross(),
                    onSearchAll = { _, _, _, _ -> },
                    onReplaceAllDrafts = { _, _, _, _, _ -> }
                )
            }
        }
        compose.onNodeWithTag("find_query").performTextInput("alpha")
        compose.onNodeWithTag("find_scope_all").performClick()
        // 没填替换文本：不展示全库替换入口。
        compose.onNodeWithTag("find_cross_replace_all").assertDoesNotExist()
    }
}
