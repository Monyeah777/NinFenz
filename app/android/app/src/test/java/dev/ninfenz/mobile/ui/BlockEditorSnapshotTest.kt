package dev.ninfenz.mobile.ui

import app.cash.paparazzi.DeviceConfig
import app.cash.paparazzi.Paparazzi
import dev.ninfenz.mobile.data.EditorSaveState
import dev.ninfenz.mobile.data.EditorState
import dev.ninfenz.mobile.ui.screens.BlockEditorScreen
import dev.ninfenz.mobile.ui.theme.NfTheme
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import org.junit.Rule
import org.junit.Test

/** A4 块编辑器截图基线（JVM，无设备）。 */
class BlockEditorSnapshotTest {
    @get:Rule
    val paparazzi = Paparazzi(deviceConfig = DeviceConfig.PIXEL_5)

    private fun block(id: String, type: String, text: String, level: Int? = null): JsonObject = JsonObject(
        mutableMapOf<String, kotlinx.serialization.json.JsonElement>(
            "id" to JsonPrimitive(id),
            "type" to JsonPrimitive(type),
            "text" to JsonPrimitive(text)
        ).apply { if (level != null) this["level"] = JsonPrimitive(level) }
    )

    @Test
    fun editor() = paparazzi.snapshot {
        NfTheme {
            BlockEditorScreen(
                state = EditorState(
                    draftId = "d_01",
                    title = "草稿",
                    blocks = listOf(
                        block("b_01", "heading", "第一章", 2),
                        block("b_02", "paragraph", "正文段落，可直接编辑。"),
                        block("b_03", "list", "列表项"),
                        block("b_04", "code", "cargo test")
                    ),
                    save = EditorSaveState.Saved,
                    canUndo = true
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
                onEndEdit = {}
            )
        }
    }
}
