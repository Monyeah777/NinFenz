package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * 任务级预算（v2 §2.6.5）：步数 / token / 秒；超限暂停，不静默继续。
 * 时间来自注入时钟，测试可复现。
 */
class AgentBudget(
    val maxSteps: Int,
    val maxTokens: Int,
    val maxSeconds: Long,
    private val now: () -> Long
) {
    private val startedAt = now()
    var steps: Int = 0
        private set
    var tokens: Int = 0
        private set

    fun secondsUsed(): Long = ((now() - startedAt) / 1000L).coerceAtLeast(0)

    fun canStartStep(): Boolean = steps < maxSteps && secondsUsed() < maxSeconds

    fun spendStep(tokensUsed: Int) {
        steps += 1
        tokens += tokensUsed.coerceAtLeast(0)
    }

    fun exhaustedReason(): String? = when {
        steps >= maxSteps -> "步数预算已用尽（$steps/$maxSteps）"
        secondsUsed() >= maxSeconds -> "时间预算已用尽（${secondsUsed()}/${maxSeconds}s）"
        maxTokens in 1..tokens -> "token 预算已用尽（$tokens/$maxTokens）"
        else -> null
    }

    fun snapshot(): JsonObject = buildJsonObject {
        put("max_steps", maxSteps)
        put("max_tokens", maxTokens)
        put("max_seconds", maxSeconds)
        put("steps", steps)
        put("tokens", tokens)
        put("seconds", secondsUsed())
    }
}
