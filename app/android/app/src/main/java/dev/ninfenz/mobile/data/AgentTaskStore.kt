package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** 一次 Agent 任务：计划 + 任务前后快照 + 轨迹 + 状态（v2 §2.6.6）。 */
data class AgentTask(
    val planId: String,
    val plan: JsonObject,
    val status: String,
    val reason: String?,
    val createdAt: Long,
    val snapshot: Map<String, JsonObject>
)

/**
 * 本地任务库：`files/agent-tasks/<plan_id>/`（plan.json / snapshot.json / trace.json / task.json）。
 * 保留最近 50 个任务；损坏文件按「读不出」处理（不伪造任务）。
 */
class AgentTaskStore(private val filesDir: File) {

    fun root(): File = File(filesDir, "agent-tasks")

    fun dir(planId: String): File = File(root(), safeId(planId))

    fun start(plan: JsonObject, snapshot: Map<String, JsonObject>, now: Long): AgentTask {
        val id = plan["id"]?.jsonPrimitive?.contentOrNull ?: error("plan 缺 id")
        val d = dir(id)
        d.mkdirs()
        AtomicFiles.writeText(File(d, "plan.json"), plan.toString())
        AtomicFiles.writeText(File(d, "snapshot.json"), snapshotJson(snapshot).toString())
        val task = AgentTask(id, plan, "running", null, now, snapshot)
        writeMeta(task)
        return task
    }

    fun saveTrace(planId: String, trace: JsonObject) {
        val d = dir(planId)
        if (!d.isDirectory) return
        AtomicFiles.writeText(File(d, "trace.json"), trace.toString())
    }

    fun finish(planId: String, status: String, reason: String? = null): AgentTask? {
        val task = load(planId) ?: return null
        val updated = task.copy(status = status, reason = reason)
        writeMeta(updated)
        return updated
    }

    fun load(planId: String): AgentTask? {
        val d = dir(planId)
        if (!d.isDirectory) return null
        val plan = readJson(File(d, "plan.json")) ?: return null
        val meta = readJson(File(d, "task.json"))
        val snapshotRoot = readJson(File(d, "snapshot.json"))
        val drafts = snapshotRoot?.get("drafts") as? JsonObject ?: JsonObject(emptyMap())
        return AgentTask(
            planId = meta?.get("plan_id")?.jsonPrimitive?.contentOrNull ?: planId,
            plan = plan,
            status = meta?.get("status")?.jsonPrimitive?.contentOrNull ?: "unknown",
            reason = meta?.get("reason")?.jsonPrimitive?.contentOrNull,
            createdAt = meta?.get("created_at")?.jsonPrimitive?.contentOrNull?.toLongOrNull() ?: 0L,
            snapshot = drafts.filterValues { it is JsonObject }.mapValues { it.value as JsonObject }
        )
    }

    fun list(): List<AgentTask> {
        val dirs = root().listFiles { f -> f.isDirectory } ?: return emptyList()
        return dirs.mapNotNull { load(it.name) }.sortedWith(
            compareByDescending<AgentTask> { it.createdAt }.thenByDescending { it.planId }
        )
    }

    /** 只保留最近 keep 个任务（默认 50）；更早的整目录删除，不留孤儿。 */
    fun prune(keep: Int = 50) {
        val tasks = list()
        tasks.drop(keep.coerceAtLeast(0)).forEach { task ->
            dir(task.planId).deleteRecursively()
        }
    }

    /** 轨迹文件可选（还没跑过的任务没有）。 */
    fun trace(planId: String): JsonObject? = readJson(File(dir(planId), "trace.json"))

    private fun writeMeta(task: AgentTask) {
        val meta = buildJsonObject {
            put("schema", "nf-agent-task/1")
            put("plan_id", task.planId)
            put("status", task.status)
            task.reason?.let { put("reason", it) }
            put("created_at", task.createdAt)
        }
        AtomicFiles.writeText(File(dir(task.planId), "task.json"), meta.toString())
    }

    private fun snapshotJson(snapshot: Map<String, JsonObject>): JsonObject = buildJsonObject {
        put("schema", "nf-agent-snapshot/1")
        put("drafts", buildJsonObject { snapshot.forEach { (id, draft) -> put(id, draft) } })
    }

    private fun readJson(file: File): JsonObject? {
        if (!file.isFile) return null
        return runCatching { Json.parseToJsonElement(file.readText(Charsets.UTF_8)).jsonObject }.getOrNull()
    }

    private fun safeId(planId: String): String =
        planId.filter { it.isLetterOrDigit() || it == '-' || it == '_' }.ifEmpty { "task" }
}
