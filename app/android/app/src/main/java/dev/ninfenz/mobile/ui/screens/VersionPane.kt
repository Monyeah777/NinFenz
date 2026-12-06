package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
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
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.DiffChange
import dev.ninfenz.mobile.data.DraftDiff
import dev.ninfenz.mobile.data.DraftVersion
import dev.ninfenz.mobile.data.MergeResult
import dev.ninfenz.mobile.ui.components.CardBox
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

/**
 * A9 版本面板：保存快照、对比任意版本、恢复（恢复前自动存当前）、三路合并。
 * diff / merge 都由 core 计算；合并产物是新草稿，当前草稿不被覆盖。
 */
@Composable
internal fun VersionPane(
    versions: List<DraftVersion>,
    diff: DraftDiff?,
    diffTarget: String?,
    notice: String?,
    error: String?,
    onSave: () -> Unit,
    onDiff: (String) -> Unit,
    onRestore: (String) -> Unit,
    merge: MergeResult? = null,
    mergeBusy: Boolean = false,
    mergeError: String? = null,
    onMerge: (oursId: String?, baseId: String, theirsId: String) -> Unit = { _, _, _ -> },
    onOpenMerged: (String) -> Unit = {},
    onClearMerge: () -> Unit = {},
    mergeReplayNote: String? = null,
    onReplayMerge: (() -> Unit)? = null,
    onBranch: ((String) -> Unit)? = null,
    commands: List<dev.ninfenz.mobile.data.DraftEditorSession.CommandPoint> = emptyList(),
    onTravel: ((Int) -> Unit)? = null,
    onRename: (String, String) -> Unit = { _, _ -> },
    onResolveConflict: (String, Boolean) -> Unit = { _, _ -> },
    pairDiff: DraftDiff? = null,
    pairTitle: String? = null,
    onDiffPair: (String, String) -> Unit = { _, _ -> },
    onClearPair: () -> Unit = {},
    /** A9：从 diff 行跳到该块编辑器（最小“diff 内编辑”路径）。 */
    onEditBlock: ((String) -> Unit)? = null,
    /** A4：时间旅行前的差异预览（不恢复，只看会发生什么）。 */
    commandPreview: String? = null,
    onPreviewCommand: ((Int) -> Unit)? = null
) {
    var mergeBase by remember { mutableStateOf<DraftVersion?>(null) }
    var mergeOurs by remember { mutableStateOf<String?>(null) }
    var renaming by remember { mutableStateOf<String?>(null) }
    var renameDraft by remember { mutableStateOf("") }
    var sideBySide by remember { mutableStateOf(false) }
    var pairSideBySide by remember { mutableStateOf(false) }
    var pairA by remember { mutableStateOf<DraftVersion?>(null) }
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = NfSpacing.page, vertical = NfSpacing.m)
            .testTag("version_pane"),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
    ) {
        Text(stringResource(R.string.versions_hint), style = NfType.meta)
        Button(
            onClick = onSave,
            modifier = Modifier.fillMaxWidth().height(48.dp)
        ) { Text(stringResource(R.string.versions_save)) }
        error?.let { Notice(it, Tone.ERROR) }
        notice?.let { Notice(it, Tone.INFO) }
        mergeError?.let { Notice(it, Tone.ERROR) }
        merge?.let { result ->
            MergeCard(
                result = result,
                onOpen = { onOpenMerged(result.draftId) },
                onClose = onClearMerge,
                onResolveConflict = onResolveConflict,
                replayNote = mergeReplayNote,
                onReplay = onReplayMerge
            )
        }
        pairDiff?.let { pd ->
            CardBox(title = pairTitle ?: stringResource(R.string.versions_pair_fallback_title)) {
                Text(
                    stringResource(
                        R.string.versions_diff_summary,
                        pd.added, pd.removed, pd.changed, pd.moved
                    ),
                    style = NfType.meta
                )
                TextButton(
                    onClick = { pairSideBySide = !pairSideBySide },
                    modifier = Modifier.heightIn(min = 48.dp).testTag("pair_diff_mode")
                ) {
                    Text(
                        stringResource(
                            if (pairSideBySide) R.string.versions_side_by_side_off
                            else R.string.versions_side_by_side
                        )
                    )
                }
                DiffRows(pd.changes, pairSideBySide, "pair_diff_row_", onEditBlock = onEditBlock)
                TextButton(
                    onClick = onClearPair,
                    modifier = Modifier.heightIn(min = 48.dp).testTag("versions_pair_close")
                ) { Text(stringResource(R.string.versions_pair_close)) }
            }
        }
        if (commands.isNotEmpty() && onTravel != null) {
            CardBox(title = stringResource(R.string.versions_time_travel_title)) {
                Text(
                    stringResource(R.string.versions_time_travel_hint),
                    style = NfType.meta,
                    modifier = Modifier.testTag("versions_time_travel_title")
                )
                commands.takeLast(8).reversed().forEach { point ->
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        TextButton(
                            onClick = { onTravel(point.index) },
                            modifier = Modifier.weight(1f).heightIn(min = 48.dp)
                                .testTag("time_travel_" + point.index)
                        ) {
                            Text(
                                stringResource(R.string.versions_time_travel_point, point.seq, point.blocks)
                            )
                        }
                        if (onPreviewCommand != null) {
                            TextButton(
                                onClick = { onPreviewCommand.invoke(point.index) },
                                modifier = Modifier.heightIn(min = 48.dp)
                                    .testTag("time_travel_preview_" + point.index)
                            ) { Text(stringResource(R.string.versions_time_travel_preview)) }
                        }
                    }
                }
                commandPreview?.let {
                    Text(it, style = NfType.meta, modifier = Modifier.testTag("time_travel_preview"))
                }
            }
        }
        if (versions.isEmpty()) {
            Text(
                stringResource(R.string.versions_empty),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            return@Column
        }
        if (versions.size < 2) {
            Text(
                stringResource(R.string.versions_merge_need_two),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        }
        versions.asReversed().forEach { version ->
            Column(modifier = Modifier.fillMaxWidth().testTag("version_${version.id}")) {
                Text(version.label, style = NfType.itemTitle)
                if (renaming == version.id) {
                    OutlinedTextField(
                        value = renameDraft,
                        singleLine = true,
                        label = { Text(stringResource(R.string.versions_rename_label)) },
                        onValueChange = { renameDraft = it },
                        modifier = Modifier.fillMaxWidth().testTag("version_label_input")
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                        TextButton(
                            onClick = {
                                onRename(version.id, renameDraft)
                                renaming = null
                            }
                        ) { Text(stringResource(R.string.versions_rename_save)) }
                        TextButton(onClick = { renaming = null }) {
                            Text(stringResource(android.R.string.cancel))
                        }
                    }
                }
                Text(
                    stringResource(
                        R.string.versions_blocks,
                        version.blocks,
                        version.digest.take(8)
                    ) + " · " + version.id,
                    style = NfType.meta
                )
                Row(verticalAlignment = Alignment.CenterVertically) {
                    if (renaming != version.id) {
                        TextButton(
                            onClick = {
                                renaming = version.id
                                renameDraft = version.label
                            },
                            modifier = Modifier.heightIn(min = 48.dp)
                        ) { Text(stringResource(R.string.versions_rename)) }
                    }
                    TextButton(
                        onClick = { onDiff(version.id) },
                        modifier = Modifier.heightIn(min = 48.dp)
                    ) { Text(stringResource(R.string.versions_diff)) }
                    val base = pairA
                    when {
                        base == null -> TextButton(
                            onClick = { pairA = version },
                            modifier = Modifier.heightIn(min = 48.dp)
                                .testTag("versions_pair_start_" + version.id)
                        ) { Text(stringResource(R.string.versions_pair_start)) }
                        base.id == version.id -> Text(
                            stringResource(R.string.versions_pair_picked),
                            style = NfType.meta,
                            color = MaterialTheme.colorScheme.primary
                        )
                        else -> TextButton(
                            onClick = {
                                onDiffPair(base.id, version.id)
                                pairA = null
                            },
                            modifier = Modifier.heightIn(min = 48.dp)
                                .testTag("versions_pair_compare_" + version.id)
                        ) { Text(stringResource(R.string.versions_pair_compare)) }
                    }
                    TextButton(
                        onClick = { onRestore(version.id) },
                        modifier = Modifier.heightIn(min = 48.dp)
                    ) { Text(stringResource(R.string.versions_restore)) }
                    onBranch?.let { branch ->
                        TextButton(
                            onClick = { branch(version.id) },
                            modifier = Modifier.heightIn(min = 48.dp)
                                .testTag("versions_branch_" + version.id)
                        ) { Text(stringResource(R.string.versions_branch)) }
                    }
                    if (versions.size >= 2) {
                        TextButton(
                            enabled = !mergeBusy,
                            onClick = { mergeBase = version; mergeOurs = null },
                            modifier = Modifier.heightIn(min = 48.dp)
                        ) { Text(stringResource(R.string.versions_merge)) }
                    }
                }
                if (diff != null && diffTarget == version.id) {
                    Text(
                        stringResource(
                            R.string.versions_diff_summary,
                            diff.added, diff.removed, diff.changed, diff.moved
                        ),
                        style = NfType.meta
                    )
                    TextButton(
                        onClick = { sideBySide = !sideBySide },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("versions_diff_mode")
                    ) {
                        Text(
                            stringResource(
                                if (sideBySide) R.string.versions_side_by_side_off
                                else R.string.versions_side_by_side
                            )
                        )
                    }
                    var diffFilter by remember { mutableStateOf<String?>(null) }
                    var showAllDiff by remember { mutableStateOf(false) }
                    val filteredChanges = diff.filtered(diffFilter)
                    Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                        listOf(
                            null to R.string.versions_filter_all,
                            "added" to R.string.versions_filter_added,
                            "removed" to R.string.versions_filter_removed,
                            "changed" to R.string.versions_filter_changed,
                            "moved" to R.string.versions_filter_moved
                        ).forEach { (value, label) ->
                            TextButton(
                                onClick = { diffFilter = value; showAllDiff = false },
                                modifier = Modifier.heightIn(min = 48.dp)
                                    .testTag("version_filter_" + (value ?: "all"))
                            ) {
                                Text(
                                    stringResource(label),
                                    style = if (diffFilter == value) NfType.label else NfType.meta
                                )
                            }
                        }
                    }
                    DiffRows(
                        filteredChanges,
                        sideBySide,
                        "diff_pair_",
                        limit = if (showAllDiff || diffFilter != null) Int.MAX_VALUE else 8,
                        onEditBlock = onEditBlock
                    )
                    if (diffFilter == null && filteredChanges.size > 8) {
                        TextButton(
                            onClick = { showAllDiff = !showAllDiff },
                            modifier = Modifier.heightIn(min = 48.dp).testTag("version_diff_toggle")
                        ) {
                            Text(
                                stringResource(
                                    if (showAllDiff) R.string.versions_diff_collapse
                                    else R.string.versions_diff_expand,
                                    filteredChanges.size
                                )
                            )
                        }
                    }
                }
            }
        }
    }

    mergeBase?.let { base ->
        var oursMenu by remember { mutableStateOf(false) }
        val candidates = versions.filter { it.id != base.id && it.id != mergeOurs }
        AlertDialog(
            onDismissRequest = { mergeBase = null },
            title = { Text(stringResource(R.string.versions_merge_title)) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                    Text(stringResource(R.string.versions_merge_hint, base.id), style = NfType.meta)
                    Box {
                        OutlinedButton(
                            onClick = { oursMenu = true },
                            modifier = Modifier.heightIn(min = 48.dp).testTag("versions_merge_ours")
                        ) {
                            Text(
                                stringResource(
                                    R.string.versions_merge_ours,
                                    mergeOurs ?: stringResource(R.string.versions_merge_ours_current)
                                )
                            )
                        }
                        DropdownMenu(expanded = oursMenu, onDismissRequest = { oursMenu = false }) {
                            DropdownMenuItem(
                                text = { Text(stringResource(R.string.versions_merge_ours_current)) },
                                onClick = { mergeOurs = null; oursMenu = false }
                            )
                            versions.filter { it.id != base.id }.forEach { candidate ->
                                DropdownMenuItem(
                                    text = { Text(candidate.id) },
                                    onClick = { mergeOurs = candidate.id; oursMenu = false }
                                )
                            }
                        }
                    }
                    if (candidates.isEmpty()) {
                        Text(stringResource(R.string.versions_merge_no_theirs), style = NfType.meta)
                    }
                    candidates.forEach { other ->
                        Button(
                            enabled = !mergeBusy,
                            onClick = {
                                mergeBase = null
                                onMerge(mergeOurs, base.id, other.id)
                            }
                        ) { Text(other.id) }
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = { mergeBase = null }) {
                    Text(stringResource(android.R.string.cancel))
                }
            }
        )
    }
}

@Composable
private fun MergeCard(
    result: MergeResult,
    onOpen: () -> Unit,
    onClose: () -> Unit,
    onResolveConflict: (String, Boolean) -> Unit = { _, _ -> },
    replayNote: String? = null,
    onReplay: (() -> Unit)? = null
) {
    CardBox(title = stringResource(R.string.versions_merge_result, result.draftId)) {
        Text(
            stringResource(
                R.string.versions_merge_stats,
                result.blocks,
                result.adoptedFromTheirs,
                result.keptFromOurs,
                result.conflicts.size
            ),
            style = NfType.meta
        )
        val graph = dev.ninfenz.mobile.data.ConflictGraph.build(result.conflicts)
        if (graph.nodes.isNotEmpty()) {
            Text(
                stringResource(R.string.versions_conflict_graph, graph.nodes.size, graph.edges.size),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.testTag("versions_conflict_graph")
            )
        }
        if (onReplay != null) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                TextButton(
                    onClick = onReplay,
                    modifier = Modifier.heightIn(min = 48.dp).testTag("versions_replay")
                ) { Text(stringResource(R.string.versions_replay)) }
                replayNote?.let {
                    Text(it, style = NfType.meta, color = MaterialTheme.colorScheme.primary)
                }
            }
        }
        result.conflicts.take(5).forEach { conflict ->
            Column(modifier = Modifier.fillMaxWidth().testTag("conflict_" + conflict.blockId)) {
                Text(
                    "${conflict.kind} · ${conflict.blockId}",
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                    Text(
                        stringResource(
                            R.string.versions_conflict_ours,
                            (conflict.ours ?: "—").take(24)
                        ),
                        style = NfType.meta
                    )
                    Text(
                        stringResource(
                            R.string.versions_conflict_theirs,
                            (conflict.theirs ?: "—").take(24)
                        ),
                        style = NfType.meta
                    )
                }
                Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                    TextButton(
                        onClick = { onResolveConflict(conflict.blockId, false) },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("conflict_ours_" + conflict.blockId)
                    ) { Text(stringResource(R.string.versions_take_ours)) }
                    TextButton(
                        onClick = { onResolveConflict(conflict.blockId, true) },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("conflict_theirs_" + conflict.blockId)
                    ) { Text(stringResource(R.string.versions_take_theirs)) }
                }
            }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
            Button(onClick = onOpen) { Text(stringResource(R.string.versions_merge_open)) }
            TextButton(onClick = onClose) { Text(stringResource(R.string.versions_merge_close)) }
        }
    }
}

@Composable
private fun DiffRows(
    changes: List<DiffChange>,
    sideBySide: Boolean,
    rowTagPrefix: String,
    limit: Int = 8,
    onEditBlock: ((String) -> Unit)? = null
) {
    fun open(change: DiffChange) {
        if (onEditBlock != null && change.blockId.isNotBlank()) onEditBlock.invoke(change.blockId)
    }
    if (sideBySide) {
        changes.take(limit).forEach { change ->
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .then(if (onEditBlock != null) Modifier.clickable { open(change) } else Modifier)
                    .testTag(rowTagPrefix + change.blockId),
                horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)
            ) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(stringResource(R.string.versions_before), style = NfType.meta)
                    Text(change.before ?: "—", style = NfType.body)
                }
                Column(modifier = Modifier.weight(1f)) {
                    Text(stringResource(R.string.versions_after), style = NfType.meta)
                    Text(change.after ?: "—", style = NfType.body)
                }
            }
        }
    } else {
        changes.take(limit).forEach { change ->
            val text = change.after ?: change.before ?: ""
            Text(
                "${change.op} · ${change.blockId} · ${text.take(16)}",
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = if (onEditBlock != null) {
                    Modifier.fillMaxWidth().clickable { open(change) }
                } else {
                    Modifier
                }
            )
        }
    }
}
