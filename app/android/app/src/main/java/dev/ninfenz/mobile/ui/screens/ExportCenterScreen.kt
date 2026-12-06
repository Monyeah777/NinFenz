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
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.DraftSummary
import dev.ninfenz.mobile.data.ExportCenter
import dev.ninfenz.mobile.data.ExportHistoryStore
import dev.ninfenz.mobile.data.ExportAudit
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
    var jobList by remember { mutableStateOf(recentExports) }
    var showAll by remember { mutableStateOf(false) }
    var pkg by remember { mutableStateOf(dev.ninfenz.mobile.data.ExportPackage()) }
    var showPackage by remember { mutableStateOf(false) }
    var imageAssets by remember {
        mutableStateOf(emptyList<dev.ninfenz.mobile.data.Asset>())
    }
    var coverMenu by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    var notice by remember { mutableStateOf<String?>(null) }
    var draftMenu by remember { mutableStateOf(false) }

    LaunchedEffect(filesDir, draftsOverride, recentExports) {
        if (draftsOverride == null) {
            drafts = withContext(Dispatchers.IO) { ops.drafts() }
        }
        history = withContext(Dispatchers.IO) { ops.history() }
        imageAssets = withContext(Dispatchers.IO) {
            dev.ninfenz.mobile.data.AssetStore(filesDir).list().filter { it.kind == "image" }
        }
        if (recentExports.isEmpty()) {
            jobList = withContext(Dispatchers.IO) { ops.jobs() }
        }
    }

    fun refreshRecords() {
        history = ops.history()
        jobList = ops.jobs()
    }

    fun rerunEntry(entry: ExportHistoryStore.Entry) {
        scope.launch {
            busy = true
            error = null
            notice = null
            val (result, failed) = ops.rerun(entry)
            run = result
            error = failed
            if (result != null) {
                notice = context.getString(R.string.export_center_done, result.ok, result.failed)
            }
            refreshRecords()
            busy = false
        }
    }

    fun removeEntry(path: String) {
        ops.removeHistory(path)
        refreshRecords()
    }

    fun runExport() {
        val draft = selected ?: return
        scope.launch {
            busy = true
            error = null
            notice = null
            val image = pkg.takeIf { !it.isEmpty }
            val (result, failed) = ops.run(draft.id, preset, image)
            run = result
            error = failed
            if (result != null) {
                notice = context.getString(R.string.export_center_done, result.ok, result.failed)
            }
            refreshRecords()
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

            TextButton(
                onClick = { showPackage = !showPackage },
                modifier = Modifier.heightIn(min = 48.dp).testTag("export_package_toggle")
            ) {
                Text(
                    if (showPackage) {
                        stringResource(R.string.ai_settings_close)
                    } else {
                        stringResource(R.string.export_package_title)
                    }
                )
            }
            if (showPackage) {
                CardBox(title = stringResource(R.string.export_package_title)) {
                    OutlinedTextField(
                        value = pkg.name,
                        onValueChange = { pkg = pkg.copy(name = it) },
                        label = { Text(stringResource(R.string.export_package_name)) },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth().testTag("export_package_name")
                    )
                    OutlinedTextField(
                        value = pkg.author,
                        onValueChange = { pkg = pkg.copy(author = it) },
                        label = { Text(stringResource(R.string.export_package_author)) },
                        singleLine = true,
                        modifier = Modifier.fillMaxWidth().testTag("export_package_author")
                    )
                    OutlinedTextField(
                        value = pkg.description,
                        onValueChange = { pkg = pkg.copy(description = it) },
                        label = { Text(stringResource(R.string.export_package_desc)) },
                        minLines = 2,
                        modifier = Modifier.fillMaxWidth().testTag("export_package_desc")
                    )
                    Box {
                        TextButton(
                            onClick = { coverMenu = true },
                            modifier = Modifier.heightIn(min = 48.dp).testTag("export_package_cover")
                        ) {
                            val coverName = imageAssets.firstOrNull { it.id == pkg.coverAssetId }?.name
                            Text(
                                stringResource(R.string.export_package_cover) + "：" +
                                    (coverName ?: stringResource(R.string.export_package_no_cover))
                            )
                        }
                        DropdownMenu(expanded = coverMenu, onDismissRequest = { coverMenu = false }) {
                            DropdownMenuItem(
                                text = { Text(stringResource(R.string.export_package_no_cover)) },
                                onClick = { coverMenu = false; pkg = pkg.copy(coverAssetId = null) }
                            )
                            imageAssets.forEach { asset ->
                                DropdownMenuItem(
                                    text = { Text(asset.name) },
                                    onClick = { coverMenu = false; pkg = pkg.copy(coverAssetId = asset.id) }
                                )
                            }
                        }
                    }
                    Text(
                        stringResource(R.string.export_package_hint),
                        style = NfType.meta,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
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
            val timeline = remember(jobList, history) {
                dev.ninfenz.mobile.data.ExportTimeline.build(jobList, history)
            }
            if (timeline.isNotEmpty()) {
                Text(
                    stringResource(R.string.export_recent_scope_hint),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.testTag("export_recent_scope_hint")
                )
            }
            val stats = remember(jobList, history) { exportStats(jobList, history) }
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
            if (timeline.isEmpty()) {
                EmptyState(stringResource(R.string.export_recent_empty))
            }
            val shown = if (showAll) timeline else timeline.take(5)
            shown.forEach { record ->
                if (record.source == dev.ninfenz.mobile.data.ExportRecordSource.JOB) {
                    val job = record.job ?: return@forEach
                    CardBox(
                        title = exportTimeLabel(job.id),
                        modifier = Modifier.testTag("recent_export_" + job.id)
                    ) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text(
                                stringResource(exportStateLabel(job.state)),
                                style = NfType.meta,
                                color = if (job.state == "failed") {
                                    MaterialTheme.colorScheme.error
                                } else {
                                    MaterialTheme.colorScheme.onSurfaceVariant
                                },
                                modifier = Modifier.weight(1f)
                            )
                            Text(
                                stringResource(R.string.export_source_job),
                                style = NfType.meta,
                                color = MaterialTheme.colorScheme.onSurfaceVariant
                            )
                        }
                        jobErrorMessage(job)?.let { message ->
                            Text(
                                message,
                                style = NfType.meta,
                                color = MaterialTheme.colorScheme.error
                            )
                        }
                        record.files.forEach { entry ->
                            ExportFileBlock(
                                entry = entry,
                                showTitle = true,
                                busy = busy,
                                onRerun = { rerunEntry(it) },
                                onRemove = { removeEntry(it) }
                            )
                        }
                    }
                } else {
                    val entry = record.orphanFile ?: return@forEach
                    CardBox(title = entry.format + " · " + entry.name) {
                        Text(
                            stringResource(R.string.export_source_file),
                            style = NfType.meta,
                            color = MaterialTheme.colorScheme.onSurfaceVariant
                        )
                        ExportFileBlock(
                            entry = entry,
                            showTitle = false,
                            busy = busy,
                            onRerun = { rerunEntry(it) },
                            onRemove = { removeEntry(it) }
                        )
                    }
                }
            }
            if (timeline.size > 5) {
                TextButton(
                    onClick = { showAll = !showAll },
                    modifier = Modifier.testTag("export_timeline_more")
                ) {
                    Text(
                        if (showAll) {
                            stringResource(R.string.export_timeline_less)
                        } else {
                            stringResource(R.string.export_timeline_more, timeline.size)
                        }
                    )
                }
            }
        }
    }
}

@Composable
private fun ExportFileBlock(
    entry: ExportHistoryStore.Entry,
    showTitle: Boolean,
    busy: Boolean,
    onRerun: (ExportHistoryStore.Entry) -> Unit,
    onRemove: (String) -> Unit
) {
    Column(modifier = Modifier.fillMaxWidth()) {
        if (showTitle) {
            Text(entry.format + " · " + entry.name, style = NfType.itemTitle)
        }
        Text(
            entry.message?.takeIf { it.isNotBlank() }
                ?: stringResource(R.string.export_center_history_ok),
            style = NfType.meta,
            color = if (entry.ok == false) {
                MaterialTheme.colorScheme.error
            } else {
                MaterialTheme.colorScheme.onSurfaceVariant
            }
        )
        Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.s)) {
            if (entry.draftId != null) {
                TextButton(enabled = !busy, onClick = { onRerun(entry) }) {
                    Text(stringResource(R.string.export_center_rerun))
                }
            }
            TextButton(enabled = !busy, onClick = { onRemove(entry.path) }) {
                Text(stringResource(R.string.export_center_remove))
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
        val audit = ExportAudit.verify(result)
        if (audit.isNotEmpty()) {
            val passed = ExportAudit.passed(audit)
            Text(
                stringResource(R.string.export_center_audit, passed, audit.size),
                style = NfType.meta,
                color = if (passed == audit.size) MaterialTheme.colorScheme.primary
                else MaterialTheme.colorScheme.error
            )
            audit.filter { !it.ok }.forEach { row ->
                Text(
                    stringResource(R.string.export_center_audit_fail, row.file, row.detail),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.error
                )
            }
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
