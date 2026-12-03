package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import dev.ninfenz.mobile.data.SuggestAction
import dev.ninfenz.mobile.data.TextSelection
import dev.ninfenz.mobile.ui.screens.SuggestPane
import dev.ninfenz.mobile.ui.theme.NfTheme
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class SuggestPaneSelectionTest {
    @get:Rule
    val compose = createComposeRule()

    private val text = "开篇。第二句很长。需要被摘要。收尾。"
    private val block: JsonObject = buildJsonObject {
        put("id", "b_01"); put("type", "paragraph"); put("text", text)
    }

    @Test
    fun fragmentAcceptButtonPassesBlockId() {
        var acceptedBlock: String? = null
        val suggestion = dev.ninfenz.mobile.data.SuggestionDraft(
            json = buildJsonObject { put("schema", "nf-suggestion/1") },
            kind = "summarize",
            before = text,
            after = "开篇。第二句很长。收尾。",
            rationale = "仅选区（6 字）",
            fragment = "第二句很长。",
            selection = TextSelection(3, 9)
        )
        compose.setContent {
            NfTheme {
                SuggestPane(
                    blocks = listOf(block),
                    suggestion = suggestion,
                    busy = false,
                    error = null,
                    notice = null,
                    onGenerate = { _, _, _ -> },
                    onAccept = {},
                    onReject = {},
                    onAcceptFragment = { id -> acceptedBlock = id }
                )
            }
        }
        compose.onNodeWithTag("suggest_accept_fragment").assertIsDisplayed().performClick()
        compose.waitForIdle()
        assertEquals("b_01", acceptedBlock)
    }

    @Test
    fun capturedSelectionPrefillsAndDrivesRange() {
        var captured: Triple<String, SuggestAction, TextSelection?>? = null
        var cleared = 0
        compose.setContent {
            NfTheme {
                SuggestPane(
                    blocks = listOf(block),
                    suggestion = null,
                    busy = false,
                    error = null,
                    notice = null,
                    captured = dev.ninfenz.mobile.data.CapturedSelection.of(
                        "b_01", text, 3, 7
                    ),
                    onClearCaptured = { cleared++ },
                    onGenerate = { id, action, selection -> captured = Triple(id, action, selection) },
                    onAccept = {},
                    onReject = {}
                )
            }
        }
        compose.onNodeWithTag("suggest_selection_captured").assertIsDisplayed()
        compose.onNodeWithText("已从正文捕获选区（4 字）").assertIsDisplayed()
        compose.onNodeWithTag("suggest_selection_only").assertIsDisplayed()
        compose.onNodeWithTag("suggest_generate").performClick()
        compose.waitForIdle()
        assertEquals(TextSelection(3, 7), captured?.third)
        compose.onNodeWithTag("suggest_selection_clear").performClick()
        assertEquals(1, cleared)
    }

    @Test
    fun locatingFragmentEnablesSelectionOnlyGeneration() {
        var captured: Triple<String, SuggestAction, TextSelection?>? = null
        compose.setContent {
            NfTheme {
                SuggestPane(
                    blocks = listOf(block),
                    suggestion = null,
                    busy = false,
                    error = null,
                    notice = null,
                    onGenerate = { id, action, selection -> captured = Triple(id, action, selection) },
                    onAccept = {},
                    onReject = {}
                )
            }
        }
        compose.onNodeWithText("未填片段：将对整块提建议").assertIsDisplayed()

        compose.onNodeWithTag("suggest_selection").performTextInput("第二句很长。需要被摘要。")
        compose.waitForIdle()
        compose.onNodeWithText("已定位选区：12 字").assertIsDisplayed()

        compose.onNodeWithTag("suggest_selection_only").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("suggest_generate").performClick()
        compose.waitForIdle()

        val result = captured!!
        assertEquals("b_01", result.first)
        assertEquals(TextSelection(3, 15), result.third)
        assertEquals("第二句很长。需要被摘要。", result.third!!.sliceOf(text))
    }

    @Test
    fun missingFragmentBlocksSelectionOnlyGeneration() {
        compose.setContent {
            NfTheme {
                SuggestPane(
                    blocks = listOf(block),
                    suggestion = null,
                    busy = false,
                    error = null,
                    notice = null,
                    onGenerate = { _, _, _ -> },
                    onAccept = {},
                    onReject = {}
                )
            }
        }
        compose.onNodeWithTag("suggest_selection").performTextInput("不存在的片段")
        compose.waitForIdle()
        compose.onNodeWithTag("suggest_selection_only").performClick()
        compose.waitForIdle()
        compose.onNodeWithText("片段不在该块中，无法定位").assertIsDisplayed()
        compose.onNodeWithTag("suggest_generate").assertIsNotEnabled()
    }
}
