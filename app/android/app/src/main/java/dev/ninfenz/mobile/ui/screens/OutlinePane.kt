package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectDragGesturesAfterLongPress
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Menu
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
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
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.OutlineItem
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

/**
 * A3 大纲板：章节列表 + 增删拖合并拆分 + 一键应用建议 + 保存。
 *
 * 拖拽用长按手柄（44dp 阈值），同时提供菜单里的上移/下移（键盘与 TalkBack 可达）。
 * 保存由调用方走 core `outline-apply`：按大纲顺序重排正文块并重算 digest。
 */
@Composable
internal fun OutlinePane(
    items: List<OutlineItem>,
    dirty: Boolean,
    busy: Boolean,
    notice: String?,
    error: String?,
    onApplySuggestion: () -> Unit,
    onSave: () -> Unit,
    onMoveUp: (Int) -> Unit,
    onMoveDown: (Int) -> Unit,
    onRename: (Int, String) -> Unit,
    onMerge: (Int) -> Unit,
    onSplit: (Int) -> Unit,
    onDelete: (Int) -> Unit,
    onJump: (String) -> Unit = {},
    coverage: dev.ninfenz.mobile.data.OutlineCoverage? = null,
    balance: Int? = null,
    chapterTemplates: List<Pair<dev.ninfenz.mobile.data.ChapterTemplate, List<String>>> = emptyList(),
    onApplyChapterTemplate: ((List<String>, Int) -> Unit)? = null,
    onApplyStyleToSection: ((Int) -> Unit)? = null,
    lockedIds: Set<String> = emptySet(),
    onToggleLock: (String) -> Unit = {},
) {
    var templateMenu by remember { mutableStateOf(false) }
    if (templateMenu) {
        AlertDialog(
            onDismissRequest = { templateMenu = false },
            title = { Text(stringResource(R.string.outline_chapter_templates)) },
            text = {
                Column(modifier = Modifier.verticalScroll(rememberScrollState())) {
                    chapterTemplates.forEach { (template, titles) ->
                        TextButton(
                            onClick = {
                                templateMenu = false
                                onApplyChapterTemplate?.invoke(titles, template.level)
                            },
                            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                                .testTag("outline_template_" + template.id)
                        ) {
                            Text(
                                stringResource(template.labelRes) + " · " + titles.joinToString(" / "),
                                maxLines = 2
                            )
                        }
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = { templateMenu = false }) { Text(stringResource(R.string.action_close)) }
            }
        )
    }
    var renaming by remember { mutableStateOf<Int?>(null) }
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = NfSpacing.page, vertical = NfSpacing.m)
            .testTag("outline_pane"),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(
                if (dirty) stringResource(R.string.outline_dirty) else stringResource(R.string.outline_saved),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.weight(1f)
            )
            TextButton(onClick = onApplySuggestion, enabled = !busy, modifier = Modifier.heightIn(min = 48.dp)) {
                Text(stringResource(R.string.outline_apply_suggest))
            }
            TextButton(onClick = onSave, enabled = !busy && items.isNotEmpty(), modifier = Modifier.heightIn(min = 48.dp)) {
                Text(stringResource(R.string.outline_save))
            }
        }
        if (busy) CircularProgressIndicator(modifier = Modifier.size(24.dp))
        error?.let { Notice(it, Tone.ERROR) }
        notice?.let { Notice(it, Tone.INFO) }
        if (chapterTemplates.isNotEmpty() && onApplyChapterTemplate != null) {
            TextButton(
                onClick = { templateMenu = true },
                modifier = Modifier.heightIn(min = 48.dp).testTag("outline_templates")
            ) { Text(stringResource(R.string.outline_chapter_templates)) }
        }
        Text(stringResource(R.string.outline_apply_hint), style = NfType.meta)
        Text(
            stringResource(R.string.outline_summary, items.size, items.sumOf { it.blockIds.size }),
            style = NfType.meta,
            color = MaterialTheme.colorScheme.onSurfaceVariant
        )
        coverage?.let { cov ->
            Text(
                stringResource(R.string.outline_coverage, cov.written, cov.total, cov.percent),
                style = NfType.meta,
                color = if (cov.complete) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.testTag("outline_coverage")
            )
            if (cov.weightedPercent != cov.percent) {
                Text(
                    stringResource(R.string.outline_coverage_weighted, cov.weightedPercent),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.testTag("outline_coverage_weighted")
                )
            }
        }
        if (balance != null && items.isNotEmpty()) {
            Text(
                stringResource(R.string.outline_balance, balance),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.testTag("outline_balance")
            )
        }
        if (items.isEmpty()) {
            Text(stringResource(R.string.outline_empty), style = NfType.itemTitle)
            Text(
                stringResource(R.string.outline_empty_hint),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            return@Column
        }
        items.forEachIndexed { index, item ->
            OutlineRow(
                index = index,
                onApplyStyle = onApplyStyleToSection,
                item = item,
                written = coverage?.writtenFlags?.getOrNull(index) == true,
                itemCount = items.size,
                onMoveUp = onMoveUp,
                onMoveDown = onMoveDown,
                onRenameClick = { renaming = index },
                onMerge = onMerge,
                onSplit = onSplit,
                onDelete = onDelete,
                onJump = onJump,
                locked = item.id in lockedIds,
                onToggleLock = { onToggleLock(item.id) },
            )
        }
    }

    renaming?.let { index ->
        val current = items.getOrNull(index)
        if (current == null) {
            renaming = null
        } else {
            RenameDialog(
                initial = current.title,
                onDismiss = { renaming = null },
                onConfirm = { title ->
                    renaming = null
                    onRename(index, title)
                }
            )
        }
    }
}

@Composable
private fun OutlineRow(
    index: Int,
    item: OutlineItem,
    written: Boolean,
    itemCount: Int,
    onMoveUp: (Int) -> Unit,
    onMoveDown: (Int) -> Unit,
    onRenameClick: () -> Unit,
    onMerge: (Int) -> Unit,
    onSplit: (Int) -> Unit,
    onDelete: (Int) -> Unit,
    onJump: (String) -> Unit = {},
    onApplyStyle: ((Int) -> Unit)? = null,
    locked: Boolean = false,
    onToggleLock: () -> Unit = {},
) {
    var menu by remember(item.id) { mutableStateOf(false) }
    val density = LocalDensity.current
    val threshold = with(density) { 44.dp.toPx() }
    var dragged by remember(item.id) { mutableStateOf(0f) }
    val levelLabel = stringResource(R.string.editor_heading_level, item.level)
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 64.dp)
            .semantics { stateDescription = levelLabel }
            .testTag("outline_item_$index"),
        verticalAlignment = Alignment.CenterVertically
    ) {
        Box(
            modifier = Modifier
                .size(48.dp)
                .then(
                    if (locked) Modifier else Modifier.pointerInput(index, itemCount) {
                    detectDragGesturesAfterLongPress(
                        onDragStart = { dragged = 0f },
                        onDragEnd = { dragged = 0f },
                        onDragCancel = { dragged = 0f },
                        onDrag = { change, amount ->
                            change.consume()
                            dragged += amount.y
                            if (dragged > threshold) {
                                onMoveDown(index)
                                dragged = 0f
                            } else if (dragged < -threshold) {
                                onMoveUp(index)
                                dragged = 0f
                            }
                        }
                    )
                }
                ),
            contentAlignment = Alignment.Center
        ) {
            Icon(
                Icons.Filled.Menu,
                contentDescription = stringResource(R.string.outline_move_up) + "/" +
                    stringResource(R.string.outline_move_down)
            )
        }
        Column(
            modifier = Modifier
                .weight(1f)
                .clickable { item.blockIds.firstOrNull()?.let(onJump) }
                .padding(vertical = NfSpacing.xs)
        ) {
            Text(
                (if (written) "✓ " else "○ ") + item.title,
                style = NfType.itemTitle,
                color = if (written) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.onSurfaceVariant
            )
            Text(
                stringResource(R.string.outline_chapter_blocks, item.blockIds.size),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            if (locked) {
                Text(stringResource(R.string.outline_locked), style = NfType.meta)
            }
        }
        IconButton(onClick = { menu = true }, modifier = Modifier.size(48.dp).testTag("outline_menu_$index")) {
            Icon(Icons.Filled.MoreVert, contentDescription = stringResource(R.string.outline_menu))
        }
        DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
            DropdownMenuItem(
                text = { Text(stringResource(if (locked) R.string.outline_unlock else R.string.outline_lock)) },
                onClick = { menu = false; onToggleLock() },
                modifier = Modifier.testTag("outline_lock_$index")
            )
            DropdownMenuItem(
                text = { Text(stringResource(R.string.outline_move_up)) },
                enabled = !locked && index > 0,
                onClick = { menu = false; onMoveUp(index) }
            )
            DropdownMenuItem(
                text = { Text(stringResource(R.string.outline_move_down)) },
                enabled = !locked && index < itemCount - 1,
                onClick = { menu = false; onMoveDown(index) }
            )
            DropdownMenuItem(
                text = { Text(stringResource(R.string.outline_rename)) },
                enabled = !locked,
                onClick = { menu = false; onRenameClick() }
            )
            DropdownMenuItem(
                text = { Text(stringResource(R.string.outline_merge)) },
                enabled = !locked && index < itemCount - 1,
                onClick = { menu = false; onMerge(index) }
            )
            DropdownMenuItem(
                text = { Text(stringResource(R.string.outline_split)) },
                enabled = !locked && item.blockIds.size >= 2,
                onClick = { menu = false; onSplit(index) }
            )
            if (onApplyStyle != null) {
                DropdownMenuItem(
                    text = { Text(stringResource(R.string.outline_apply_style)) },
                    onClick = { menu = false; onApplyStyle.invoke(index) }
                )
            }
            DropdownMenuItem(
                text = { Text(stringResource(R.string.outline_delete)) },
                enabled = !locked,
                onClick = { menu = false; onDelete(index) }
            )
        }
    }
}

@Composable
private fun RenameDialog(initial: String, onDismiss: () -> Unit, onConfirm: (String) -> Unit) {
    var value by remember { mutableStateOf(initial) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(stringResource(R.string.outline_rename_title)) },
        text = {
            OutlinedTextField(
                value = value,
                onValueChange = { value = it },
                singleLine = true,
                modifier = Modifier.fillMaxWidth().testTag("outline_rename_field")
            )
        },
        confirmButton = {
            TextButton(onClick = { onConfirm(value) }, enabled = value.isNotBlank()) {
                Text(stringResource(R.string.action_confirm))
            }
        },
        dismissButton = {
            TextButton(onClick = onDismiss) { Text(stringResource(R.string.action_cancel)) }
        }
    )
}
