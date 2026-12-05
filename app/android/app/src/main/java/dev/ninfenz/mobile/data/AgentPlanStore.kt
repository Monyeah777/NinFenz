package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/** 保存过的 Agent 计划（v2 §6.1「计划可保存/复用」）。 */
data class SavedAgentPlan(val id: String, val goal: String, val updatedAt: Long)

class AgentPlanStore(private val filesDir: File) {

    fun dir(): File = File(filesDir, "agent-plans")

    fun save(plan: JsonObject, now: Long = System.currentTimeMillis()): SavedAgentPlan? {
        val id = plan["id"]?.jsonPrimitive?.contentOrNull?.takeIf { it.isNotBlank() } ?: return null
        val dir = dir().apply { mkdirs() }
        val stored = JsonObject(plan + ("saved_at" to kotlinx.serialization.json.JsonPrimitive(now)))
        AtomicFiles.writeText(File(dir, safe(id) + ".json"), stored.toString())
        return SavedAgentPlan(id, plan["goal"]?.jsonPrimitive?.contentOrNull.orEmpty(), now)
    }

    fun list(): List<SavedAgentPlan> {
        val files = dir().listFiles { f -> f.isFile && f.name.endsWith(".json") } ?: return emptyList()
        return files.mapNotNull { file ->
            val plan = load(file.nameWithoutExtension) ?: return@mapNotNull null
            SavedAgentPlan(
                id = plan["id"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                goal = plan["goal"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                updatedAt = plan["saved_at"]?.jsonPrimitive?.contentOrNull?.toLongOrNull() ?: 0L
            )
        }.sortedWith(compareByDescending<SavedAgentPlan> { it.updatedAt }.thenBy { it.id })
    }

    fun load(id: String): JsonObject? {
        val file = File(dir(), safe(id) + ".json")
        if (!file.isFile) return null
        return runCatching { Json.parseToJsonElement(file.readText(Charsets.UTF_8)).jsonObject }.getOrNull()
    }

    fun delete(id: String): Boolean = File(dir(), safe(id) + ".json").delete()

    private fun safe(id: String): String {
        val filtered = id.filter { it.isLetterOrDigit() || it == '_' || it == '-' }
        return if (filtered.isEmpty()) "plan" else filtered
    }
}
