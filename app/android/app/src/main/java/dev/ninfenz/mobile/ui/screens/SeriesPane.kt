package dev.ninfenz.mobile.ui.screens

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.MaterialTheme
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
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import dev.ninfenz.mobile.R
import dev.ninfenz.mobile.data.JobStore
import dev.ninfenz.mobile.data.SeriesStore
import dev.ninfenz.mobile.ui.components.CardBox
import dev.ninfenz.mobile.ui.components.Notice
import dev.ninfenz.mobile.ui.components.Tone
import dev.ninfenz.mobile.ui.design.NfType
import dev.ninfenz.mobile.ui.theme.NfSpacing

/** 任务行最多渲染多少条：千份系列全量组合会拖垮帧率，超出部分只给计数提示。 */
private const val JOBS_SHOWN = 50

/** B5 系列面板：列出系列与任务数，逐个跑（失败隔离、断点续跑由 SeriesRunner 保证）。 */
@Composable
internal fun SeriesPane(
    series: List<SeriesStore.Series>,
    busy: Boolean,
    notice: String?,
    error: String?,
    onRun: (SeriesStore.Series) -> Unit,
    progressText: String? = null,
    onPause: () -> Unit = {},
    onCreate: (title: String, labels: List<String>, recipeId: String?) -> Unit = { _, _, _ -> },
    recipes: List<Pair<String, String>> = emptyList(),
    jobs: List<JobStore.Job> = emptyList(),
    onLoadTimeline: (String) -> List<dev.ninfenz.mobile.data.JobEventLog.Event> = { emptyList() },
    onResetJob: (String) -> Unit = {},
    importedLabels: List<String> = emptyList(),
    onImportConsumed: () -> Unit = {},
    onPickCsv: (() -> Unit)? = null,
    onPickFiles: (() -> Unit)? = null
) {
    var showAll by remember { mutableStateOf(false) }
    var timelineJob by remember { mutableStateOf<String?>(null) }
    var timeline by remember { mutableStateOf(emptyList<dev.ninfenz.mobile.data.JobEventLog.Event>()) }
    var title by remember { mutableStateOf("") }
    var inputsText by remember { mutableStateOf("") }
    var recipeId by remember { mutableStateOf<String?>(null) }
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .verticalScroll(rememberScrollState())
            .padding(horizontal = NfSpacing.page, vertical = NfSpacing.m)
            .testTag("series_pane"),
        verticalArrangement = Arrangement.spacedBy(NfSpacing.s)
    ) {
        Text(stringResource(R.string.series_hint), style = NfType.meta)
        CardBox(title = stringResource(R.string.series_create_title)) {
            OutlinedTextField(
                value = title,
                singleLine = true,
                label = { Text(stringResource(R.string.series_create_name)) },
                onValueChange = { title = it },
                modifier = Modifier.fillMaxWidth().testTag("series_create_title")
            )
            OutlinedTextField(
                value = inputsText,
                label = { Text(stringResource(R.string.series_create_inputs)) },
                onValueChange = { inputsText = it },
                modifier = Modifier.fillMaxWidth().heightIn(min = 96.dp).testTag("series_create_inputs")
            )
            if (onPickCsv != null || onPickFiles != null) {
                Row(horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs)) {
                    onPickCsv?.let { pick ->
                        TextButton(
                            onClick = pick,
                            modifier = Modifier.heightIn(min = 48.dp).testTag("series_pick_csv")
                        ) { Text(stringResource(R.string.series_pick_csv)) }
                    }
                    onPickFiles?.let { pick ->
                        TextButton(
                            onClick = pick,
                            modifier = Modifier.heightIn(min = 48.dp).testTag("series_pick_files")
                        ) { Text(stringResource(R.string.series_pick_files)) }
                    }
                }
            }
            if (importedLabels.isNotEmpty()) {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(
                        stringResource(R.string.series_imported, importedLabels.size),
                        style = NfType.meta,
                        modifier = Modifier.weight(1f)
                    )
                    TextButton(
                        onClick = {
                            inputsText = importedLabels.joinToString("\n")
                            onImportConsumed()
                        },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("series_apply_import")
                    ) { Text(stringResource(R.string.series_apply_import)) }
                }
            }
            if (recipes.isNotEmpty()) {
                Text(stringResource(R.string.series_recipe_label), style = NfType.meta)
                Row(
                    horizontalArrangement = Arrangement.spacedBy(NfSpacing.xs),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    recipes.take(4).forEach { (id, name) ->
                        androidx.compose.material3.FilterChip(
                            selected = recipeId == id,
                            onClick = { recipeId = if (recipeId == id) null else id },
                            label = { Text(name) },
                            modifier = Modifier.heightIn(min = 48.dp).testTag("series_recipe_" + id)
                        )
                    }
                }
            }
            Button(
                onClick = {
                    val labels = inputsText.split('\n').map { it.trim() }.filter { it.isNotEmpty() }
                    onCreate(title, labels, recipeId)
                    title = ""
                    inputsText = ""
                },
                enabled = !busy && title.isNotBlank() && inputsText.isNotBlank(),
                modifier = Modifier.fillMaxWidth().height(48.dp)
            ) { Text(stringResource(R.string.series_create)) }
        }
        progressText?.let {
            Text(it, style = NfType.meta, color = MaterialTheme.colorScheme.primary)
        }
        if (busy) {
            Button(
                onClick = onPause,
                modifier = Modifier.fillMaxWidth().height(48.dp)
            ) { Text(stringResource(R.string.series_pause)) }
        }
        error?.let { Notice(it, Tone.ERROR) }
        notice?.let { Notice(it, Tone.INFO) }
        if (jobs.isEmpty()) {
            Text(
                stringResource(
                    if (series.any { it.jobs > 0 }) R.string.series_jobs_missing
                    else R.string.series_jobs_empty
                ),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
        } else {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(
                    stringResource(R.string.series_jobs_title),
                    style = NfType.sectionTitle,
                    modifier = Modifier.weight(1f)
                )
                if (jobs.size > JOBS_SHOWN) {
                    TextButton(
                        onClick = { showAll = !showAll },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("jobs_toggle_all")
                    ) {
                        Text(
                            stringResource(
                                if (showAll) R.string.series_jobs_collapse else R.string.series_jobs_expand
                            )
                        )
                    }
                }
            }
            if (jobs.size > JOBS_SHOWN) {
                Text(
                    if (showAll) {
                        stringResource(R.string.series_jobs_all)
                    } else {
                        stringResource(R.string.series_jobs_truncated, jobs.size - JOBS_SHOWN)
                    },
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
            }
            (if (showAll) jobs else jobs.takeLast(JOBS_SHOWN)).forEach { job ->
                Column(modifier = Modifier.fillMaxWidth().testTag("job_" + job.id)) {
                    Text(
                        stringResource(R.string.series_job_line, job.id, stringResource(jobStateLabel(job.state)), job.progress),
                        style = NfType.meta
                    )
                    Text(
                        stringResource(
                            if (job.kind == "export") R.string.job_kind_export
                            else R.string.job_kind_series
                        ),
                        style = NfType.meta,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.testTag("job_kind_" + job.id)
                    )
                    val artifacts = (job.json["artifacts"] as? kotlinx.serialization.json.JsonArray)
                        ?.mapNotNull { item ->
                            (item as? kotlinx.serialization.json.JsonObject)
                                ?.get("path")
                                ?.let { (it as? kotlinx.serialization.json.JsonPrimitive)?.content }
                        }
                        .orEmpty()
                    if (artifacts.isNotEmpty()) {
                        val firstName = artifacts.first().substringAfterLast('/').substringAfterLast('\\')
                        Text(
                            stringResource(R.string.series_job_artifacts, artifacts.size, firstName),
                            style = NfType.meta,
                            color = MaterialTheme.colorScheme.primary,
                            modifier = Modifier.testTag("job_artifacts_" + job.id)
                        )
                                            artifacts.take(5).forEachIndexed { index, path ->
                            Text(
                                "· " + path.substringAfterLast('/').substringAfterLast('\\'),
                                style = NfType.meta,
                                color = MaterialTheme.colorScheme.onSurfaceVariant,
                                modifier = Modifier.testTag("job_artifact_" + job.id + "_" + index)
                            )
                        }
                    }
                    val message = (job.json["error"] as? kotlinx.serialization.json.JsonObject)
                        ?.get("message")?.let { (it as? kotlinx.serialization.json.JsonPrimitive)?.content }
                    if (!message.isNullOrBlank()) {
                        Text(
                            stringResource(R.string.series_job_error, message),
                            style = NfType.meta,
                            color = MaterialTheme.colorScheme.error
                        )
                    }
                    // 导出是同步调用，progress 恒 0/100——进度条对 export 任务没有信息量，干脆不渲染。
                    if (job.kind != "export") {
                        val progressLabel = stringResource(
                            R.string.series_job_progress_a11y,
                            job.progress.coerceIn(0, 100)
                        )
                        androidx.compose.material3.LinearProgressIndicator(
                            progress = { job.progress.coerceIn(0, 100) / 100f },
                            modifier = Modifier
                                .fillMaxWidth()
                                .testTag("job_progress_" + job.id)
                                .semantics { contentDescription = progressLabel }
                        )
                    }
                    val attempts = (job.json["attempts"] as? kotlinx.serialization.json.JsonPrimitive)
                        ?.content?.toIntOrNull() ?: 0
                    if (attempts > 0) {
                        Text(stringResource(R.string.series_job_attempts, attempts), style = NfType.meta)
                    }
                    TextButton(
                        onClick = {
                            timelineJob = job.id
                            timeline = onLoadTimeline(job.id)
                        },
                        modifier = Modifier.heightIn(min = 48.dp).testTag("job_timeline_" + job.id)
                    ) { Text(stringResource(R.string.series_job_timeline)) }
                    // export 任务没有重跑语义：重置为排队不会真的重跑导出，只对系列内任务开口。
                    val resetable = job.kind != "export" &&
                        (job.state == "failed" || job.state == "running" || job.state == "paused")
                    if (resetable) {
                        TextButton(
                            enabled = !busy,
                            onClick = { onResetJob(job.id) },
                            modifier = Modifier.heightIn(min = 48.dp).testTag("job_reset_" + job.id)
                        ) { Text(stringResource(R.string.series_job_reset)) }
                    }
                }
            }
            timelineJob?.let { jobId ->
                Text(
                    stringResource(R.string.series_timeline_title, jobId),
                    style = NfType.itemTitle,
                    modifier = Modifier.testTag("job_timeline_title")
                )
                val replay = timeline.lastOrNull {
                    it.type != dev.ninfenz.mobile.data.JobEventLog.ARTIFACT &&
                        it.type != dev.ninfenz.mobile.data.JobEventLog.BUDGET
                }
                if (replay != null) {
                    Text(
                        stringResource(R.string.series_replay_summary, replay.state, replay.progress),
                        style = NfType.meta,
                        color = MaterialTheme.colorScheme.primary,
                        modifier = Modifier.testTag("job_replay")
                    )
                }
                if (timeline.isEmpty()) {
                    Text(
                        stringResource(R.string.series_timeline_empty),
                        style = NfType.meta,
                        color = MaterialTheme.colorScheme.onSurfaceVariant
                    )
                }
                timeline.takeLast(12).forEachIndexed { index, event ->
                    Text(
                        stringResource(
                            R.string.series_timeline_event,
                            event.type, event.state, event.progress, event.detail.orEmpty()
                        ).trim(),
                        style = NfType.meta,
                        color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.testTag("job_timeline_event_$index")
                    )
                }
            }
        }
        if (series.isEmpty()) {
            Text(
                stringResource(R.string.series_empty),
                style = NfType.meta,
                color = MaterialTheme.colorScheme.onSurfaceVariant
            )
            return@Column
        }
        series.forEach { item ->
            Column(modifier = Modifier.fillMaxWidth().testTag("series_${item.id}")) {
                Text(item.title, style = NfType.itemTitle)
                Text(
                    stringResource(R.string.series_jobs, item.jobs),
                    style = NfType.meta,
                    color = MaterialTheme.colorScheme.onSurfaceVariant
                )
                val done = seriesDoneCount(item, jobs)
                Button(
                    onClick = { onRun(item) },
                    enabled = !busy && item.jobs > 0 && done < item.jobs,
                    modifier = Modifier.fillMaxWidth().height(48.dp).testTag("series_run_" + item.id)
                ) {
                    Text(
                        when {
                            done >= item.jobs -> stringResource(R.string.series_all_done)
                            done > 0 -> stringResource(R.string.series_resume, done, item.jobs)
                            else -> stringResource(R.string.series_run)
                        }
                    )
                }
            }
        }
    }
}

/** B9 续跑：按系列 json 的 jobs 列表统计已完成数量（缺 job 的按未完成算）。 */
internal fun seriesDoneCount(series: SeriesStore.Series, jobs: List<JobStore.Job>): Int {
    val ids = (series.json["jobs"] as? kotlinx.serialization.json.JsonArray)
        ?.mapNotNull { (it as? kotlinx.serialization.json.JsonPrimitive)?.content }
        .orEmpty()
    val done = jobs.filter { it.state == "done" }.map { it.id }.toSet()
    return ids.count { it in done }
}

private fun jobStateLabel(state: String): Int = when (state) {
    "queued" -> R.string.job_state_queued
    "running" -> R.string.job_state_running
    "done" -> R.string.job_state_done
    "failed" -> R.string.job_state_failed
    "paused" -> R.string.job_state_paused
    else -> R.string.job_state_queued
}
