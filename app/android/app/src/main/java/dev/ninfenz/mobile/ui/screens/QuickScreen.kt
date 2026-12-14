package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.ClipboardHistoryStore
import dev.ninfenz.mobile.data.DraftSummary
import dev.ninfenz.mobile.data.QuickBrief
import dev.ninfenz.mobile.data.QuickCards
import dev.ninfenz.mobile.data.QuickPhase
import dev.ninfenz.mobile.data.QuickState
import dev.ninfenz.mobile.share.InboxStore
import dev.ninfenz.mobile.share.recentTextMaterials
import dev.ninfenz.mobile.ui.components.CardBox
import dev.ninfenz.mobile.ui.components.MarkdownPreview
import dev.ninfenz.mobile.ui.components.NfScaffold
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

/** Quick：素材 → 草稿 → Markdown；无 AI、离线。路由接线下一波。 */
@Composable
fun QuickScreen(
    state: QuickState,
    onRun: (String) -> Unit,
    onReset: () -> Unit,
    onCancel: () -> Unit = {},
    onRetry: () -> Unit = {},
    onOpenReader: (kotlinx.serialization.json.JsonObject) -> Unit = {},
    onEdit: (kotlinx.serialization.json.JsonObject) -> Unit = {},
    recentDrafts: List<DraftSummary> = emptyList(),
    onOpenDraft: (String) -> Unit = {},
    mode: dev.ninfenz.mobile.data.AppMode = dev.ninfenz.mobile.data.AppMode.QUICK,
    onCycleMode: () -> Unit = {},
    onStartFromSource: () -> Unit = {},
    onStartFromTemplate: () -> Unit = {},
    onRead: () -> Unit = {},
    onPublish: () -> Unit = {},
    onAgent: () -> Unit = {},
    manualMode: Boolean = false,
    cards: QuickCards? = null,
    onOpenProject: (String) -> Unit = {},
    onOpenSpec: (String) -> Unit = {},
    onOpenGraph: () -> Unit = {},
    onOpenModules: () -> Unit = {},
    onOpenAssets: () -> Unit = {},
    onBack: (() -> Unit)? = null,
    onRunMulti: ((List<Pair<String, String>>) -> Unit)? = null,
    onRetryAssemble: (() -> Unit)? = null,
    onRunChapters: ((List<Pair<String, String>>) -> Unit)? = null,
    styles: List<dev.ninfenz.mobile.data.StyleProfile> = emptyList(),
    onRunWithStyle: ((String, dev.ninfenz.mobile.data.StyleProfile?) -> Unit)? = null,
    onRebuild: ((String) -> Unit)? = null,
) {
    var text by rememberSaveable { mutableStateOf("") }
    var multiOpen by rememberSaveable { mutableStateOf(false) }
    var styleId by rememberSaveable { mutableStateOf<String?>(null) }
    var rebuildText by rememberSaveable { mutableStateOf("") }
    val selectedStyle = styles.firstOrNull { it.id == styleId }
    var multiA by rememberSaveable { mutableStateOf("") }
    var multiB by rememberSaveable { mutableStateOf("") }
    val clipboard = LocalClipboardManager.current
    val context = LocalContext.current
    // Paparazzi 快照测试没有真实 filesDir：拿不到就不启用剪贴板历史（不崩）。
    val clipDir = remember { runCatching { context.filesDir }.getOrNull() }
    val clipStore = remember(clipDir) { clipDir?.let { ClipboardHistoryStore(it) } }
    var clipHistory by remember(clipDir) { mutableStateOf(clipStore?.load().orEmpty()) }
    // 收件箱（分享素材）：只读 load()；Paparazzi 无真实 filesDir 时按空收件箱处理（不崩）。
    val inboxDir = remember { runCatching { context.filesDir }.getOrNull() }
    var inboxMaterials by remember(inboxDir) {
        mutableStateOf(inboxDir?.let { recentTextMaterials(InboxStore(it).load()) }.orEmpty())
    }
    var inboxOpen by rememberSaveable { mutableStateOf(false) }
    var clipSkipped by remember { mutableStateOf(false) }
    val inputFocus = remember { FocusRequester() }
    NfScaffold(
        title = stringResource(R.string.quick_title),
        onBack = onBack,
        actions = {
            if (!manualMode) {
                TextButton(
                    onClick = onAgent,
                    modifier = Modifier.heightIn(min = 48.dp).testTag("quick_agent")
                ) { Text(stringResource(R.string.agent_title)) }
            }
            TextButton(onClick = onCycleMode, modifier = Modifier.heightIn(min = 48.dp)) {
                Text(mode.name)
            }
        }
    ) { padding ->
        Column(
            modifier = Modifier
                .fillMaxSize()
                .padding(padding)
                .padding(NfSpacing.page),
            verticalArrangement = Arrangement.spacedBy(NfSpacing.m)
        ) {
            when (state) {
                is QuickState.Idle, is QuickState.Running -> {
                    if (mode == dev.ninfenz.mobile.data.AppMode.QUICK) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)
                        ) {
                            TextButton(
                                onClick = {
                                    text = ""
                                    inputFocus.requestFocus()
                                },
                                modifier = Modifier.weight(1f).heightIn(min = 48.dp)
                            ) { Text(stringResource(R.string.quick_action_write)) }
                            TextButton(
                                onClick = onRead,
                                modifier = Modifier.weight(1f).heightIn(min = 48.dp)
                                    .testTag("quick_action_read")
                            ) { Text(stringResource(R.string.quick_action_read)) }
                            TextButton(
                                onClick = onPublish,
                                modifier = Modifier.weight(1f).heightIn(min = 48.dp)
                                    .testTag("quick_action_publish")
                            ) { Text(stringResource(R.string.quick_action_publish)) }
                        }
                    }
                    Row(
                        modifier = Modifier.fillMaxWidth(),
                        horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)
                    ) {
                        TextButton(
                            onClick = onStartFromSource,
                            modifier = Modifier.heightIn(min = 48.dp)
                        ) { Text(stringResource(R.string.quick_action_source)) }
                        TextButton(
                            onClick = { recentDrafts.firstOrNull()?.let { onOpenDraft(it.id) } },
                            enabled = recentDrafts.isNotEmpty(),
                            modifier = Modifier.heightIn(min = 48.dp)
                        ) { Text(stringResource(R.string.quick_action_continue)) }
                        TextButton(
                            onClick = onStartFromTemplate,
                            modifier = Modifier.heightIn(min = 48.dp).testTag("quick_action_template")
                        ) { Text(stringResource(R.string.home_start_templates)) }
                    }
                    Text(stringResource(R.string.quick_hint), style = NfType.meta)
                    if (manualMode) {
                        Text(stringResource(R.string.quick_manual_note), style = NfType.meta)
                    }
                    OutlinedTextField(
                        value = text,
                        onValueChange = { text = it },
                        modifier = Modifier.fillMaxWidth().focusRequester(inputFocus).testTag("quick_input"),
                        label = { Text(stringResource(R.string.quick_input)) },
                        minLines = 4
                    )
                    val brief = remember(text) { QuickBrief.parse(text) }
                    if (!brief.empty) {
                        Text(brief.summary(), style = NfType.meta, modifier = Modifier.testTag("quick_brief"))
                    }
                    TextButton(
                        onClick = {
                            clipboard.getText()?.text?.let {
                                text = it
                                clipSkipped = ClipboardHistoryStore.isSensitive(it)
                                if (!clipSkipped) clipStore?.record(it)?.let { updated -> clipHistory = updated }
                            }
                        },
                        modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                            .testTag("quick_paste")
                    ) { Text(stringResource(R.string.quick_paste)) }
                    if (clipSkipped) {
                        Text(stringResource(R.string.quick_clip_secret_skipped), style = NfType.meta)
                    }
                    // 生成中不展示取素材入口：Running 态保留既有布局（既有用例按可见区断言）。
                    if (state is QuickState.Idle) {
                        TextButton(
                            onClick = {
                                if (inboxOpen) {
                                    inboxOpen = false
                                } else {
                                    val latest = inboxDir
                                        ?.let { recentTextMaterials(InboxStore(it).load()) }
                                        .orEmpty()
                                    inboxMaterials = latest
                                    inboxOpen = latest.isNotEmpty()
                                }
                            },
                            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                                .testTag("quick_inbox_toggle")
                        ) { Text(stringResource(R.string.quick_inbox_take)) }
                        if (inboxMaterials.isEmpty()) {
                            Text(
                                stringResource(R.string.quick_inbox_empty),
                                style = NfType.meta,
                                modifier = Modifier.testTag("quick_inbox_empty")
                            )
                        } else if (inboxOpen) {
                            inboxMaterials.forEachIndexed { index, material ->
                                TextButton(
                                    onClick = { text = material.text },
                                    modifier = Modifier.fillMaxWidth().testTag("quick_inbox_$index")
                                ) {
                                    Text(
                                        material.text.replace('\n', ' ').take(40),
                                        maxLines = 1,
                                        overflow = TextOverflow.Ellipsis
                                    )
                                }
                            }
                        }
                    }
                    if (clipHistory.isNotEmpty()) {
                        Row(verticalAlignment = androidx.compose.ui.Alignment.CenterVertically) {
                            Text(
                                stringResource(R.string.quick_clip_history),
                                style = NfType.meta,
                                modifier = Modifier.weight(1f)
                            )
                            TextButton(
                                onClick = { clipStore?.clear(); clipHistory = emptyList() },
                                modifier = Modifier.heightIn(min = 48.dp).testTag("quick_clip_clear")
                            ) { Text(stringResource(R.string.quick_clip_clear)) }
                        }
                        clipHistory.take(3).forEachIndexed { index, entry ->
                            TextButton(
                                onClick = { text = entry.text },
                                modifier = Modifier.fillMaxWidth().testTag("quick_clip_$index")
                            ) {
                                Text(
                                    entry.text.replace('\n', ' ').take(40),
                                    maxLines = 1,
                                    overflow = TextOverflow.Ellipsis
                                )
                            }
                        }
                    }
                    if (styles.isNotEmpty() && onRunWithStyle != null) {
                        Row(
                            modifier = Modifier.fillMaxWidth(),
                            horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)
                        ) {
                            FilterChip(
                                selected = styleId == null,
                                onClick = { styleId = null },
                                label = { Text(stringResource(R.string.quick_style_none)) },
                                modifier = Modifier.testTag("quick_style_none")
                            )
                            styles.take(3).forEach { style ->
                                FilterChip(
                                    selected = styleId == style.id,
                                    onClick = { styleId = style.id },
                                    label = { Text(style.name.ifBlank { style.id }, maxLines = 1) },
                                    modifier = Modifier.testTag("quick_style_" + style.id)
                                )
                            }
                        }
                    }
                    Button(
                        onClick = {
                            if (onRunWithStyle != null) onRunWithStyle(text, selectedStyle) else onRun(text)
                        },
                        enabled = text.isNotBlank() && state !is QuickState.Running,
                        modifier = Modifier.fillMaxWidth().height(48.dp)
                    ) { Text(stringResource(if (state is QuickState.Running) R.string.quick_running else R.string.quick_run)) }
                    onRunMulti?.let { runMulti ->
                        TextButton(
                            onClick = { multiOpen = !multiOpen },
                            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                                .testTag("quick_multi_toggle")
                        ) { Text(stringResource(R.string.quick_multi)) }
                        if (multiOpen) {
                            Text(stringResource(R.string.quick_multi_hint), style = NfType.meta)
                            OutlinedTextField(
                                value = multiA,
                                onValueChange = { multiA = it },
                                label = { Text(stringResource(R.string.quick_multi_source, 1)) },
                                modifier = Modifier.fillMaxWidth().testTag("quick_multi_a")
                            )
                            OutlinedTextField(
                                value = multiB,
                                onValueChange = { multiB = it },
                                label = { Text(stringResource(R.string.quick_multi_source, 2)) },
                                modifier = Modifier.fillMaxWidth().testTag("quick_multi_b")
                            )
                            TextButton(
                                enabled = (multiA.isNotBlank() || multiB.isNotBlank()) &&
                                    state !is QuickState.Running,
                                onClick = {
                                    runMulti(
                                        listOfNotNull(
                                            multiA.takeIf { it.isNotBlank() }?.let {
                                                context.getString(R.string.quick_multi_source, 1) to it
                                            },
                                            multiB.takeIf { it.isNotBlank() }?.let {
                                                context.getString(R.string.quick_multi_source, 2) to it
                                            }
                                        )
                                    )
                                },
                                modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                                    .testTag("quick_multi_run")
                            ) { Text(stringResource(R.string.quick_multi_run)) }
                            onRunChapters?.let { runChapters ->
                                TextButton(
                                    enabled = (multiA.isNotBlank() || multiB.isNotBlank()) &&
                                        state !is QuickState.Running,
                                    onClick = {
                                        runChapters(
                                            listOfNotNull(
                                                multiA.takeIf { it.isNotBlank() }?.let {
                                                    context.getString(R.string.quick_multi_source, 1) to it
                                                },
                                                multiB.takeIf { it.isNotBlank() }?.let {
                                                    context.getString(R.string.quick_multi_source, 2) to it
                                                }
                                            )
                                        )
                                    },
                                    modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                                        .testTag("quick_run_chapters")
                                ) { Text(stringResource(R.string.quick_run_chapters)) }
                            }
                        }
                    }
                    if (state is QuickState.Done && onRebuild != null) {
                        OutlinedTextField(
                            value = rebuildText,
                            onValueChange = { rebuildText = it },
                            label = { Text(stringResource(R.string.quick_rebuild_input)) },
                            modifier = Modifier.fillMaxWidth().testTag("quick_rebuild_input")
                        )
                        TextButton(
                            enabled = rebuildText.isNotBlank(),
                            onClick = {
                                onRebuild(rebuildText)
                            },
                            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                                .testTag("quick_rebuild")
                        ) { Text(stringResource(R.string.quick_rebuild)) }
                    }
                    if (state is QuickState.Done && state.incremental != null) {
                        Text(
                            stringResource(
                                R.string.quick_incremental,
                                state.incremental.reused,
                                state.incremental.regenerated,
                                state.incremental.removed
                            ),
                            style = NfType.meta,
                            modifier = Modifier.testTag("quick_incremental")
                        )
                    }
                    if (state is QuickState.Done && state.previewFailed && onRetryAssemble != null) {
                        TextButton(
                            onClick = onRetryAssemble,
                            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                                .testTag("quick_retry_assemble")
                        ) { Text(stringResource(R.string.quick_retry_assemble)) }
                    }
                    if (state is QuickState.Running) {
                        Text(
                            stringResource(phaseLabel(state.phase)),
                            style = NfType.itemTitle,
                            modifier = Modifier.testTag("quick_phase")
                        )
                        CircularProgressIndicator()
                        TextButton(
                            onClick = onCancel,
                            modifier = Modifier.fillMaxWidth().heightIn(min = 48.dp)
                                .testTag("quick_cancel")
                        ) { Text(stringResource(R.string.quick_cancel)) }
                    }
                    if (state !is QuickState.Running && recentDrafts.isNotEmpty()) {
                        RecentDrafts(recentDrafts, onOpenDraft)
                    }
                }
                is QuickState.Done -> {
                    Text(stringResource(R.string.quick_done), style = NfType.meta)
                    state.projectId?.let { projectId ->
                        Text(
                            stringResource(R.string.quick_project_bound, projectId),
                            style = NfType.meta,
                            modifier = Modifier.testTag("quick_project")
                        )
                    }
                    state.envelopeNote?.let { note ->
                        Notice(stringResource(R.string.quick_project_unbound, note), Tone.WARN)
                    }
                    cards?.let {
                        QuickCardsSection(it, onOpenProject, onOpenSpec, onOpenGraph, onOpenModules, onOpenAssets)
                    }
                    if (state.reused) {
                        Notice(stringResource(R.string.quick_reused), Tone.INFO)
                    }
                    if (state.outlineCount > 0) {
                        Text(
                            stringResource(R.string.quick_outline_done, state.outlineCount),
                            style = NfType.itemTitle
                        )
                    }
                    if (state.previewFailed) {
                        Notice(stringResource(R.string.quick_preview_failed), Tone.WARN)
                    } else {
                        MarkdownPreview(markdown = state.markdown, modifier = Modifier.fillMaxWidth())
                    }
                    Button(onClick = { onEdit(state.draft) }, modifier = Modifier.fillMaxWidth().height(48.dp)) {
                        Text(stringResource(R.string.editor_open))
                    }
                    Button(onClick = { onOpenReader(state.draft) }, modifier = Modifier.fillMaxWidth().height(48.dp)) {
                        Text(stringResource(R.string.reader_title))
                    }
                    Button(onClick = onPublish, modifier = Modifier.fillMaxWidth().height(48.dp)) {
                        Text(stringResource(R.string.quick_done_export))
                    }
                    Button(onClick = onReset, modifier = Modifier.fillMaxWidth().height(48.dp)) {
                        Text(stringResource(R.string.quick_again))
                    }
                }
                is QuickState.Failed -> {
                    Text(stringResource(R.string.quick_failed) + "：" + state.message, style = NfType.meta)
                    if (state.draftId != null) {
                        Notice(stringResource(R.string.quick_failed_saved), Tone.INFO)
                        Button(
                            onClick = { onOpenDraft(state.draftId) },
                            modifier = Modifier.fillMaxWidth().height(48.dp)
                        ) { Text(stringResource(R.string.quick_failed_open)) }
                    }
                    Button(
                        onClick = onRetry,
                        enabled = !state.input.isNullOrBlank(),
                        modifier = Modifier.fillMaxWidth().height(48.dp).testTag("quick_retry")
                    ) { Text(stringResource(R.string.quick_retry)) }
                    Button(onClick = onReset, modifier = Modifier.fillMaxWidth().height(48.dp)) {
                        Text(stringResource(R.string.quick_again))
                    }
                }
            }
        }
    }
}

private fun phaseLabel(phase: QuickPhase): Int = when (phase) {
    QuickPhase.CAPTURE -> R.string.quick_phase_capture
    QuickPhase.OUTLINE -> R.string.quick_phase_outline
    QuickPhase.ASSEMBLE -> R.string.quick_phase_assemble
}

@Composable
private fun QuickCardsSection(
    cards: QuickCards,
    onOpenProject: (String) -> Unit,
    onOpenSpec: (String) -> Unit,
    onOpenGraph: () -> Unit,
    onOpenModules: () -> Unit,
    onOpenAssets: () -> Unit
) {
    CardBox(title = stringResource(R.string.quick_cards_title)) {
        QuickCardRow(
            label = stringResource(R.string.quick_card_project),
            meta = stringResource(R.string.quick_card_project_meta, cards.projectTitle),
            action = stringResource(R.string.quick_card_open),
            onClick = { onOpenProject(cards.projectId) }
        )
        QuickCardRow(
            label = stringResource(R.string.quick_card_structure),
            meta = stringResource(R.string.quick_card_structure_meta, cards.sections, cards.specTitle),
            detail = cards.sectionTitles.take(3).joinToString(" · ").ifBlank { null },
            action = stringResource(R.string.quick_card_open_structure),
            onClick = { onOpenSpec(cards.projectId) }
        )
        QuickCardRow(
            label = stringResource(R.string.quick_card_pipeline),
            meta = stringResource(R.string.quick_card_pipeline_meta, cards.steps, cards.modules),
            detail = cards.stepTitles.joinToString(" → ").ifBlank { null },
            action = stringResource(R.string.quick_card_open_pipeline),
            onClick = onOpenGraph
        )
        cards.moduleDetails.take(4).forEach { module ->
            QuickCardRow(
                label = module.title,
                meta = listOfNotNull(module.kind.ifBlank { null }, module.constraint).joinToString(" · "),
                action = stringResource(R.string.quick_card_open),
                onClick = onOpenModules
            )
        }
        QuickCardRow(
            label = stringResource(R.string.quick_card_assets),
            meta = stringResource(R.string.quick_card_assets_meta, cards.assets),
            action = stringResource(R.string.quick_card_open_assets),
            onClick = onOpenAssets
        )
        TextButton(onClick = onOpenModules, modifier = Modifier.heightIn(min = 48.dp)) {
            Text(stringResource(R.string.quick_card_open) + " · " + cards.packId)
        }
    }
}

@Composable
private fun QuickCardRow(
    label: String,
    meta: String,
    detail: String? = null,
    action: String,
    onClick: () -> Unit
) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .heightIn(min = 48.dp)
            .clickable(onClick = onClick)
            .padding(vertical = NfSpacing.xs),
        verticalAlignment = androidx.compose.ui.Alignment.CenterVertically
    ) {
        Column(modifier = Modifier.weight(1f)) {
            Text(label, style = NfType.itemTitle)
            Text(meta, style = NfType.meta, color = MaterialTheme.colorScheme.onSurfaceVariant)
            detail?.let { Text(it, style = NfType.meta, color = MaterialTheme.colorScheme.onSurfaceVariant) }
        }
        Text(action, style = NfType.meta, color = MaterialTheme.colorScheme.primary)
    }
}

@Composable
private fun RecentDrafts(
    drafts: List<DraftSummary>,
    onOpen: (String) -> Unit
) {
    Column(
        modifier = Modifier.fillMaxWidth().padding(top = NfSpacing.s),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.xs)
    ) {
        Text(stringResource(R.string.quick_recent), style = NfType.itemTitle)
        drafts.forEach { draft ->
            Column(
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(min = 48.dp)
                    .clickable { onOpen(draft.id) }
                    .padding(vertical = NfSpacing.s)
            ) {
                Text(
                    draft.title,
                    style = NfType.body,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
                Text(
                    stringResource(R.string.quick_recent_meta, draft.blockCount),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
        }
    }
}
