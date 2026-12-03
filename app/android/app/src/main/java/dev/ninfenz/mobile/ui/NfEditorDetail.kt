package dev.ninfenz.mobile.ui

import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Edit
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.res.stringResource
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.DraftEditorSession
import dev.ninfenz.mobile.data.DraftStore
import dev.ninfenz.mobile.data.EditorRecoveryStore
import dev.ninfenz.mobile.ui.components.NfEmptyState
import dev.ninfenz.mobile.ui.screens.BlockEditorScreen
import dev.ninfenz.mobile.ui.screens.OutlinePane
import kotlinx.coroutines.launch

/** A4 块编辑器 + A3 大纲板路由：draft → 本地编辑 → core 收敛（自动保存/恢复在 session 内）。 */
@Composable
internal fun NfEditorDetail(host: NfShellHost, draftId: String) {
    val scope = rememberCoroutineScope()
    val session = remember(draftId) {
        DraftEditorSession(
            store = DraftStore(host.context.filesDir),
            recovery = EditorRecoveryStore(host.context.filesDir),
            scope = scope
        ).also { it.open(draftId) }
    }
    DisposableEffect(session) {
        onDispose { session.close() }
    }
    val state by session.state.collectAsState()
    val current = state
    var showOutline by rememberSaveable(draftId) { mutableStateOf(false) }
    var outlineBusy by remember { mutableStateOf(false) }
    var outlineNotice by remember { mutableStateOf<String?>(null) }
    var outlineError by remember { mutableStateOf<String?>(null) }
    val deleteBlocked = stringResource(R.string.outline_delete_blocked)
    val savedText = stringResource(R.string.outline_saved)

    if (current == null) {
        NfEmptyState(
            icon = Icons.Filled.Edit,
            title = stringResource(R.string.editor_empty),
            message = stringResource(R.string.editor_empty_hint),
            actionLabel = stringResource(R.string.action_back),
            onAction = { host.back() }
        )
    } else {
        BlockEditorScreen(
            state = current,
            onBack = {
                scope.launch {
                    if (current.outlineDirty) session.saveOutline() else session.flush()
                    host.back()
                }
            },
            onUndo = { scope.launch { session.undo() } },
            onRedo = { scope.launch { session.redo() } },
            onInsert = { type, index -> session.insertBlock(type, index) },
            onDelete = { id -> session.deleteBlock(id) },
            onMove = { id, target -> session.moveBlock(id, target) },
            onChangeType = { id, type -> session.changeType(id, type) },
            onSetLevel = { id, level -> session.setHeadingLevel(id, level) },
            onSlash = { id, type -> session.slashCommand(id, type) },
            onTextChange = { id, text -> session.setText(id, text) },
            onBeginEdit = { id -> session.beginTextEdit(id) },
            onEndEdit = { session.endTextEdit() },
            showOutline = showOutline,
            onToggleOutline = {
                showOutline = !showOutline
                outlineNotice = null
                outlineError = null
            },
            outlinePane = {
                OutlinePane(
                    items = current.outline,
                    dirty = current.outlineDirty,
                    busy = outlineBusy,
                    notice = outlineNotice,
                    error = outlineError,
                    onApplySuggestion = {
                        scope.launch {
                            outlineBusy = true
                            outlineError = null
                            outlineNotice = null
                            outlineError = session.suggestOutline()
                            outlineBusy = false
                        }
                    },
                    onSave = {
                        scope.launch {
                            outlineBusy = true
                            outlineError = null
                            outlineNotice = null
                            val failed = session.saveOutline()
                            if (failed == null) outlineNotice = savedText else outlineError = failed
                            outlineBusy = false
                        }
                    },
                    onMoveUp = { index -> session.moveOutline(index, -1) },
                    onMoveDown = { index -> session.moveOutline(index, 1) },
                    onRename = { index, title -> session.renameOutline(index, title) },
                    onMerge = { index -> session.mergeOutline(index) },
                    onSplit = { index -> session.splitOutline(index) },
                    onDelete = { index ->
                        if (!session.deleteOutline(index)) {
                            outlineError = deleteBlocked
                        } else {
                            outlineError = null
                            outlineNotice = null
                        }
                    }
                )
            }
        )
    }
}
