package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * B1 导出记账：每次导出落一条 `nf-job/1`（kind=export），让任务面板能看到导出历史。
 *
 * id 以**数字时间戳**结尾（`j_export_<draft>_<ts>`），这样 JobStore 的自然排序按时间先后；
 * 同一毫秒重复导出会自增时间戳直到不冲突。只依赖 JobStore，不碰 Android Context。
 */
class ExportJobRecorder(private val jobs: JobStore) {
    fun start(draftId: String, now: Long = System.currentTimeMillis()): String {
        val slug = draftId.filter { it.isLetterOrDigit() || it == '-' || it == '_' }.take(24).ifEmpty { "draft" }
        var stamp = now
        while (jobs.get("j_export_${slug}_$stamp") != null) stamp++
        val id = "j_export_${slug}_$stamp"
        jobs.save(
            buildJsonObject {
                put("schema", "nf-job/1")
                put("id", id)
                put("kind", "export")
                put("state", "queued")
                put("progress", 0)
                put("attempts", 0)
                put("artifacts", JsonArray(emptyList()))
                put("draft_id", draftId)
            }
        )
        return id
    }

    /** B1 阶段进度：开始真正导出时把任务从 queued 推到 running（完成/失败仍由 [finish] 落终态）。 */
    fun markRunning(id: String, progress: Int = 10) {
        jobs.update(id, "running", progress.coerceIn(0, 99))
    }

    fun finish(
        id: String,
        ok: Boolean,
        error: String? = null,
        artifactPath: String? = null
    ) {
        if (ok) {
            jobs.update(id, "done", 100)
        } else {
            jobs.update(id, "failed", 0, error?.takeIf { it.isNotBlank() } ?: "导出失败")
        }
        // B9 产物展示：成功且确有产出文件时，把 App 真实知道的路径写进 artifacts（nf-job schema: kind+path）。
        if (ok && !artifactPath.isNullOrBlank()) {
            jobs.get(id)?.let { current ->
                val artifacts = JsonArray(
                    listOf(buildJsonObject {
                        put("kind", "md")
                        put("path", artifactPath)
                    })
                )
                jobs.save(
                    kotlinx.serialization.json.JsonObject(
                        current.json.toMutableMap().apply { this["artifacts"] = artifacts }
                    )
                )
            }
        }
        // 每次导出都会新增一条记录：在记账完成处裁剪导出历史（只裁 export，系列任务不动）。
        jobs.prune()
    }
}
