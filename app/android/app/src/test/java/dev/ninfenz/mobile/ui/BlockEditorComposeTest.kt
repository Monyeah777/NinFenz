package dev.ninfenz.mobile.ui

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.test.assertHeightIsAtLeast
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.hasClickAction
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.createComposeRule
import androidx.compose.ui.test.onAllNodesWithContentDescription
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performSemanticsAction
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.semantics.getOrNull
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.data.EditorSaveState
import dev.ninfenz.mobile.data.EditorState
import dev.ninfenz.mobile.data.blockId
import dev.ninfenz.mobile.data.text
import dev.ninfenz.mobile.data.type
import dev.ninfenz.mobile.ui.screens.BlockEditorScreen
import dev.ninfenz.mobile.ui.screens.BlockTypes
import dev.ninfenz.mobile.ui.theme.NfTheme
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

private class EditorController(
    val current: () -> EditorState,
    val update: (EditorState) -> Unit
)

@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34], qualifiers = "zh-rCN-w360dp-h640dp-xhdpi")
class BlockEditorComposeTest {
    @get:Rule
    val compose = createComposeRule()

    private fun block(id: String, type: String, text: String): JsonObject = JsonObject(
        mapOf(
            "id" to JsonPrimitive(id),
            "type" to JsonPrimitive(type),
            "text" to JsonPrimitive(text)
        )
    )

    private fun state(
        blocks: List<JsonObject> = listOf(block("b_01", "paragraph", "第一段"), block("b_02", "heading", "标题")),
        save: EditorSaveState = EditorSaveState.Saved,
        canUndo: Boolean = false,
        canRedo: Boolean = false
    ): EditorState = EditorState("d_01", "草稿", blocks, save, canUndo, canRedo)

    private fun setEditor(
        initial: EditorState = state(),
        onInsert: (String, Int) -> Unit = { _, _ -> },
        onSlash: (String, String) -> Unit = { _, _ -> },
        onSelectionCaptured: (dev.ninfenz.mobile.data.CapturedSelection) -> Unit = {}
    ): EditorController {
        var current by mutableStateOf(initial)
        compose.setContent {
            NfTheme {
                BlockEditorScreen(
                    state = current,
                    onBack = {},
                    onUndo = {},
                    onRedo = {},
                    onInsert = onInsert,
                    onDelete = {},
                    onMove = { _, _ -> },
                    onChangeType = { _, _ -> },
                    onSlash = onSlash,
                    onTextChange = { id, text -> current = withText(current, id, text) },
                    onBeginEdit = {},
                    onEndEdit = {},
                    onSelectionCaptured = onSelectionCaptured
                )
            }
        }
        return EditorController({ current }, { next -> current = next })
    }

    private fun withText(state: EditorState, id: String, text: String): EditorState =
        state.copy(blocks = state.blocks.map { b ->
            if (b.blockId() != id) b else JsonObject(b.toMutableMap().apply { this["text"] = JsonPrimitive(text) })
        })

    @Test
    fun selectionIsCapturedFromBodyTextField() {
        var captured: dev.ninfenz.mobile.data.CapturedSelection? = null
        setEditor(onSelectionCaptured = { captured = it })
        compose.onNodeWithTag("block_text_b_01").performSemanticsAction(
            androidx.compose.ui.semantics.SemanticsActions.SetSelection
        ) { set -> set(0, 3, false) }
        compose.waitForIdle()
        assertEquals("b_01", captured?.blockId)
        assertEquals("第一段", captured?.text)
    }

    @Test
    fun rendersBlocksAndStatus() {
        setEditor()
        compose.onNodeWithText("第一段").assertIsDisplayed()
        compose.onNodeWithText("已保存 · 2 块").assertIsDisplayed()
        compose.onNodeWithText("添加段落").assertIsDisplayed()
    }

    @Test
    fun undoRedoReflectState() {
        val controller = setEditor()
        compose.onNode(hasText("撤销") and hasClickAction()).assertIsNotEnabled()
        compose.onNode(hasText("重做") and hasClickAction()).assertIsNotEnabled()

        controller.update(state(canUndo = true, canRedo = true))
        compose.waitForIdle()
        compose.onNode(hasText("撤销") and hasClickAction()).assertIsEnabled()
        compose.onNode(hasText("重做") and hasClickAction()).assertIsEnabled()
    }

    @Test
    fun addBlockCallsInsertAtEnd() {
        var captured: Pair<String, Int>? = null
        setEditor(onInsert = { type, index -> captured = type to index })
        compose.onNode(hasText("添加段落") and hasClickAction()).performClick()
        assertEquals("paragraph" to 2, captured)
    }

    @Test
    fun typeMenuListsAllBlockTypes() {
        setEditor()
        compose.onAllNodes(hasText("段落") and hasClickAction())[0].performClick()
        compose.onNodeWithText("分隔线").assertIsDisplayed()
        compose.onNodeWithText("公式").assertIsDisplayed()
    }

    @Test
    fun slashOpensPaletteAndPicksType() {
        var picked: Pair<String, String>? = null
        setEditor(initial = state(blocks = listOf(block("b_01", "paragraph", ""))), onSlash = { id, type -> picked = id to type })
        compose.onNodeWithTag("block_text_b_01").performTextInput("/")
        compose.onNodeWithText("引用").assertIsDisplayed()
        compose.onNodeWithText("引用").performClick()
        assertEquals("b_01" to "quote", picked)
    }

    @Test
    fun dragHandleReordersBlockDownward() {
        var moved: Pair<String, Int>? = null
        compose.setContent {
            NfTheme {
                BlockEditorScreen(
                    state = state(),
                    onBack = {},
                    onUndo = {},
                    onRedo = {},
                    onInsert = { _, _ -> },
                    onDelete = {},
                    onMove = { id, target -> moved = id to target },
                    onChangeType = { _, _ -> },
                    onSlash = { _, _ -> },
                    onTextChange = { _, _ -> },
                    onBeginEdit = {},
                    onEndEdit = {}
                )
            }
        }
        compose.onNodeWithTag("block_drag_b_01").performTouchInput {
            down(center)
            advanceEventTime(800)
            moveBy(Offset(0f, 300f))
            advanceEventTime(120)
            up()
        }
        compose.waitForIdle()
        assertEquals("b_01", moved?.first)
        assertTrue("应移到更后位置：$moved", moved!!.second > 0)
    }

    @Test
    fun multiSelectDeletesSelectedBlocks() {
        var deleted: Set<String>? = null
        compose.setContent {
            NfTheme {
                BlockEditorScreen(
                    state = state(),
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
                    onDeleteMany = { ids -> deleted = ids }
                )
            }
        }
        compose.onNodeWithTag("editor_select_toggle").performClick()
        compose.waitForIdle()
        compose.onNodeWithTag("block_select_b_01", useUnmergedTree = true).performClick()
        compose.onNodeWithTag("block_select_b_02", useUnmergedTree = true).performClick()
        compose.onNodeWithTag("editor_delete_selected").performClick()
        compose.waitForIdle()
        assertEquals(setOf("b_01", "b_02"), deleted)
    }

    @Test
    fun initialScrollIndexRestoresPosition() {
        val many = (1..30).map { i -> block("b_" + i.toString().padStart(2, '0'), "paragraph", "第" + i + "段") }
        compose.setContent {
            NfTheme {
                BlockEditorScreen(
                    state = state(blocks = many),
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
                    initialScrollIndex = 10
                )
            }
        }
        compose.waitForIdle()
        compose.onNodeWithTag("block_text_b_11", useUnmergedTree = true).assertExists()
    }

    @Test
    fun blocksExposeHeadingSemanticsAndNavigationActions() {
        setEditor()
        compose.waitForIdle()
        val headingNodes = compose.onAllNodes(
            androidx.compose.ui.test.SemanticsMatcher.keyIsDefined(SemanticsProperties.Heading),
            useUnmergedTree = true
        ).fetchSemanticsNodes()
        assertTrue("标题块应标 heading()（实际 ${headingNodes.size}）", headingNodes.size >= 1)

        val described = compose.onAllNodes(
            androidx.compose.ui.test.SemanticsMatcher.keyIsDefined(SemanticsProperties.StateDescription),
            useUnmergedTree = true
        ).fetchSemanticsNodes()
        assertTrue("每块都应有类型/层级 stateDescription（实际 ${described.size}）", described.size >= 2)
        val descriptions = described.mapNotNull { it.config.getOrNull(SemanticsProperties.StateDescription) }
        assertTrue("标题块要朗读出层级：$descriptions", descriptions.any { it.contains("级标题") })

        val withActions = compose.onAllNodes(
            androidx.compose.ui.test.SemanticsMatcher.keyIsDefined(
                androidx.compose.ui.semantics.SemanticsActions.CustomActions
            ),
            useUnmergedTree = true
        ).fetchSemanticsNodes()
        assertTrue("块应有上一块/下一块/删除等自定义动作", withActions.isNotEmpty())
        val labels = withActions.flatMap { node ->
            node.config.getOrNull(androidx.compose.ui.semantics.SemanticsActions.CustomActions)
                ?.map { it.label }.orEmpty()
        }
        assertTrue("动作标签要可朗读：$labels", labels.any { it.contains("下一块") || it.contains("上一块") })
        assertTrue("删除动作应在列：$labels", labels.any { it.contains("删除") })
    }

    @Test
    fun controlsMeetTouchTarget() {
        setEditor(state(canUndo = true))
        compose.onNode(hasText("撤销") and hasClickAction()).assertHeightIsAtLeast(48.dp)
        compose.onAllNodesWithContentDescription("块操作")[0].assertHeightIsAtLeast(48.dp)
        compose.onNode(hasText("添加段落") and hasClickAction()).assertHeightIsAtLeast(48.dp)
    }

    @Test
    fun blockTypesCoverDraftSchema() {
        assertEquals(
            setOf("heading", "paragraph", "list", "quote", "code", "table", "image", "math", "diagram", "divider", "footnote"),
            BlockTypes.ALL.toSet()
        )
        assertTrue(BlockTypes.ALL.all { it.isNotBlank() })
    }

    @Test
    fun blockTextEditsAreForwarded() {
        val controller = setEditor()
        compose.onNodeWithTag("block_text_b_01").performTextInput("续写")
        val updated = controller.current().blocks.first { it.blockId() == "b_01" }
        assertTrue(updated.text().contains("续写"))
        assertEquals("paragraph", updated.type())
    }
}
