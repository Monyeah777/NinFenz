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
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.DraftSummary
import dev.ninfenz.mobile.data.ExportCenter
import dev.ninfenz.mobile.data.ExportHistoryStore
import dev.ninfenz.mobile.data.ExportRun
import dev.ninfenz.mobile.data.exportStats
import dev.ninfenz.mobile.data.JobStore
import dev.ninfenz.mobile.ui.components.CardBox
import dev.ninfenz.mobile.ui.components.EmptyState
import dev.ninfenz.mobile.ui.components.NfScaffold
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing
import java.io.File
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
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
    draftsOverride: List<DraftSummary>? = null,
    recentExports: List<JobStore.Job> = emptyList()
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

            Text(stringResource(R.string.export_recent_title), style = NfType.sectionTitle)
            val recent = remember(recentExports) { recentExportJobs(recentExports) }
            // 两套数据源口径不同（任务记录 vs 文件记录），必须说明，否则用户会以为重复或矛盾。
            if (recent.isNotEmpty()) {
                Text(
                    stringResource(R.string.export_recent_scope_hint),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.testTag("export_recent_scope_hint")
                )
            }
            val stats = remember(recentExports) { exportStats(recentExports) }
            if (stats.total > 0) {
                Text(
                    stringResource(
                        R.string.export_recent_stats,
                        stats.done, stats.total, stats.successRate
                    ),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.testTag("export_recent_stats")
                )
            }
            if (recent.isEmpty()) {
                EmptyState(stringResource(R.string.export_recent_empty))
            }
            recent.forEach { job ->
                CardBox(
                    title = exportTimeLabel(job.id),
                    modifier = Modifier.testTag("recent_export_" + job.id)
                ) {
                    Text(
                        stringResource(exportStateLabel(job.state)),
                        style = NfType.meta,
                        color = if (job.state == "failed") {
                            MaterialTheme.colorScheme.error
                        } else {
                            MaterialTheme.colorScheme.onSurfaceVariant
                        }
                    )
                    jobErrorMessage(job)?.let { message ->
                        Text(
                            message,
                            style = NfType.meta,
                            color = MaterialTheme.colorScheme.error
                        )
                    }
                }
            }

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

/** 只保留 job 型导出任务，按 id 里时间戳倒序，最多 [limit] 条（UI 与测试共用的纯逻辑）。 */
internal fun recentExportJobs(jobs: List<JobStore.Job>, limit: Int = 5): List<JobStore.Job> =
    jobs.filter { it.kind == "export" }
        .sortedByDescending { exportTimestamp(it.id) ?: 0L }
        .take(limit.coerceAtLeast(0))

/** `j_export_<slug>_<millis>` 尾段就是毫秒时间戳；非该形状返回 null。 */
internal fun exportTimestamp(id: String): Long? =
    id.substringAfterLast('_', "").toLongOrNull()

/** 时间戳 → 本地 `MM-dd HH:mm`；解析不出就退回原 id（不编造时间）。 */
internal fun exportTimeLabel(id: String, locale: Locale = Locale.getDefault()): String {
    val ts = exportTimestamp(id) ?: return id
    return SimpleDateFormat("MM-dd HH:mm", locale).format(Date(ts))
}

internal fun exportStateLabel(state: String): Int = when (state) {
    "done" -> R.string.export_state_done
    "failed" -> R.string.export_state_failed
    "running" -> R.string.export_state_running
    "paused" -> R.string.export_state_paused
    else -> R.string.export_state_queued
}

private fun jobErrorMessage(job: JobStore.Job): String? =
    ((job.json["error"] as? kotlinx.serialization.json.JsonObject)
        ?.get("message") as? kotlinx.serialization.json.JsonPrimitive)?.content
        ?.takeIf { it.isNotBlank() }
