package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonPrimitive

/** 一次执行请求：计划 + 会话态（profile/scopes/审批）+ 断点（resumeFrom/stopAfter）。 */
data class AgentRunRequest(
    val plan: JsonObject,
    val profile: String,
    val scopes: Set<String>,
    val approvals: Map<String, AgentApprovalKind> = emptyMap(),
    val resumeFrom: Int = 0,
    val stopAfterStep: Int? = null,
    val maxSteps: Int? = null,
    val snapshot: Map<String, JsonObject> = emptyMap(),
    /** Custom 模式逐工具覆盖（用户设置）；默认空。 */
    val overrides: Map<String, AgentDecision> = emptyMap()
) {
    companion object {
        fun of(plan: JsonObject): AgentRunRequest = AgentRunRequest(
            plan = plan,
            profile = AgentPolicy.profileOf(plan),
            scopes = AgentPolicy.scopesOf(plan)
        )
    }
}

/** 执行结果：每种结局都带轨迹（UI/回放直接消费）。 */
sealed interface AgentRunOutcome {
    val trace: JsonObject

    data class Completed(override val trace: JsonObject, val artifacts: List<String>) : AgentRunOutcome

    data class AwaitingApproval(
        override val trace: JsonObject,
        val stepIndex: Int,
        val stepId: String,
        val tool: String
    ) : AgentRunOutcome

    data class Paused(override val trace: JsonObject, val nextStep: Int) : AgentRunOutcome

    data class Denied(
        override val trace: JsonObject,
        val stepIndex: Int,
        val stepId: String,
        val tool: String,
        val code: String,
        val message: String
    ) : AgentRunOutcome

    data class Failed(
        override val trace: JsonObject,
        val stepIndex: Int?,
        val code: String?,
        val message: String
    ) : AgentRunOutcome

    data class BudgetExceeded(override val trace: JsonObject, val reason: String) : AgentRunOutcome

    data class Cancelled(override val trace: JsonObject, val afterSteps: Int) : AgentRunOutcome
}

/**
 * v2 §2.2 工具管道：authorize（策略/审批）→ validate（计划）→ execute（宿主工具）→ present（轨迹/产物）
 * → retain（调用方落 task store）。
 *
 * 纪律：
 * - 每一步先过策略；ASK 就停在「等审批」，不自动放行；
 * - 工具失败可重试（`retryable`，最多 3 次）；写失败回滚到任务前快照，不落半成品；
 * - 预算超限暂停，不静默继续；
 * - 取消只检查注入的 `isCancelled`，不读系统时钟/全局状态，便于测试与回放。
 */
class AgentRunner(
    private val host: AgentToolHost,
    private val now: () -> Long,
    private val digestPlan: suspend (JsonObject) -> String,
    private val isCancelled: () -> Boolean = { false },
    private val restoreSnapshot: suspend (Map<String, JsonObject>) -> Unit = {},
    /** 后置条件（产物文件存在等）；默认不查（纯逻辑测试用假实现注入）。 */
    private val artifactExists: (String) -> Boolean = { true }
) {
    suspend fun run(request: AgentRunRequest): AgentRunOutcome {
        val plan = request.plan
        val trace = AgentTraceV2(digestPlan(plan))
        trace.planCreated("profile=${request.profile}")

        val issues = AgentPolicy.validate(plan, request.approvals, request.overrides)
        if (issues.isNotEmpty()) {
            val first = issues.first()
            trace.error("${first.code}: ${first.message}", now())
            return AgentRunOutcome.Failed(trace.toJson(), null, first.code, first.message)
        }

        val steps = (plan["steps"] as? JsonArray).orEmpty()
            .mapIndexedNotNull { _, element -> element as? JsonObject }
        val budget = budgetOf(request, steps.size)
        val artifacts = mutableListOf<String>()
        val stepResults = mutableMapOf<String, JsonObject>()
        var index = request.resumeFrom.coerceIn(0, steps.size)
        var executed = 0

        while (index < steps.size) {
            if (isCancelled()) {
                trace.error("用户取消", now())
                return AgentRunOutcome.Cancelled(trace.toJson(), executed)
            }
            if (!budget.canStartStep()) {
                val reason = budget.exhaustedReason() ?: "预算用尽"
                trace.error(reason, now())
                return AgentRunOutcome.BudgetExceeded(trace.toJson(), reason)
            }
            val step = steps[index]
            val stepId = step["id"]?.jsonPrimitive?.contentOrNull.orEmpty()
            val toolId = step["tool"]?.jsonPrimitive?.contentOrNull.orEmpty()
            if (step["status"]?.jsonPrimitive?.contentOrNull == "skipped") {
                trace.toolResult(stepId, toolId, "skipped", now())
                index += 1
                continue
            }
            val tool = AgentToolRegistry.find(toolId)
                ?: return AgentRunOutcome.Failed(trace.toJson(), index, "NF-AG-007", "未知工具：$toolId")

            when (AgentCapabilities.decision(tool, request.scopes, request.profile, request.approvals, request.overrides)) {
                AgentDecision.DENY -> {
                    val message = "工具 $toolId 被策略拒绝"
                    trace.error(message, now())
                    return AgentRunOutcome.Denied(trace.toJson(), index, stepId, toolId, "NF-AG-008", message)
                }
                AgentDecision.ASK -> {
                    trace.approval(stepId, toolId, "required", now())
                    return AgentRunOutcome.AwaitingApproval(trace.toJson(), index, stepId, toolId)
                }
                AgentDecision.ALLOW -> Unit
            }

            val at = now()
            trace.stepStart(stepId, toolId, at)
            val rawArgs = step["args"] as? JsonObject ?: JsonObject(emptyMap())
            val resolved = AgentArgsResolver.resolve(rawArgs, stepResults)
            if (resolved.missing.isNotEmpty()) {
                val detail = "跨步引用无法解析：${resolved.missing.joinToString(", ")}"
                trace.toolResult(stepId, toolId, "failed", now(), detail)
                return AgentRunOutcome.Failed(trace.toJson(), index, "NF-EXEC-006", detail)
            }
            val args = resolved.args
            trace.toolCall(stepId, toolId, null, at)

            var attempt = 0
            var result: AgentToolResult? = null
            while (attempt < MAX_ATTEMPTS) {
                attempt += 1
                val current = host.execute(tool, args)
                result = current
                if (current.ok) break
                if (!current.retryable || attempt >= MAX_ATTEMPTS) break
            }
            val outcome = result ?: AgentToolResult.fail("NF-EXEC-005", "执行器没有返回结果", "重试或改计划")
            budget.spendStep(outcome.tokens)

            if (outcome.ok) {
                if (outcome.result != null) stepResults[stepId] = outcome.result
                trace.toolResult(stepId, toolId, "ok", now())
                outcome.artifacts.forEach {
                    artifacts += it
                    trace.artifact(it, at = now())
                }
                executed += 1
                if (request.stopAfterStep != null && executed >= request.stopAfterStep) {
                    return AgentRunOutcome.Paused(trace.toJson(), index + 1)
                }
                index += 1
                continue
            }

            val detail = "${outcome.errorCode ?: "NF-EXEC-005"}: ${outcome.message.orEmpty()}"
            trace.toolResult(stepId, toolId, "failed", now(), detail)
            if (tool.effect == "write" && request.snapshot.isNotEmpty()) {
                restoreSnapshot(request.snapshot)
                trace.undo("写失败回滚到任务前快照", now())
            }
            return AgentRunOutcome.Failed(trace.toJson(), index, outcome.errorCode, outcome.message ?: "工具执行失败")
        }
        val verifyIssues = AgentVerifier.verifyArtifacts(artifacts, artifactExists)
        if (verifyIssues.isNotEmpty()) {
            verifyIssues.forEach { trace.error("验证失败：$it", now()) }
            return AgentRunOutcome.Failed(trace.toJson(), null, "NF-EXEC-007", verifyIssues.first())
        }
        return AgentRunOutcome.Completed(trace.toJson(), artifacts)
    }

    private fun budgetOf(request: AgentRunRequest, stepCount: Int): AgentBudget {
        val budget = request.plan["budget"] as? JsonObject
        fun int(key: String, fallback: Int): Int =
            budget?.get(key)?.jsonPrimitive?.contentOrNull?.toIntOrNull() ?: fallback
        return AgentBudget(
            maxSteps = request.maxSteps ?: int("max_steps", stepCount),
            maxTokens = int("max_tokens", 60_000),
            maxSeconds = int("max_seconds", 300).toLong(),
            now = now
        )
    }

    private companion object {
        const val MAX_ATTEMPTS = 3
    }
}
