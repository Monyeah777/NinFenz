package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.gestures.detectDragGesturesAfterLongPress
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Menu
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Checkbox
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.input.key.onPreviewKeyEvent
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.CustomAccessibilityAction
import androidx.compose.ui.semantics.LiveRegionMode
import androidx.compose.ui.semantics.customActions
import androidx.compose.ui.semantics.heading
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.liveRegion
import androidx.compose.ui.semantics.paneTitle
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.traversalIndex
import androidx.compose.ui.text.TextRange
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.TextFieldValue
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.flow.collect
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.CapturedSelection
import dev.ninfenz.mobile.data.DuplicateParagraphs
import dev.ninfenz.mobile.data.MarkdownTable
import dev.ninfenz.mobile.data.EditorSaveState
import dev.ninfenz.mobile.data.MetaSummary
import dev.ninfenz.mobile.data.EditorState
import dev.ninfenz.mobile.data.blockId
import dev.ninfenz.mobile.data.level
import dev.ninfenz.mobile.data.text
import dev.ninfenz.mobile.data.type
import dev.ninfenz.mobile.ui.components.NfTopAppBar
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing
import kotlinx.serialization.json.JsonObject

/** 编辑器内的三个面板：正文 / 大纲 / 变体。 */
enum class EditorPane { BODY, OUTLINE, VARIANTS, ASSEMBLY, FIND, QUALITY, SUGGEST, GUIDE, VERSIONS, ASSETS, SERIES, BILINGUAL }

/** nf-draft/1 支持的 10 种块类型（顺序即斜杠命令顺序）。 */
object BlockTypes {
    val ALL = listOf(
        "heading", "paragraph", "list", "quote", "code",
        "table", "image", "math", "diagram", "divider", "footnote"
    )

    fun label(type: String): Int = when (type) {
        "heading" -> R.string.block_type_heading
        "paragraph" -> R.string.block_type_paragraph
        "list" -> R.string.block_type_list
        "quote" -> R.string.block_type_quote
        "code" -> R.string.block_type_code
        "table" -> R.string.block_type_table
        "image" -> R.string.block_type_image
        "math" -> R.string.block_type_math
        "diagram" -> R.string.block_type_diagram
        "divider" -> R.string.block_type_divider
        "footnote" -> R.string.block_type_footnote
        else -> R.string.block_type_paragraph
    }
}

/**
 * A4 块编辑器（MVP）：块列表 + 编辑 + 插入/删除/移动/改类型 + 撤销/重做 + 自动保存/恢复。
 * 正文块由 DraftEditorSession 持有，core 只在保存时归一化（digest/校验）。
 */
@Composable
fun BlockEditorScreen(
    state: EditorState,
    onBack: () -> Unit,
    onUndo: () -> Unit,
    onRedo: () -> Unit,
    onInsert: (type: String, index: Int) -> Unit,
    onDelete: (String) -> Unit,
    onMove: (String, Int) -> Unit,
    onChangeType: (String, String) -> Unit,
    onSetLevel: (String, Int) -> Unit = { _, _ -> },
    onSlash: (String, String) -> Unit,
    onTextChange: (String, String) -> Unit,
    onBeginEdit: (String) -> Unit,
    onEndEdit: () -> Unit,
    pane: EditorPane = EditorPane.BODY,
    onPaneChange: (EditorPane) -> Unit = {},
    outlinePane: @Composable () -> Unit = {},
    variantsPane: @Composable () -> Unit = {},
    assemblyPane: @Composable () -> Unit = {},
    findPane: @Composable () -> Unit = {},
    qualityPane: @Composable () -> Unit = {},
    suggestPane: @Composable () -> Unit = {},
    guidePane: @Composable () -> Unit = {},
    bilingualPane: @Composable () -> Unit = {},
    versionsPane: @Composable () -> Unit = {},
    assetsPane: @Composable () -> Unit = {},
    seriesPane: @Composable () -> Unit = {},
    onRewriteRequest: (String) -> Unit = {},
    onSelectionCaptured: (CapturedSelection) -> Unit = {},
    onAgentSelection: (CapturedSelection) -> Unit = {},
    onPasteBlocks: (String, List<dev.ninfenz.mobile.data.PastedBlock>) -> Unit = { _, _ -> },
    onPickImage: (String) -> Unit = {},
    onContinue: () -> Unit = {},
    onMergeDrafts: (() -> Unit)? = null,
    guideEnabled: Boolean = true,
    onJumpBlock: (String) -> Unit = {},
    styleBanned: List<String> = emptyList(),
    styleProfile: dev.ninfenz.mobile.data.StyleProfile? = null,
    scrollToBlockId: String? = null,
    onScrollConsumed: () -> Unit = {},
    initialScrollIndex: Int = 0,
    onScrollIndexChange: (Int) -> Unit = {},
    onDeleteMany: (Set<String>) -> Unit = {},
    metaBlocks: List<MetaSummary> = emptyList(),
    onInsertMeta: (String, Int) -> Unit = { _, _ -> },
) {
    var selecting by remember { mutableStateOf(false) }
    var selectedBlocks by remember { mutableStateOf(emptySet<String>()) }
    val listState = androidx.compose.foundation.lazy.rememberLazyListState(
        initialFirstVisibleItemIndex = initialScrollIndex.coerceAtLeast(0)
    )
    // C2 V2：滚动位置按草稿记下来（去抖 400ms），重开/切模式回原位。
    androidx.compose.runtime.LaunchedEffect(listState) {
        androidx.compose.runtime.snapshotFlow { listState.firstVisibleItemIndex }
            .collect { index ->
                kotlinx.coroutines.delay(400)
                onScrollIndexChange(index)
            }
    }
    val duplicates = remember(state.blocks) { DuplicateParagraphs.duplicates(state.blocks) }
    // B6 V2：语义近重复（向量相似），补规范化完全相等的盲区；只提示，不自动删。
    val nearDuplicates = remember(state.blocks) {
        dev.ninfenz.mobile.data.SemanticDuplicates.nearDuplicates(state.blocks)
            .associate { it.second to it.first }
    }
    androidx.compose.runtime.LaunchedEffect(scrollToBlockId, pane) {
        val target = scrollToBlockId
        if (target != null && pane == EditorPane.BODY) {
            val index = state.blocks.indexOfFirst { it.blockId() == target }
            if (index >= 0) listState.scrollToItem(index)
            onScrollConsumed()
        }
    }
    Column(
        modifier = Modifier
            .fillMaxSize()
            .semantics { paneTitle = state.title; traversalIndex = 0f }
    ) {
        NfTopAppBar(
            title = state.title,
            onBack = onBack,
            actions = {
                TextButton(
                    onClick = onUndo,
                    enabled = state.canUndo,
                    modifier = Modifier.heightIn(min = 48.dp)
                ) { Text(stringResource(R.string.editor_undo)) }
                TextButton(
                    onClick = onRedo,
                    enabled = state.canRedo,
                    modifier = Modifier.heightIn(min = 48.dp)
                ) { Text(stringResource(R.string.editor_redo)) }
                TextButton(
                    onClick = {
                        selecting = !selecting
                        selectedBlocks = emptySet()
                    },
                    modifier = Modifier.heightIn(min = 48.dp).testTag("editor_select_toggle")
                ) {
                    Text(
                        stringResource(
                            if (selecting) R.string.editor_select_cancel else R.string.editor_select_many
                        )
                    )
                }
                if (selecting) {
                    TextButton(
                        enabled = selectedBlocks.isNotEmpty(),
                        onClick = {
                            onDeleteMany(selectedBlocks)
                            selectedBlocks = emptySet()
                            selecting = false
                        },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("editor_delete_selected")
                    ) {
                        Text(stringResource(R.string.editor_delete_selected, selectedBlocks.size))
                    }
                }
                Box {
                    var paneMenu by remember { mutableStateOf(false) }
                    IconButton(
                        onClick = { paneMenu = true },
                        modifier = Modifier.size(48.dp)
                    ) {
                        Icon(
                            Icons.Filled.MoreVert,
                            contentDescription = stringResource(R.string.editor_pane_menu)
                        )
                    }
                    DropdownMenu(expanded = paneMenu, onDismissRequest = { paneMenu = false }) {
                        if (pane != EditorPane.BODY) {
                            DropdownMenuItem(
                                text = { Text(stringResource(R.string.editor_body)) },
                                onClick = { paneMenu = false; onPaneChange(EditorPane.BODY) }
                            )
                        }
                        if (pane != EditorPane.OUTLINE) {
                            DropdownMenuItem(
                                text = { Text(stringResource(R.string.editor_outline)) },
                                onClick = { paneMenu = false; onPaneChange(EditorPane.OUTLINE) }
                            )
                        }
                        if (pane != EditorPane.VARIANTS) {
                            DropdownMenuItem(
                                text = { Text(stringResource(R.string.editor_variants)) },
                                onClick = { paneMenu = false; onPaneChange(EditorPane.VARIANTS) }
                            )
                        }
                        if (pane != EditorPane.ASSEMBLY) {
                            DropdownMenuItem(
                                text = { Text(stringResource(R.string.assembly_pane)) },
                                onClick = { paneMenu = false; onPaneChange(EditorPane.ASSEMBLY) }
                            )
                        }
                        if (pane != EditorPane.FIND) {
                            DropdownMenuItem(
                                text = { Text(stringResource(R.string.find_pane)) },
                                onClick = { paneMenu = false; onPaneChange(EditorPane.FIND) }
                            )
                        }
                        if (pane != EditorPane.QUALITY) {
                            DropdownMenuItem(
                                text = { Text(stringResource(R.string.quality_pane)) },
                                onClick = { paneMenu = false; onPaneChange(EditorPane.QUALITY) }
                            )
                        }
                        if (pane != EditorPane.SUGGEST) {
                            DropdownMenuItem(
                                text = { Text(stringResource(R.string.suggest_pane)) },
                                onClick = { paneMenu = false; onPaneChange(EditorPane.SUGGEST) }
                            )
                        }
                        if (pane != EditorPane.GUIDE && guideEnabled) {
                            DropdownMenuItem(
                                text = { Text(stringResource(R.string.guide_pane)) },
                                onClick = { paneMenu = false; onPaneChange(EditorPane.GUIDE) }
                            )
                        }
                        if (pane != EditorPane.BILINGUAL) {
                            DropdownMenuItem(
                                text = { Text(stringResource(R.string.bilingual_pane)) },
                                onClick = { paneMenu = false; onPaneChange(EditorPane.BILINGUAL) }
                            )
                        }
                        if (pane != EditorPane.VERSIONS) {
                            DropdownMenuItem(
                                text = { Text(stringResource(R.string.versions_pane)) },
                                onClick = { paneMenu = false; onPaneChange(EditorPane.VERSIONS) }
                            )
                        }
                        if (pane != EditorPane.ASSETS) {
                            DropdownMenuItem(
                                text = { Text(stringResource(R.string.assets_pane)) },
                                onClick = { paneMenu = false; onPaneChange(EditorPane.ASSETS) }
                            )
                        }
                        if (pane != EditorPane.SERIES) {
                            DropdownMenuItem(
                                text = { Text(stringResource(R.string.series_pane)) },
                                onClick = { paneMenu = false; onPaneChange(EditorPane.SERIES) }
                            )
                        }
                        if (onMergeDrafts != null) {
                            DropdownMenuItem(
                                text = { Text(stringResource(R.string.editor_merge_drafts)) },
                                onClick = { paneMenu = false; onMergeDrafts() },
                                modifier = Modifier.testTag("editor_merge_drafts")
                            )
                        }
                    }
                }
            }
        )
        EditorStatus(state)
        when (pane) {
            EditorPane.OUTLINE -> outlinePane()
            EditorPane.VARIANTS -> variantsPane()
            EditorPane.ASSEMBLY -> assemblyPane()
            EditorPane.FIND -> findPane()
            EditorPane.QUALITY -> qualityPane()
            EditorPane.SUGGEST -> suggestPane()
            EditorPane.GUIDE -> guidePane()
            EditorPane.BILINGUAL -> bilingualPane()
            EditorPane.VERSIONS -> versionsPane()
            EditorPane.ASSETS -> assetsPane()
            EditorPane.SERIES -> seriesPane()
            EditorPane.BODY -> LazyColumn(
            state = listState,
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
                .imePadding()
                .semantics { traversalIndex = 1f },
            contentPadding = PaddingValues(horizontal = NfSpacing.page, vertical = NfSpacing.m),
            verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
        ) {
            itemsIndexed(state.blocks, key = { _, block -> block.blockId() }) { index, block ->
                BlockRow(
                    index = index,
                    block = block,
                    blockCount = state.blocks.size,
                    onDelete = onDelete,
                    onInsert = onInsert,
                    onMove = onMove,
                    onChangeType = onChangeType,
                    onSetLevel = onSetLevel,
                    onRewriteRequest = onRewriteRequest,
                    onSlash = onSlash,
                    onTextChange = onTextChange,
                    onBeginEdit = onBeginEdit,
                    onEndEdit = onEndEdit,
                    onSelectionCaptured = onSelectionCaptured,
                    onAgentSelection = onAgentSelection,
                    onPasteBlocks = onPasteBlocks,
                    onPickImage = onPickImage,
                    duplicateOf = duplicates[block.blockId()],
                    nearDuplicateOf = nearDuplicates[block.blockId()],
                    prevId = state.blocks.getOrNull(index - 1)?.blockId(),
                    nextId = state.blocks.getOrNull(index + 1)?.blockId(),
                    onJumpBlock = onJumpBlock,
                    banned = styleBanned,
                    styleProfile = styleProfile,
                    selectionMode = selecting,
                    selected = block.blockId() in selectedBlocks,
                    onToggleSelect = { id ->
                        selectedBlocks = if (id in selectedBlocks) selectedBlocks - id else selectedBlocks + id
                    }
                )
            }
            item {
                Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                    TextButton(
                        onClick = { onInsert("paragraph", state.blocks.size) },
                        modifier = Modifier.weight(1f).heightIn(min = 48.dp)
                    ) {
                        Icon(Icons.Filled.Add, contentDescription = null)
                        Spacer(Modifier.width(NfSpacing.s))
                        Text(stringResource(R.string.editor_add_block))
                    }
                    TextButton(
                        onClick = onContinue,
                        modifier = Modifier.heightIn(min = 48.dp).testTag("editor_continue")
                    ) { Text(stringResource(R.string.editor_continue)) }
                    if (metaBlocks.isNotEmpty()) {
                        var metaMenu by remember { mutableStateOf(false) }
                        Box {
                            TextButton(
                                onClick = { metaMenu = true },
                                modifier = Modifier.heightIn(min = 48.dp).testTag("editor_meta_block")
                            ) { Text("+ " + metaBlocks.first().title) }
                            DropdownMenu(expanded = metaMenu, onDismissRequest = { metaMenu = false }) {
                                metaBlocks.forEach { item ->
                                    DropdownMenuItem(
                                        text = { Text(item.title) },
                                        onClick = {
                                            metaMenu = false
                                            onInsertMeta(item.id, state.blocks.size)
                                        }
                                    )
                                }
                            }
                        }
                    }
                }
            }
            item {
                Text(
                    stringResource(R.string.editor_slash_hint),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(vertical = NfSpacing.s)
                )
            }
        }
        }
    }
}

@Composable
private fun EditorStatus(state: EditorState) {
    Column(
        modifier = Modifier.fillMaxWidth().padding(horizontal = NfSpacing.page),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.xs)
    ) {
        if (state.recovered) {
            Notice(stringResource(R.string.editor_recovered), Tone.INFO)
        }
        val failed = state.save as? EditorSaveState.Failed
        val text = when (state.save) {
            EditorSaveState.Clean -> stringResource(R.string.editor_save_clean)
            EditorSaveState.Dirty -> stringResource(R.string.editor_save_dirty)
            EditorSaveState.Saving -> stringResource(R.string.editor_save_saving)
            EditorSaveState.Saved -> stringResource(R.string.editor_save_saved, state.blocks.size)
            is EditorSaveState.Failed -> stringResource(R.string.editor_save_failed, failed?.message.orEmpty())
        }
        Text(
            text,
            style = NfType.meta,
            color = if (failed != null) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
            modifier = Modifier.semantics { liveRegion = LiveRegionMode.Polite }
        )
    }
}

@Composable
private fun BlockRow(
    index: Int,
    block: JsonObject,
    blockCount: Int,
    onDelete: (String) -> Unit,
    onInsert: (String, Int) -> Unit,
    onMove: (String, Int) -> Unit,
    onChangeType: (String, String) -> Unit,
    onSetLevel: (String, Int) -> Unit,
    onRewriteRequest: (String) -> Unit,
    onSlash: (String, String) -> Unit,
    onTextChange: (String, String) -> Unit,
    onBeginEdit: (String) -> Unit,
    onEndEdit: () -> Unit,
    onSelectionCaptured: (CapturedSelection) -> Unit = {},
    onAgentSelection: (CapturedSelection) -> Unit = {},
    onPasteBlocks: (String, List<dev.ninfenz.mobile.data.PastedBlock>) -> Unit = { _, _ -> },
    onPickImage: (String) -> Unit = {},
    duplicateOf: String? = null,
    nearDuplicateOf: String? = null,
    prevId: String? = null,
    nextId: String? = null,
    selectionMode: Boolean = false,
    selected: Boolean = false,
    onToggleSelect: (String) -> Unit = {},
    onJumpBlock: (String) -> Unit = {},
    banned: List<String> = emptyList(),
    styleProfile: dev.ninfenz.mobile.data.StyleProfile? = null
) {
    val id = block.blockId()
    val type = block.type()
    val text = block.text()
    var typeMenu by remember(id) { mutableStateOf(false) }
    var actionMenu by remember(id) { mutableStateOf(false) }
    // A11 V1：长按标题栏左侧拖柄上下拖，按行高换算目标块位置。
    var dragOffset by remember(id) { mutableStateOf(0f) }
    var dragging by remember(id) { mutableStateOf(false) }
    var rowHeight by remember(id) { mutableStateOf(1f) }
    // D5 V2：块级语义——标题可朗读为标题，类型/层级进 stateDescription，块导航做成自定义动作。
    val typeLabel = stringResource(BlockTypes.label(type))
    val stateText = if (type == "heading") {
        stringResource(R.string.editor_a11y_heading_block, typeLabel, block.level())
    } else {
        stringResource(R.string.editor_a11y_block_type, typeLabel)
    }
    val prevLabel = stringResource(R.string.editor_a11y_prev_block)
    val nextLabel = stringResource(R.string.editor_a11y_next_block)
    val deleteLabel = stringResource(R.string.editor_delete_block)
    val actions = buildList {
        prevId?.let { target -> add(CustomAccessibilityAction(prevLabel) { onJumpBlock(target); true }) }
        nextId?.let { target -> add(CustomAccessibilityAction(nextLabel) { onJumpBlock(target); true }) }
        add(CustomAccessibilityAction(deleteLabel) { onDelete(id); true })
    }

    Column(
        modifier = Modifier
            .fillMaxWidth()
            .onGloballyPositioned { coordinates ->
                rowHeight = coordinates.size.height.toFloat().coerceAtLeast(1f)
            }
            .graphicsLayer {
                translationY = dragOffset
                alpha = if (dragging) 0.7f else 1f
            }
            .semantics {
                stateDescription = stateText
                if (type == "heading") heading()
                customActions = actions
            }
    ) {
        Row(
            modifier = Modifier.fillMaxWidth(),
            verticalAlignment = Alignment.CenterVertically
        ) {
            if (selectionMode) {
                Checkbox(
                    checked = selected,
                    onCheckedChange = { onToggleSelect(id) },
                    modifier = Modifier.size(48.dp).testTag("block_select_" + id)
                )
            }
            Box(
                modifier = Modifier
                    .size(48.dp)
                    .pointerInput(id, index, blockCount) {
                        detectDragGesturesAfterLongPress(
                            onDragStart = {
                                dragging = true
                                dragOffset = 0f
                            },
                            onDragEnd = {
                                val delta = kotlin.math.round(dragOffset / rowHeight).toInt()
                                val target = (index + delta).coerceIn(0, blockCount - 1)
                                dragging = false
                                dragOffset = 0f
                                if (target != index) onMove(id, target)
                            },
                            onDragCancel = {
                                dragging = false
                                dragOffset = 0f
                            },
                            onDrag = { change, amount ->
                                change.consume()
                                dragOffset += amount.y
                            }
                        )
                    }
                    .testTag("block_drag_" + id),
                contentAlignment = Alignment.Center
            ) {
                Icon(
                    Icons.Filled.Menu,
                    contentDescription = stringResource(R.string.editor_drag_handle)
                )
            }
            Box {
                TextButton(
                    onClick = { typeMenu = true },
                    modifier = Modifier.heightIn(min = 48.dp)
                ) {
                    Text(
                        stringResource(BlockTypes.label(type)),
                        style = NfType.label
                    )
                }
                DropdownMenu(expanded = typeMenu, onDismissRequest = { typeMenu = false }) {
                    BlockTypes.ALL.forEach { candidate ->
                        DropdownMenuItem(
                            text = { Text(stringResource(BlockTypes.label(candidate))) },
                            onClick = {
                                typeMenu = false
                                if (candidate != type) onChangeType(id, candidate)
                            }
                        )
                    }
                }
            }
            if (type == "heading") {
                val level = block.level()
                var levelMenu by remember(id) { mutableStateOf(false) }
                Box {
                    TextButton(
                        onClick = { levelMenu = true },
                        modifier = Modifier.heightIn(min = 48.dp)
                    ) {
                        Text(stringResource(R.string.editor_heading_level, level), style = NfType.label)
                    }
                    DropdownMenu(expanded = levelMenu, onDismissRequest = { levelMenu = false }) {
                        (1..6).forEach { candidate ->
                            DropdownMenuItem(
                                text = { Text(stringResource(R.string.editor_heading_level, candidate)) },
                                onClick = {
                                    levelMenu = false
                                    if (candidate != level) onSetLevel(id, candidate)
                                }
                            )
                        }
                    }
                }
            }
            Spacer(Modifier.weight(1f))
            Box {
                IconButton(
                    onClick = { actionMenu = true },
                    modifier = Modifier.size(48.dp)
                ) {
                    Icon(
                        Icons.Filled.MoreVert,
                        contentDescription = stringResource(R.string.editor_block_actions)
                    )
                }
                DropdownMenu(expanded = actionMenu, onDismissRequest = { actionMenu = false }) {
                    DropdownMenuItem(
                        text = { Text(stringResource(R.string.editor_move_up)) },
                        enabled = index > 0,
                        onClick = { actionMenu = false; onMove(id, index - 1) }
                    )
                    DropdownMenuItem(
                        text = { Text(stringResource(R.string.editor_move_down)) },
                        enabled = index < blockCount - 1,
                        onClick = { actionMenu = false; onMove(id, index + 1) }
                    )
                    DropdownMenuItem(
                        text = { Text(stringResource(R.string.editor_rewrite_block)) },
                        onClick = { actionMenu = false; onRewriteRequest(id) }
                    )
                    DropdownMenuItem(
                        text = { Text(stringResource(R.string.editor_insert_above)) },
                        onClick = { actionMenu = false; onInsert("paragraph", index) }
                    )
                    DropdownMenuItem(
                        text = { Text(stringResource(R.string.editor_insert_below)) },
                        onClick = { actionMenu = false; onInsert("paragraph", index + 1) }
                    )
                    DropdownMenuItem(
                        text = { Text(stringResource(R.string.editor_delete_block)) },
                        enabled = blockCount > 1,
                        onClick = { actionMenu = false; onDelete(id) }
                    )
                }
            }
        }
        if (type == "divider") {
            val dividerLabel = stringResource(R.string.block_type_divider)
            HorizontalDivider(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(vertical = NfSpacing.s)
                    .semantics { contentDescription = dividerLabel }
            )
        } else if (type == "table" && MarkdownTable.parse(text) != null) {
            val grid = MarkdownTable.parse(text)!!
            TableBlockEditor(
                grid = grid,
                onChange = { next -> onTextChange(id, MarkdownTable.render(next)) }
            )
        } else {
            val hint = when (type) {
                "code" -> stringResource(R.string.editor_hint_code)
                "table" -> stringResource(R.string.editor_hint_table)
                "image" -> stringResource(R.string.editor_hint_image)
                "math" -> stringResource(R.string.editor_hint_math)
                "diagram" -> stringResource(R.string.editor_hint_diagram)
                else -> null
            }
            var fieldValue by remember(id) {
                mutableStateOf(TextFieldValue(text, TextRange(text.length)))
            }
            androidx.compose.runtime.LaunchedEffect(text) {
                // A4 IME 保护：组合输入期间不用外部文本回写打断选区/候选。
                if (fieldValue.composition != null) return@LaunchedEffect
                if (text != fieldValue.text) {
                    val start = fieldValue.selection.start.coerceIn(0, text.length)
                    val end = fieldValue.selection.end.coerceIn(0, text.length)
                    fieldValue = TextFieldValue(text, TextRange(start, end))
                }
            }
            Box {
                OutlinedTextField(
                    value = fieldValue,
                    onValueChange = { next ->
                        // A4 粘贴拆分：空块粘贴多段 Markdown → 拆成多块（回调由宿主落盘）。
                        val pasted = if (next.composition == null && text.isEmpty() &&
                            next.text.contains("\n\n")
                        ) {
                            dev.ninfenz.mobile.data.BlockPaste.split(next.text)
                        } else {
                            emptyList()
                        }
                        if (pasted.isNotEmpty()) {
                            fieldValue = TextFieldValue("", TextRange(0))
                            onPasteBlocks(id, pasted)
                        } else {
                            // A4 输入规则：组合态不触发；仅“标记刚敲完”的一瞬转块。
                            val rule = if (next.composition == null && next.selection.collapsed &&
                                next.text != text
                            ) {
                                dev.ninfenz.mobile.data.MarkdownInputRules
                                    .apply(next.text, next.selection.end)
                            } else {
                                null
                            }
                            if (rule != null) {
                                rule.headingLevel?.let { level -> onSetLevel(id, level) }
                                onChangeType(id, rule.type)
                                val stripped = TextFieldValue(rule.text, TextRange(rule.cursor))
                                fieldValue = stripped
                                onTextChange(id, rule.text)
                            } else {
                                fieldValue = next
                                if (next.text != text) onTextChange(id, next.text)
                                if (next.composition == null) {
                                    CapturedSelection.of(id, next.text, next.selection.start, next.selection.end)
                                        ?.let(onSelectionCaptured)
                                }
                            }
                        }
                    },
                    modifier = Modifier
                        .fillMaxWidth()
                        .testTag("block_text_$id")
                        .onFocusChanged { focus ->
                            if (focus.isFocused) onBeginEdit(id) else onEndEdit()
                        }
                        .onPreviewKeyEvent { event ->
                            val native = event.nativeKeyEvent
                            if (native.action != android.view.KeyEvent.ACTION_DOWN) {
                                return@onPreviewKeyEvent false
                            }
                            when (native.keyCode) {
                                android.view.KeyEvent.KEYCODE_ENTER -> {
                                    if (type != "code" && fieldValue.selection.collapsed &&
                                        fieldValue.selection.start == fieldValue.text.length
                                    ) {
                                        // A4 回车分块：末尾回车 → 下方新段落，不吞进同块。
                                        onInsert("paragraph", index + 1)
                                        true
                                    } else {
                                        false
                                    }
                                }

                                else -> false
                            }
                        },
                    textStyle = styleFor(type),
                    placeholder = hint?.let { { Text(it) } },
                    minLines = minLinesFor(type),
                    maxLines = Int.MAX_VALUE,
                    singleLine = type == "heading",
                    keyboardOptions = KeyboardOptions(
                        imeAction = if (type == "heading") ImeAction.Done else ImeAction.Default
                    ),
                    shape = MaterialTheme.shapes.medium
                )
                DropdownMenu(
                    expanded = text == "/",
                    onDismissRequest = { onTextChange(id, "") }
                ) {
                    BlockTypes.ALL.forEach { candidate ->
                        DropdownMenuItem(
                            text = { Text(stringResource(BlockTypes.label(candidate))) },
                            onClick = { onSlash(id, candidate) }
                        )
                    }
                }
            }
            val inlineAllowed = type !in setOf("code", "table", "math", "diagram", "image", "divider")
            if (inlineAllowed && !fieldValue.selection.collapsed) {
                Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                    TextButton(
                        onClick = {
                            val edit = dev.ninfenz.mobile.data.MarkdownInline.toggle(
                                fieldValue.text,
                                fieldValue.selection.start,
                                fieldValue.selection.end,
                                dev.ninfenz.mobile.data.MarkdownInline.BOLD
                            )
                            if (edit != null) {
                                fieldValue = TextFieldValue(
                                    edit.text,
                                    TextRange(edit.selectionStart, edit.selectionEnd)
                                )
                                onTextChange(id, edit.text)
                            }
                        },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("inline_bold")
                    ) { Text(stringResource(R.string.editor_inline_bold)) }
                    TextButton(
                        onClick = {
                            val edit = dev.ninfenz.mobile.data.MarkdownInline.toggle(
                                fieldValue.text,
                                fieldValue.selection.start,
                                fieldValue.selection.end,
                                dev.ninfenz.mobile.data.MarkdownInline.ITALIC
                            )
                            if (edit != null) {
                                fieldValue = TextFieldValue(
                                    edit.text,
                                    TextRange(edit.selectionStart, edit.selectionEnd)
                                )
                                onTextChange(id, edit.text)
                            }
                        },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("inline_italic")
                    ) { Text(stringResource(R.string.editor_inline_italic)) }
                    TextButton(
                        onClick = {
                            val edit = dev.ninfenz.mobile.data.MarkdownInline.toggle(
                                fieldValue.text,
                                fieldValue.selection.start,
                                fieldValue.selection.end,
                                dev.ninfenz.mobile.data.MarkdownInline.CODE
                            )
                            if (edit != null) {
                                fieldValue = TextFieldValue(
                                    edit.text,
                                    TextRange(edit.selectionStart, edit.selectionEnd)
                                )
                                onTextChange(id, edit.text)
                            }
                        },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("inline_code")
                    ) { Text(stringResource(R.string.editor_inline_code)) }
                    TextButton(
                        onClick = {
                            // 插入 [文本](url) 并把占位 url 选中，直接覆盖输入；不弹窗，少一次打断。
                            val edit = dev.ninfenz.mobile.data.MarkdownInline.link(
                                fieldValue.text,
                                fieldValue.selection.start,
                                fieldValue.selection.end,
                                "url"
                            )
                            if (edit != null) {
                                val urlStart = edit.text.lastIndexOf("(url)") + 1
                                fieldValue = TextFieldValue(
                                    edit.text,
                                    TextRange(urlStart, urlStart + 3)
                                )
                                onTextChange(id, edit.text)
                            }
                        },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("inline_link")
                    ) { Text(stringResource(R.string.editor_inline_link)) }
                    val selected = CapturedSelection.of(
                        id,
                        fieldValue.text,
                        fieldValue.selection.start,
                        fieldValue.selection.end
                    )
                    TextButton(
                        onClick = { selected?.let(onAgentSelection) },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("inline_agent")
                    ) { Text(stringResource(R.string.agent_title)) }
                }
            }
            if (type == "image") {
                TextButton(
                    onClick = { onPickImage(id) },
                    modifier = Modifier.heightIn(min = 48.dp).testTag("image_pick_$id")
                ) { Text(stringResource(R.string.image_pick)) }
            }
            if (type == "table") {
                Text(
                    stringResource(R.string.table_fallback_hint),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
        }
        if (type != "divider") {
            // A7 写作提示：输入停顿 250ms 后再算，避免每键扫描术语表。
            var debouncedText by remember(id) { mutableStateOf(text) }
            androidx.compose.runtime.LaunchedEffect(text) {
                kotlinx.coroutines.delay(250)
                debouncedText = text
            }
            val hints = remember(debouncedText, type, banned, styleProfile) {
                if (styleProfile != null) {
                    dev.ninfenz.mobile.data.StyleHints.forBlock(type, debouncedText, styleProfile)
                } else {
                    banned.filter { it.isNotBlank() && debouncedText.contains(it, ignoreCase = true) }
                        .map { dev.ninfenz.mobile.data.StyleHint(it) }
                }
            }
            if (hints.isNotEmpty()) {
                val text = hints.joinToString("、") { hint ->
                    hint.canonical?.let { hint.term + "→" + it } ?: hint.term
                }
                Text(
                    stringResource(R.string.editor_style_hints, text),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.error,
                    modifier = Modifier.testTag("block_style_hint_$id")
                )
            }
            val advice = remember(debouncedText, type, styleProfile) {
                dev.ninfenz.mobile.data.StyleAdviceHints.forBlock(type, debouncedText, styleProfile)
            }
            advice.forEach { item ->
                Text(
                    if (item.kind == "person") {
                        stringResource(R.string.editor_advice_person, item.expected, item.detected)
                    } else {
                        stringResource(R.string.editor_advice_tone)
                    },
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.error,
                    modifier = Modifier.testTag("block_style_advice_$id")
                )
            }
        }
        if (type != "divider" && nearDuplicateOf != null) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    stringResource(R.string.editor_near_duplicate_hint, nearDuplicateOf),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.weight(1f).testTag("editor_near_duplicate_" + block.blockId())
                )
                TextButton(
                    onClick = { onJumpBlock(nearDuplicateOf) },
                    modifier = Modifier.heightIn(min = 48.dp).testTag("block_near_duplicate_jump_" + block.blockId())
                ) { Text(stringResource(R.string.editor_jump)) }
            }
        }
        if (type != "divider" && duplicateOf != null) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    stringResource(R.string.editor_duplicate_hint, duplicateOf),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.error,
                    modifier = Modifier.weight(1f).testTag("block_duplicate_$id")
                )
                TextButton(
                    onClick = { onJumpBlock(duplicateOf) },
                    modifier = Modifier.heightIn(min = 48.dp).testTag("block_duplicate_jump_$id")
                ) { Text(stringResource(R.string.editor_jump)) }
            }
        }
    }
}

private fun styleFor(type: String) = when (type) {
    "heading" -> NfType.sectionTitle
    "code", "table", "math", "diagram" -> NfType.mono
    "quote" -> NfType.bodyLong
    else -> NfType.body
}

private fun minLinesFor(type: String) = when (type) {
    "code", "table" -> 3
    "heading" -> 1
    else -> 2
}
