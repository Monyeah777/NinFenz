package dev.ninfenz.mobile.data

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject

/**
 * 宿主注入的调用结果：`ok` / 结果对象 / 已格式化的错误文本。
 *
 * 这层刻意不依赖 Android `Context` 与 `CoreResponse`，这样「解析 plan → 调 core →
 * 把 trace 填回输入框 → 生成提示」这条链路可以脱离 UI 测试。
 */
data class PanelResponse(
    val ok: Boolean,
    val result: JsonObject?,
    val error: String? = null
)

/** 执行只读计划的结果；`InvalidPlan` 表示**根本没有调 core**。 */
sealed interface ExecuteOutcome {
    data object InvalidPlan : ExecuteOutcome

    data class Done(
        val traceText: String,
        val executed: Int,
        val skipped: Int,
        val blocked: Int
    ) : ExecuteOutcome

    data class CoreFailed(val error: String?) : ExecuteOutcome

    data object Unreadable : ExecuteOutcome
}

object TracePanelModel {
    fun parseObject(text: String): JsonObject? =
        runCatching { Json.parseToJsonElement(text).jsonObject }.getOrNull()

    /**
     * `agent-plan-execute` 的宿主逻辑：plan 文本非法时直接返回 [ExecuteOutcome.InvalidPlan]
     * 且**不调用** [call]；成功必须拿到 trace（core 没给 trace 视为不可解析，不伪造空轨迹）。
     */
    suspend fun executePlan(
        planText: String,
        call: suspend (JsonObject) -> PanelResponse
    ): ExecuteOutcome {
        val plan = parseObject(planText) ?: return ExecuteOutcome.InvalidPlan
        val response = call(plan)
        if (!response.ok) return ExecuteOutcome.CoreFailed(response.error)
        val parsed = ExecuteResult.from(response.result) ?: return ExecuteOutcome.Unreadable
        val trace = parsed.traceText() ?: return ExecuteOutcome.Unreadable
        return ExecuteOutcome.Done(
            traceText = trace,
            executed = parsed.executed,
            skipped = parsed.skipped,
            blocked = parsed.blocked
        )
    }

    /** `agent-plan-check` 的宿主逻辑；非法文本**不调用** core。 */
    suspend fun checkPlan(
        planText: String,
        call: suspend (JsonObject) -> PanelResponse
    ): CheckOutcome<PlanCheckUi> {
        val plan = parseObject(planText) ?: return CheckOutcome.InvalidInput
        val response = call(plan)
        if (!response.ok) return CheckOutcome.CoreFailed(response.error)
        val parsed = PlanCheckUi.from(response.result) ?: return CheckOutcome.Unreadable
        return CheckOutcome.Done(parsed)
    }

    /** `agent-trace-check` 的宿主逻辑；plan 或 trace 任一非法都**不调用** core。 */
    suspend fun checkTrace(
        planText: String,
        traceText: String,
        call: suspend (JsonObject, JsonObject) -> PanelResponse
    ): CheckOutcome<TraceCheckUi> {
        val plan = parseObject(planText) ?: return CheckOutcome.InvalidInput
        val trace = parseObject(traceText) ?: return CheckOutcome.InvalidInput
        val response = call(plan, trace)
        if (!response.ok) return CheckOutcome.CoreFailed(response.error)
        val parsed = TraceCheckUi.from(response.result) ?: return CheckOutcome.Unreadable
        return CheckOutcome.Done(parsed)
    }
}

/** 校验类 op 的宿主结果；[InvalidInput] 表示**根本没有调 core**。 */
sealed interface CheckOutcome<out T> {
    data object InvalidInput : CheckOutcome<Nothing>

    data object Unreadable : CheckOutcome<Nothing>

    data class CoreFailed(val error: String?) : CheckOutcome<Nothing>

    data class Done<T>(val value: T) : CheckOutcome<T>
}
