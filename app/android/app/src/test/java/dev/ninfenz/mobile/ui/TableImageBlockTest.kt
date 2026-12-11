package dev.ninfenz.mobile.ui

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onNodeWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTextClearance
import androidx.compose.ui.test.performTextInput
import dev.ninfenz.mobile.data.EditorSaveState
import dev.ninfenz.mobile.data.EditorState
import dev.ninfenz.mobile.data.TableGrid
import dev.ninfenz.mobile.ui.screens.BlockEditorScreen
import dev.ninfenz.mobile.ui.screens.TableBlockEditor
import dev.ninfenz.mobile.ui.theme.NfTheme
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** A4 表格/图片专用控件：网格编辑写回文本、行列入按钮、图片块选素材入口。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class TableImageBlockTest {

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
    fun tableEditorEditsCellsAndRows() {
        var grid by mutableStateOf(TableGrid(listOf("A", "B"), listOf(listOf("1", "2"))))
        compose.setContent { NfTheme { TableBlockEditor(grid = grid, onChange = { grid = it }) } }

        compose.onNodeWithTag("table_cell_0_0").performTextClearance()
        compose.onNodeWithTag("table_cell_0_0").performTextInput("Header")
        assertEquals("Header", grid.header[0])

        compose.onNodeWithTag("table_add_row").performClick()
        assertEquals(2, grid.rowsCount)
        compose.onNodeWithTag("table_add_column").performClick()
        assertEquals(3, grid.columns)
        compose.onNodeWithTag("table_remove_column").performClick()
        assertEquals(2, grid.columns)
    }

    @Test
    fun bannedWordHintShowsInlineWhileEditing() {
        val state = EditorState(
            draftId = "d_01",
            title = "草稿",
            blocks = listOf(block("b_01", "paragraph", "这里含禁词")),
            save = EditorSaveState.Saved
        )
        compose.setContent {
            NfTheme {
                BlockEditorScreen(
                    state = state,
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
                    styleBanned = listOf("禁词")
                )
            }
        }
        compose.onNodeWithTag("block_style_hint_b_01").assertIsDisplayed()
    }

    @Test
    fun tableBlockUsesGridEditorInsteadOfRawField() {
        val state = EditorState(
            draftId = "d_01",
            title = "草稿",
            blocks = listOf(
                block("b_01", "table", "| A | B |\n| --- | --- |\n| 1 | 2 |"),
                block("b_02", "image", "旧图")
            ),
            save = EditorSaveState.Saved
        )
        var picked: String? = null
        compose.setContent {
            NfTheme {
                BlockEditorScreen(
                    state = state,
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
                    onPickImage = { picked = it }
                )
            }
        }
        compose.onNodeWithTag("table_editor").assertIsDisplayed()
        compose.onNodeWithTag("block_text_b_01").assertDoesNotExist()
        compose.onNodeWithTag("image_pick_b_02").performClick()
        assertEquals("b_02", picked)
    }

    @Test
    fun duplicateHintJumpsToFirstBlockAndContinueWorks() {
        val long = "这是一段足够长的正文内容用来测试重复检测"
        val state = EditorState(
            draftId = "d_01",
            title = "草稿",
            blocks = listOf(
                block("b_01", "paragraph", long),
                block("b_02", "paragraph", long)
            ),
            save = EditorSaveState.Saved
        )
        var jumped: String? = null
        var continued = 0
        compose.setContent {
            NfTheme {
                BlockEditorScreen(
                    state = state,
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
                    onContinue = { continued++ },
                    onJumpBlock = { jumped = it }
                )
            }
        }
        compose.onNodeWithTag("block_duplicate_b_02").assertIsDisplayed()
        compose.onNodeWithTag("block_duplicate_jump_b_02").performClick()
        assertEquals("b_01", jumped)
        compose.onNodeWithTag("editor_continue").performClick()
        assertEquals(1, continued)
    }

    @Test
    fun mergeDraftsEntryCallsBack() {
        val state = EditorState(
            draftId = "d_01",
            title = "草稿",
            blocks = listOf(block("b_01", "paragraph", "正文")),
            save = EditorSaveState.Saved
        )
        var merged = 0
        compose.setContent {
            NfTheme {
                BlockEditorScreen(
                    state = state,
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
                    onMergeDrafts = { merged++ }
                )
            }
        }
        compose.onNodeWithContentDescription("切换面板").performClick()
        compose.onNodeWithTag("editor_merge_drafts").performClick()
        assertEquals(1, merged)
    }
}
