package dev.ninfenz.mobile.ui

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import dev.ninfenz.mobile.data.EditorSaveState
import dev.ninfenz.mobile.data.EditorState
import dev.ninfenz.mobile.data.StyleProfile
import dev.ninfenz.mobile.ui.screens.BlockEditorScreen
import dev.ninfenz.mobile.ui.theme.NfTheme
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** A7 术语提示：别名应统一为首选词，且不碰代码块。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class StyleHintUiTest {
    @get:Rule
    val compose = createComposeRule()

    private fun block(id: String, type: String, text: String) = JsonObject(
        mapOf(
            "id" to JsonPrimitive(id),
            "type" to JsonPrimitive(type),
            "text" to JsonPrimitive(text)
        )
    )

    @Test
    fun paragraphShowsGlossaryAliasHint() {
        val style = StyleProfile(
            id = "s1",
            name = "风格",
            glossary = listOf("主角" to listOf("男主"))
        )
        compose.setContent {
            NfTheme {
                BlockEditorScreen(
                    state = EditorState(
                        "d_01",
                        "草稿",
                        listOf(block("b_01", "paragraph", "男主走进来。")),
                        EditorSaveState.Saved
                    ),
                    onBack = {},
                    onUndo = {},
                    onRedo = {},
                    onInsert = { _, _ -> },
                    onDelete = {},
                    onMove = { _, _ -> },
                    onChangeType = { _, _ -> },
                    onSlash = { _, _ -> },
                    onTextChange = { _, _ -> },
                    onBeginEdit = {},
                    onEndEdit = {},
                    styleProfile = style
                )
            }
        }
        compose.onNodeWithTag("block_style_hint_b_01").assertIsDisplayed()
    }
}
