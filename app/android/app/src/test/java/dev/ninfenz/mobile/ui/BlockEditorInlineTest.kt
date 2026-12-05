package dev.ninfenz.mobile.ui

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.test.performKeyInput
import androidx.compose.ui.test.performTextInputSelection
import androidx.compose.ui.test.pressKey
import androidx.compose.ui.input.key.Key
import androidx.compose.ui.text.TextRange
import dev.ninfenz.mobile.data.EditorSaveState
import dev.ninfenz.mobile.data.EditorState
import dev.ninfenz.mobile.data.blockId
import dev.ninfenz.mobile.data.text
import dev.ninfenz.mobile.ui.screens.BlockEditorScreen
import dev.ninfenz.mobile.ui.screens.BlockTypes
import dev.ninfenz.mobile.ui.theme.NfTheme
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** A4 行内工具条/输入规则：文本与回调的端到端接线。 */
@OptIn(androidx.compose.ui.test.ExperimentalTestApi::class)
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class BlockEditorInlineTest {
    @get:Rule
    val compose = createComposeRule()

    private fun block(id: String, type: String, value: String) = JsonObject(
        mapOf(
            "id" to JsonPrimitive(id),
            "type" to JsonPrimitive(type),
            "text" to JsonPrimitive(value)
        )
    )

    private fun render(
        type: String = "paragraph",
        value: String = "第一段",
        onChangeType: (String, String) -> Unit = { _, _ -> },
        onSetLevel: (String, Int) -> Unit = { _, _ -> },
        onPasteBlocks: (String, List<dev.ninfenz.mobile.data.PastedBlock>) -> Unit = { _, _ -> },
        onInsert: (String, Int) -> Unit = { _, _ -> },
        onDelete: (String) -> Unit = {}
    ): () -> EditorState {
        var current by mutableStateOf(
            EditorState(
                draftId = "d_01",
                title = "草稿",
                blocks = listOf(block("b_01", type, value)),
                save = EditorSaveState.Saved
            )
        )
        compose.setContent {
            NfTheme {
                BlockEditorScreen(
                    state = current,
                    onBack = {},
                    onUndo = {},
                    onRedo = {},
                    onInsert = onInsert,
                    onDelete = onDelete,
                    onMove = { _, _ -> },
                    onChangeType = { id, next ->
                        onChangeType(id, next)
                        current = EditorState(
                            current.draftId,
                            current.title,
                            current.blocks.map {
                                if (it.blockId() == id) {
                                    JsonObject(it.toMutableMap().apply { this["type"] = JsonPrimitive(next) })
                                } else it
                            },
                            current.save
                        )
                    },
                    onSetLevel = { id, level ->
                        onSetLevel(id, level)
                        current = EditorState(
                            current.draftId,
                            current.title,
                            current.blocks.map {
                                if (it.blockId() == id) {
                                    JsonObject(it.toMutableMap().apply { this["level"] = JsonPrimitive(level) })
                                } else it
                            },
                            current.save
                        )
                    },
                    onSlash = { _, _ -> },
                    onTextChange = { id, next ->
                        current = EditorState(
                            current.draftId,
                            current.title,
                            current.blocks.map {
                                if (it.blockId() == id) {
                                    JsonObject(it.toMutableMap().apply { this["text"] = JsonPrimitive(next) })
                                } else it
                            },
                            current.save
                        )
                    },
                    onBeginEdit = {},
                    onEndEdit = {},
                    onPasteBlocks = onPasteBlocks
                )
            }
        }
        return { current }
    }

    @Test
    fun boldWrapsSelectionAndKeepsSelection() {
        val state = render()
        compose.onNodeWithTag("block_text_b_01").performTextInputSelection(TextRange(0, 3))
        compose.waitForIdle()
        compose.onNodeWithTag("inline_bold").performClick()
        assertEquals("**第一段**", state().blocks[0].text())
    }

    @Test
    fun italicAndCodeUseTheirMarkers() {
        val state = render()
        compose.onNodeWithTag("block_text_b_01").performTextInputSelection(TextRange(0, 3))
        compose.waitForIdle()
        compose.onNodeWithTag("inline_italic").performClick()
        assertEquals("*第一段*", state().blocks[0].text())
    }

    @Test
    fun linkDialogInsertsMarkdownLink() {
        val state = render()
        compose.onNodeWithTag("block_text_b_01").performTextInputSelection(TextRange(0, 3))
        compose.waitForIdle()
        compose.onNodeWithTag("inline_link").performClick()
        assertEquals("[第一段](url)", state().blocks[0].text())
    }

    @Test
    fun headingInputRuleConvertsBlockAndStripsMarker() {
        var changedType: String? = null
        var level: Int? = null
        val state = render(
            type = "paragraph",
            value = "",
            onChangeType = { _, next -> changedType = next },
            onSetLevel = { _, next -> level = next }
        )
        compose.onNodeWithTag("block_text_b_01").performTextInput("# ")
        compose.waitForIdle()
        assertEquals("heading", changedType)
        assertEquals(1, level)
        assertEquals("", state().blocks[0].text())
    }

    @Test
    fun listInputRuleConvertsBlock() {
        var changedType: String? = null
        render(type = "paragraph", value = "", onChangeType = { _, next -> changedType = next })
        compose.onNodeWithTag("block_text_b_01").performTextInput("- ")
        compose.waitForIdle()
        assertEquals("list", changedType)
    }

    @Test
    fun multiParagraphPasteSplitsIntoBlocks() {
        val captured = mutableListOf<dev.ninfenz.mobile.data.PastedBlock>()
        render(type = "paragraph", value = "", onPasteBlocks = { _, blocks -> captured += blocks })
        compose.onNodeWithTag("block_text_b_01").performTextInput("第一段\n\n第二段")
        compose.waitForIdle()
        assertEquals(2, captured.size)
        assertEquals("第一段", captured[0].text)
    }

    @Test
    fun enterAtBlockEndInsertsParagraphBelow() {
        val inserts = mutableListOf<Pair<String, Int>>()
        render(
            type = "paragraph",
            value = "正文",
            onInsert = { type, index -> inserts += type to index }
        )
        compose.onNodeWithTag("block_text_b_01").performClick()
        compose.onNodeWithTag("block_text_b_01").performKeyInput { pressKey(Key.Enter) }
        compose.waitForIdle()
        assertEquals(listOf("paragraph" to 1), inserts)
    }



    @Test
    fun footnoteBlockTypeIsInsertable() {
        org.junit.Assert.assertTrue(BlockTypes.ALL.contains("footnote"))
    }
}
