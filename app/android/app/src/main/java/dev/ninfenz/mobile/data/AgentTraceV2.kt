package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/** 工具执行结果：失败必须带 code/message/fix（v2 §2.2 结构化错误）。 */
data class AgentToolResult(
    val ok: Boolean,
    val result: JsonObject? = null,
    val errorCode: String? = null,
    val message: String? = null,
    val fix: String? = null,
    val retryable: Boolean = false,
    val artifacts: List<String> = emptyList(),
    val tokens: Int = 0
) {
    companion object {
        fun ok(result: JsonObject? = null, artifacts: List<String> = emptyList(), tokens: Int = 0) =
            AgentToolResult(true, result, artifacts = artifacts, tokens = tokens)

        fun fail(code: String, message: String, fix: String, retryable: Boolean = false) =
            AgentToolResult(false, errorCode = code, message = message, fix = fix, retryable = retryable)
    }
}

/** 执行器只认这个面：本地 store 或 core op 都由宿主实现，runner 不碰文件/网络。 */
interface AgentToolHost {
    suspend fun execute(tool: AgentToolSpec, args: JsonObject): AgentToolResult
}

/** v2 §2.8 事件类型。 */
enum class AgentTraceEventType(val wire: String) {
    PLAN_CREATED("plan_created"),
    STEP_START("step_start"),
    TOOL_CALL("tool_call"),
    TOOL_RESULT("tool_result"),
    APPROVAL("approval"),
    ERROR("error"),
    ARTIFACT("artifact"),
    UNDO("undo")
}

/**
 * 真实执行轨迹（`nf-agent-trace/2`）：只描述发生了什么；合法性由 `agent-trace-check` 判。
 * 时间戳全部来自注入时钟，便于回放/确定性测试。
 */
class AgentTraceV2(private val planDigest: String) {
    private val items = mutableListOf<JsonObject>()

    fun planCreated(detail: String? = null): AgentTraceV2 = append(AgentTraceEventType.PLAN_CREATED, detail = detail)

    fun stepStart(stepId: String, tool: String, at: Long): AgentTraceV2 =
        append(AgentTraceEventType.STEP_START, stepId = stepId, tool = tool, at = at)

    fun toolCall(stepId: String, tool: String, argsDigest: String?, at: Long): AgentTraceV2 =
        append(AgentTraceEventType.TOOL_CALL, stepId = stepId, tool = tool, at = at, digest = argsDigest)

    fun toolResult(stepId: String, tool: String, status: String, at: Long, error: String? = null): AgentTraceV2 =
        append(AgentTraceEventType.TOOL_RESULT, stepId = stepId, tool = tool, at = at, status = status, error = error)

    fun approval(stepId: String, tool: String, detail: String?, at: Long): AgentTraceV2 =
        append(AgentTraceEventType.APPROVAL, stepId = stepId, tool = tool, at = at, detail = detail)

    fun error(detail: String, at: Long): AgentTraceV2 = append(AgentTraceEventType.ERROR, at = at, detail = detail)

    fun artifact(detail: String, digest: String? = null, at: Long): AgentTraceV2 =
        append(AgentTraceEventType.ARTIFACT, at = at, detail = detail, digest = digest)

    fun undo(detail: String, at: Long): AgentTraceV2 = append(AgentTraceEventType.UNDO, at = at, detail = detail)

    fun events(): List<JsonObject> = items.toList()

    fun toJson(): JsonObject = buildJsonObject {
        put("schema", "nf-agent-trace/2")
        put("plan_digest", planDigest)
        put("events", buildJsonArray { items.forEach { add(it) } })
    }

    private fun append(
        type: AgentTraceEventType,
        stepId: String? = null,
        tool: String? = null,
        at: Long = 0,
        status: String? = null,
        error: String? = null,
        detail: String? = null,
        digest: String? = null
    ): AgentTraceV2 {
        items += buildJsonObject {
            put("type", type.wire)
            put("at", at)
            stepId?.let { put("step_id", it) }
            tool?.let { put("tool", it) }
            status?.let { put("status", it) }
            error?.let { put("error", it) }
            detail?.let { put("detail", it) }
            digest?.let { put("digest", it) }
        }
        return this
    }
}
