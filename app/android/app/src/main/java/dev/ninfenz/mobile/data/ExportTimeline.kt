package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive

/** 合并后的导出记录来源：任务记录（JobStore）或旧文件记录（ExportHistoryStore）。 */
enum class ExportRecordSource { JOB, FILE }

/**
 * C7 两源合并的一条记录：
 * - [source]=JOB：一次导出任务，[files] 是挂在它下面的文件记录；
 * - [source]=FILE：没有任务可挂的旧文件记录（只读展示、单独标注）。
 */
data class ExportTimelineRecord(
    val key: String,
    val at: Long,
    val source: ExportRecordSource,
    val job: JobStore.Job? = null,
    val files: List<ExportHistoryStore.Entry> = emptyList(),
    val orphanFile: ExportHistoryStore.Entry? = null
)

/**
 * C7 导出记录时间线：任务为主，文件记录按 `job_id` 挂到任务下；
 * 没有 `job_id` 的旧记录若是某任务产物路径则归到该任务（去重），否则作为「文件记录」单独保留。
 * 按时间倒序；同一时间的记录按 key 稳定排序。
 */
object ExportTimeline {
    fun build(
        jobs: List<JobStore.Job>,
        history: List<ExportHistoryStore.Entry>
    ): List<ExportTimelineRecord> {
        val exportJobs = jobs.filter { it.kind == "export" }
        val jobById = exportJobs.associateBy { it.id }
        val attached = mutableMapOf<String, MutableList<ExportHistoryStore.Entry>>()
        val pathToJob = mutableMapOf<String, String>()
        exportJobs.forEach { job ->
            artifactPaths(job).forEach { path -> pathToJob[path] = job.id }
        }

        val orphans = mutableListOf<ExportHistoryStore.Entry>()
        for (entry in history) {
            val byId = entry.jobId?.takeIf { jobById.containsKey(it) }
            val byPath = entry.path.takeIf { it.isNotBlank() }?.let { pathToJob[it] }
            val target = byId ?: byPath
            if (target == null) {
                orphans += entry
            } else {
                attached.getOrPut(target) { mutableListOf() } += entry
            }
        }

        val records = mutableListOf<ExportTimelineRecord>()
        exportJobs.forEach { job ->
            val files = attached[job.id].orEmpty()
                .sortedWith(compareByDescending<ExportHistoryStore.Entry> { it.at }.thenBy { it.path })
            val at = maxOf(jobTimestamp(job.id) ?: 0L, files.maxOfOrNull { it.at } ?: 0L)
            records += ExportTimelineRecord(
                key = job.id,
                at = at,
                source = ExportRecordSource.JOB,
                job = job,
                files = files
            )
        }
        orphans.forEach { entry ->
            records += ExportTimelineRecord(
                key = "file:" + entry.path,
                at = entry.at,
                source = ExportRecordSource.FILE,
                orphanFile = entry
            )
        }
        return records.sortedWith(
            compareByDescending<ExportTimelineRecord> { it.at }.thenBy { it.key }
        )
    }

    /** 任务里记录的产物路径（`nf-job/1` 的 artifacts[].path）；坏形状忽略，不猜。 */
    fun artifactPaths(job: JobStore.Job): Set<String> {
        val artifacts = job.json["artifacts"] as? JsonArray ?: return emptySet()
        return artifacts.mapNotNull { element ->
            val obj = element as? JsonObject ?: return@mapNotNull null
            obj["path"]?.jsonPrimitive?.contentOrNull?.takeIf { it.isNotBlank() }
        }.toSet()
    }

    /** `j_export_<slug>_<millis>` 尾段毫秒时间戳；非该形状返回 null。 */
    fun jobTimestamp(id: String): Long? = id.substringAfterLast('_', "").toLongOrNull()
}
