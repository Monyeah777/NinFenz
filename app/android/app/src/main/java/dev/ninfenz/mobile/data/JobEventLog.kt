package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/**
 * B9 V2 / B5 V2：任务事件溯源（append-only jsonl）+ 回放。
 *
 * 每次状态推进/产物落盘追加一行事件；`replay` 只按事件重建状态（不读 job 快照），
 * 从而能回答「这个 job 是怎么走到 failed 的」。每 job 最多保留 [MAX_EVENTS] 条（防无限增长）；
 * 坏行跳过（不让一行脏数据废掉整条时间轴）。
 */
class JobEventLog(private val filesDir: File, private val now: () -> Long = System::currentTimeMillis) {

    companion object {
        const val MAX_EVENTS = 500
        const val QUEUED = "queued"
        const val RUNNING = "running"
        const val DONE = "done"
        const val FAILED = "failed"
        const val PAUSED = "paused"
        const val ARTIFACT = "artifact"
        const val BUDGET = "budget"
    }

    data class Event(val at: Long, val type: String, val state: String, val progress: Int, val detail: String?)

    private fun dir(): File = File(filesDir, "job-events")

    private fun file(jobId: String): File = File(dir(), safeId(jobId) + ".jsonl")

    fun append(jobId: String, type: String, state: String, progress: Int, detail: String? = null) {
        if (jobId.isBlank() || type.isBlank()) return
        val event = buildJsonObject {
            put("at", now())
            put("type", type)
            put("state", state)
            put("progress", progress.coerceIn(0, 100))
            if (!detail.isNullOrBlank()) put("detail", detail)
        }
        dir().mkdirs()
        val target = file(jobId)
        val existing = if (target.isFile) target.readLines(Charsets.UTF_8) else emptyList()
        val trimmed = (existing + event.toString()).takeLast(MAX_EVENTS)
        AtomicFiles.writeText(target, trimmed.joinToString("\n") + "\n")
    }

    fun read(jobId: String): List<Event> {
        val target = file(jobId)
        if (!target.isFile) return emptyList()
        return target.readLines(Charsets.UTF_8).mapNotNull { line ->
            if (line.isBlank()) return@mapNotNull null
            runCatching {
                val obj = Json.parseToJsonElement(line).jsonObject
                Event(
                    at = obj["at"]?.jsonPrimitive?.contentOrNull?.toLongOrNull() ?: 0L,
                    type = obj["type"]?.jsonPrimitive?.contentOrNull ?: return@runCatching null,
                    state = obj["state"]?.jsonPrimitive?.contentOrNull ?: return@runCatching null,
                    progress = obj["progress"]?.jsonPrimitive?.intOrNull ?: 0,
                    detail = obj["detail"]?.jsonPrimitive?.contentOrNull,
                )
            }.getOrNull()
        }
    }

    /** 回放：只按事件重建（state/progress 取最后一条状态事件）。 */
    fun replay(jobId: String): Event? {
        val events = read(jobId)
        val stateful = events.filter { it.type != ARTIFACT && it.type != BUDGET }
        return stateful.lastOrNull() ?: events.lastOrNull()
    }

    /** 产物事件（按出现顺序、去重）。 */
    fun artifacts(jobId: String): List<String> =
        read(jobId).filter { it.type == ARTIFACT }.mapNotNull { it.detail }.distinct()

    fun clear(jobId: String) {
        val target = file(jobId)
        if (target.isFile) target.delete()
    }

    private fun safeId(raw: String): String =
        raw.trim().replace(Regex("[^A-Za-z0-9._-]"), "_").take(80).ifBlank { "job" }
}
