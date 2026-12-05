package dev.ninfenz.mobile.data

import java.io.File
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** D1 v1 trace：一条步骤在“计划校验”阶段的结果（allowed/denied），不做真实执行。 */
data class AgentEvent(
    val stepId: String,
    val tool: String,
    val status: String,
    val code: String? = null,
    val message: String? = null
)

data class AgentTrace(
    val planId: String,
    val goal: String,
    val events: List<AgentEvent>
) {
    val allowed: Int get() = events.count { it.status == "allowed" }
    val denied: Int get() = events.count { it.status == "denied" }
    val ok: Boolean get() = denied == 0 && events.isNotEmpty()
}

object AgentTraceBuilder {
    fun build(plan: JsonObject): AgentTrace {
        val planId = plan.text("id").orEmpty()
        val goal = plan.text("goal").orEmpty()
        val steps = (plan["steps"] as? JsonArray).orEmpty()
        val events = steps.mapNotNull { element ->
            val step = element as? JsonObject ?: return@mapNotNull null
            val id = step.text("id").orEmpty()
            val issue = AgentPolicy.checkStep(step, plan)
            AgentEvent(
                stepId = id,
                tool = step.text("tool").orEmpty(),
                status = if (issue == null) "allowed" else "denied",
                code = issue?.code,
                message = issue?.message
            )
        }
        return AgentTrace(planId, goal, events)
    }

    private fun JsonObject.text(key: String): String? =
        (this[key] as? kotlinx.serialization.json.JsonPrimitive)?.contentOrNull
}

/** 回放：按前 n 步返回可见事件（n=0 表示还没开始）。 */
object AgentReplay {
    fun visible(trace: AgentTrace, upto: Int): List<AgentEvent> =
        trace.events.take(upto.coerceIn(0, trace.events.size))
}

/** 本地 trace 落盘：`files/agent-traces/<planId>.json`，不进导出/不联网。 */
class AgentTraceStore(private val filesDir: File) {
    private fun dir(): File = File(filesDir, "agent-traces")

    fun save(trace: AgentTrace): AgentTrace {
        dir().mkdirs()
        val json = buildJsonObject {
            put("schema", "nf-agent-trace/1")
            put("plan_id", trace.planId)
            put("goal", trace.goal)
            put("events", JsonArray(trace.events.map { event ->
                buildJsonObject {
                    put("step_id", event.stepId)
                    put("tool", event.tool)
                    put("status", event.status)
                    event.code?.let { put("code", it) }
                    event.message?.let { put("message", it) }
                }
            }))
        }
        AtomicFiles.writeText(File(dir(), trace.planId + ".json"), json.toString())
        return trace
    }

    fun load(planId: String): AgentTrace? {
        val f = File(dir(), "$planId.json")
        if (!f.isFile) return null
        return runCatching {
            val root = Json.parseToJsonElement(f.readText(Charsets.UTF_8)).jsonObject
            if (root["schema"]?.jsonPrimitive?.contentOrNull != "nf-agent-trace/1") return null
            AgentTrace(
                planId = root["plan_id"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                goal = root["goal"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                events = (root["events"] as? JsonArray).orEmpty().mapNotNull { element ->
                    val e = element as? JsonObject ?: return@mapNotNull null
                    AgentEvent(
                        stepId = e["step_id"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                        tool = e["tool"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                        status = e["status"]?.jsonPrimitive?.contentOrNull.orEmpty(),
                        code = e["code"]?.jsonPrimitive?.contentOrNull,
                        message = e["message"]?.jsonPrimitive?.contentOrNull
                    )
                }
            )
        }.getOrNull()
    }

    fun list(): List<AgentTrace> {
        val files = dir().listFiles { f -> f.isFile && f.name.endsWith(".json") } ?: return emptyList()
        return files.sortedBy { it.name }.mapNotNull { load(it.nameWithoutExtension) }
    }
}
