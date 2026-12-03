package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.DraftSummary
import dev.ninfenz.mobile.data.ExportCenter
import dev.ninfenz.mobile.data.ExportHistoryStore
import dev.ninfenz.mobile.data.ExportRun
import dev.ninfenz.mobile.ui.components.CardBox
import dev.ninfenz.mobile.ui.components.EmptyState
import dev.ninfenz.mobile.ui.components.NfScaffold
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing
import java.io.File
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * C7 导出中心：草稿 + 交付预设 → 多格式包（core export-preset），历史带来源草稿可一键重导，
 * 失败格式保留原因。入口：我的 → 导出中心。
 */
@Composable
fun ExportCenterScreen(
    filesDir: File,
    onBack: () -> Unit,
    center: ExportCenter? = null,
    draftsOverride: List<DraftSummary>? = null
) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val ops = remember(filesDir) { center ?: ExportCenter(filesDir) }
    var drafts by remember { mutableStateOf(draftsOverride.orEmpty()) }
    var selected by remember { mutableStateOf<DraftSummary?>(null) }
    var preset by remember { mutableStateOf("longform") }
    var run by remember { mutableStateOf<ExportRun?>(null) }
    var history by remember { mutableStateOf<List<ExportHistoryStore.Entry>>(emptyList()) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var notice by remember { mutableStateOf<String?>(null) }
    var draftMenu by remember { mutableStateOf(false) }

    LaunchedEffect(filesDir, draftsOverride) {
        if (draftsOverride == null) {
            drafts = withContext(Dispatchers.IO) { ops.drafts() }
        }
        history = withContext(Dispatchers.IO) { ops.history() }
    }

    fun refreshHistory() {
        history = ops.history()
    }

    fun runExport() {
        val draft = selected ?: return
        scope.launch {
            busy = true
            error = null
            notice = null
            val (result, failed) = ops.run(draft.id, preset)
            run = result
            error = failed
            if (result != null) {
                notice = context.getString(R.string.export_center_done, result.ok, result.failed)
            }
            refreshHistory()
            busy = false
        }
    }

    NfScaffold(title = stringResource(R.string.export_center_title), onBack = onBack) {
        Column(modifier = Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
            Text(stringResource(R.string.export_center_hint), style = NfType.meta)
            error?.let { Notice(it, Tone.ERROR) }
            notice?.let { Notice(it, Tone.INFO) }

            Text(stringResource(R.string.export_center_draft), style = NfType.sectionTitle)
            Box {
                Button(onClick = { draftMenu = true }, enabled = drafts.isNotEmpty() && !busy) {
                    Text(
                        selected?.let { it.title + " · " + it.blockCount } ?: stringResource(
                            if (drafts.isEmpty()) R.string.export_center_no_drafts else R.string.export_center_pick_draft
                        )
                    )
                }
                DropdownMenu(expanded = draftMenu, onDismissRequest = { draftMenu = false }) {
                    drafts.forEach { draft ->
                        DropdownMenuItem(
                            text = { Text(draft.title + " · " + draft.blockCount) },
                            onClick = {
                                draftMenu = false
                                selected = draft
                            }
                        )
                    }
                }
            }

            Text(stringResource(R.string.export_center_preset), style = NfType.sectionTitle)
            Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                ExportCenter.PRESETS.forEach { value ->
                    FilterChip(
                        selected = preset == value,
                        label = { Text(presetLabel(value)) },
                        onClick = { preset = value }
                    )
                }
            }

            Button(
                enabled = !busy && selected != null,
                onClick = { runExport() },
                modifier = Modifier.fillMaxWidth().height(48.dp)
            ) {
                Text(
                    stringResource(if (busy) R.string.export_center_running else R.string.export_center_run)
                )
            }
            if (busy) CircularProgressIndicator(modifier = Modifier.padding(NfSpacing.s))

            run?.let { result -> ExportRunCard(result) }

            Text(stringResource(R.string.export_center_history), style = NfType.sectionTitle)
            if (history.isEmpty()) {
                EmptyState(stringResource(R.string.export_center_history_empty))
            }
            history.forEach { entry ->
                CardBox(title = "${entry.format} · ${entry.name}") {
                    Text(
                        entry.message?.takeIf { it.isNotBlank() } ?: stringResource(R.string.export_center_history_ok),
                        style = NfType.meta,
                        color = if (entry.ok == false) {
                            MaterialTheme.colorScheme.error
                        } else {
                            MaterialTheme.colorScheme.onSurfaceVariant
                        }
                    )
                    Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
                        if (entry.draftId != null) {
                            TextButton(
                                enabled = !busy,
                                onClick = {
                                    scope.launch {
                                        busy = true
                                        error = null
                                        notice = null
                                        val (result, failed) = ops.rerun(entry)
                                        run = result
                                        error = failed
                                        if (result != null) {
                                            notice = context.getString(
                                                R.string.export_center_done, result.ok, result.failed
                                            )
                                        }
                                        refreshHistory()
                                        busy = false
                                    }
                                }
                            ) { Text(stringResource(R.string.export_center_rerun)) }
                        }
                        TextButton(
                            enabled = !busy,
                            onClick = {
                                ops.removeHistory(entry.path)
                                refreshHistory()
                            }
                        ) { Text(stringResource(R.string.export_center_remove)) }
                    }
                }
            }
        }
    }
}

@Composable
private fun ExportRunCard(result: ExportRun) {
    CardBox(title = stringResource(R.string.export_center_result, presetLabel(result.preset))) {
        Text(
            stringResource(R.string.export_center_stats, result.ok, result.failed),
            style = NfType.meta
        )
        result.artifacts.forEach { artifact ->
            val detail = when {
                !artifact.message.isNullOrBlank() -> artifact.message
                artifact.files.isNotEmpty() -> artifact.files.joinToString(", ")
                artifact.exit != null -> "exit ${artifact.exit}"
                else -> ""
            }
            Text(
                stringResource(R.string.export_center_artifact, artifact.format, artifact.status) +
                    if (detail.isBlank()) "" else " · $detail",
                style = NfType.meta,
                color = if (artifact.status == "ok") {
                    MaterialTheme.colorScheme.onSurfaceVariant
                } else {
                    MaterialTheme.colorScheme.error
                }
            )
        }
        if (result.platform.isNotEmpty()) {
            Text(
                stringResource(R.string.export_center_platform, result.platform.joinToString("/")),
                style = NfType.meta
            )
        }
        result.manifest?.let {
            Text(stringResource(R.string.export_center_manifest, it), style = NfType.meta)
        }
    }
}

@Composable
private fun presetLabel(preset: String): String = stringResource(
    when (preset) {
        "report" -> R.string.assembly_preset_report
        "course" -> R.string.assembly_preset_course
        else -> R.string.assembly_preset_longform
    }
)
