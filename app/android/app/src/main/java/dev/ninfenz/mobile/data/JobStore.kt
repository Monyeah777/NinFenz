package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** B9 任务状态机落盘：`files/jobs/<id>.json`（nf-job/1）。 */
class JobStore(private val filesDir: File) {
    data class Job(val id: String, val state: String, val progress: Int, val kind: String, val json: JsonObject)

    private val STATES = setOf("queued", "running", "paused", "done", "failed")

    private fun dir(): File = File(filesDir, "jobs")

    /** 自然排序：按 id 的数字后缀（纯字典序会把 j_100 排到 j_99 前面），无数字后缀的垫底。 */
    private fun naturalOrder(files: List<File>): List<File> = files.sortedWith(
        compareBy(
            { f -> f.name.removeSuffix(".json").substringAfterLast('_').toIntOrNull() ?: Int.MAX_VALUE },
            { it.name }
        )
    )

    fun list(): List<Job> {
        val files = dir().listFiles { f -> f.isFile && f.name.endsWith(".json") } ?: return emptyList()
        return naturalOrder(files.toList()).mapNotNull { f ->
            runCatching { parse(Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject) }.getOrNull()
        }
    }

    fun get(id: String): Job? = list().firstOrNull { it.id == id }

    fun save(json: JsonObject): Job {
        val job = parse(json) ?: error("任务缺 id/state")
        dir().mkdirs()
        AtomicFiles.writeText(File(dir(), "${job.id}.json"), json.toString())
        return job
    }

    /** B5 V1：把产物路径追加进任务（去重、保持顺序），其余字段原样保留。 */
    fun addArtifacts(id: String, paths: List<String>): Job? {
        val current = get(id) ?: return null
        if (paths.isEmpty()) return current
        // 形状与 nf-job/1 既有约定一致：artifacts[] = {kind, path}（导出记录/时间轴都按此读）。
        val existing = (current.json["artifacts"] as? kotlinx.serialization.json.JsonArray)
            ?.mapNotNull { element ->
                (element as? JsonObject)?.get("path")?.jsonPrimitive?.contentOrNull
            }
            ?: emptyList()
        val merged = (existing + paths).distinct()
        val next = JsonObject(
            current.json.toMutableMap().apply {
                this["artifacts"] = kotlinx.serialization.json.JsonArray(
                    merged.map { path ->
                        kotlinx.serialization.json.buildJsonObject {
                            put("kind", "md")
                            put("path", path)
                        }
                    }
                )
            }
        )
        return save(next)
    }

    /** 状态推进：只改 state/progress/error，其余字段原样保留。 */
    fun update(id: String, state: String, progress: Int, error: String? = null): Job? {
        // 状态机护栏：未知状态不落盘，避免 UI/调用方写进拼错的状态后任务永远不可见。
        if (state !in STATES) return null
        val current = get(id) ?: return null
        val next = JsonObject(
            current.json.toMutableMap().apply {
                this["state"] = JsonPrimitive(state)
                this["progress"] = JsonPrimitive(if (state == "done") 100 else progress.coerceIn(0, 100))
                if (state == "queued") this["attempts"] = JsonPrimitive(0)
                if (error != null) {
                    this["error"] = kotlinx.serialization.json.buildJsonObject {
                        put("code", "NF-JOB-001"); put("message", error)
                    }
                } else if (state != "failed") {
                    // failed 但没带新错误时保留上一次的错误，避免手动推进状态把原因抹掉。
                    remove("error")
                }
            }
        )
        return save(next)
    }

    /** 读 kind；读不出（JSON 坏/缺 kind）一律按「非 export」处理，确保不会被误裁。 */
    private fun kindOf(file: File): String? = runCatching {
        val obj = Json.parseToJsonElement(file.readText(Charsets.UTF_8)).jsonObject
        (obj["kind"] as? JsonPrimitive)?.contentOrNull
    }.getOrNull()

    /**
     * 只裁剪**导出历史**：`kind == "export"` 的任务按自然排序保留最新 keep 条，删除更早的 `.json`。
     * 系列任务（`j_NN`）是断点续跑依据，**永不裁剪**；读不出 kind 的文件同样不删。
     * keep <= 0 视为非法：返回 0 且不删；非 .json 文件不动。
     *
     * 注意：删的是导出历史文件，**不可恢复**；只在导出记账完成后调用，不在启动路径上调用。
     */
    fun prune(keep: Int = 200): Int {
        if (keep <= 0) return 0
        val files = dir().listFiles { f -> f.isFile && f.name.endsWith(".json") } ?: return 0
        val exports = files.filter { kindOf(it) == "export" }
        if (exports.size <= keep) return 0
        return naturalOrder(exports).dropLast(keep).count { it.delete() }
    }

    fun delete(id: String): Boolean = File(dir(), "$id.json").delete()

    private fun parse(obj: JsonObject): Job? {
        val id = obj["id"]?.jsonPrimitive?.contentOrNull ?: return null
        val state = obj["state"]?.jsonPrimitive?.contentOrNull ?: return null
        // 读侧同样校验：坏状态文件不该以「未知任务」的形态漏到 UI。
        if (state !in STATES) return null
        return Job(
            id = id,
            state = state,
            progress = obj["progress"]?.jsonPrimitive?.contentOrNull?.toIntOrNull() ?: 0,
            kind = obj["kind"]?.jsonPrimitive?.contentOrNull ?: "assemble",
            json = obj
        )
    }
}
