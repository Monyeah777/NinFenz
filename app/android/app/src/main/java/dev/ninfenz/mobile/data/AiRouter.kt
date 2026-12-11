package dev.ninfenz.mobile.data

/** 一次回退尝试的失败记录：UI 用它说清「为什么换了模型」，不吞错误。 */
data class AiAttempt(val modelId: String, val label: String, val error: String)

/** B8 一次对话的结果：成功 / 暂停 / 超单次上限 / 无模型 / 全部失败。 */
sealed interface AiChatOutcome {
    data class Done(
        val reply: String,
        val model: AiModel,
        /** 成功前失败过的尝试（空 = 主模型一次成功）。 */
        val attempts: List<AiAttempt>,
        val promptTokens: Int,
        val replyTokens: Int,
        val budgetUsed: Int,
        val budgetDaily: Int
    ) : AiChatOutcome

    /** 超预算暂停：**没有发请求**，账也不动。 */
    data class Paused(val usedTokens: Int, val dailyTokens: Int) : AiChatOutcome

    /** 单次输入超上限：同样不发请求，提示用户缩短或调高上限。 */
    data class TooLarge(val estimatedTokens: Int, val perCallTokens: Int) : AiChatOutcome

    data class NoModel(val task: AiTask) : AiChatOutcome

    data class Failed(val attempts: List<AiAttempt>) : AiChatOutcome
}

/**
 * B8 路由器：按任务选主模型，失败按模型池顺序回退，成功后记当日预算账。
 *
 * 预算判定顺序（都在发请求之前）：
 * 1. 池里没有已配置模型 → `NoModel`；
 * 2. 当日已用 ≥ 日预算，或本次预计会超日预算 → `Paused`（不发请求）；
 * 3. 本次输入预计 > 单次上限 → `TooLarge`（不发请求）。
 *
 * token 估算沿用 `AiStore.estimateTokens`（字符/4）；`chat` 注入以便单测不碰网络。
 */
class AiRouter(
    pool: List<AiModel>,
    private val routes: Map<AiTask, String?>,
    private val budget: AiBudget,
    private val ledger: AiBudgetLedger,
    private val chat: suspend (AiModel, List<AiMessage>) -> Result<String>,
    private val estimate: (String) -> Int = AiStore::estimateTokens
) {
    private val models: List<AiModel> = pool.filter { it.isConfigured }

    /** 任务的主模型：显式路由优先；路由指向已删模型时退回池里第一个。 */
    fun primary(task: AiTask): AiModel? {
        val id = routes[task]
        return models.firstOrNull { it.id == id } ?: models.firstOrNull()
    }

    /**
     * 实际调用顺序：主模型（任务路由）在前；其余回退若带 Pareto 画像，则按质量→成本→延迟排序，
     * 没画像就保持池顺序（不改变既有行为）。
     */
    fun candidates(task: AiTask): List<AiModel> {
        val first = primary(task) ?: return emptyList()
        val rest = models.filter { it.id != first.id }
        if (rest.none { it.hasProfile }) return listOf(first) + rest
        val profiles = rest.map { model ->
            ModelProfile(
                id = model.id,
                quality = model.quality ?: 0.0,
                costPer1k = model.costPer1k ?: 0.0,
                latencyMs = model.latencyMs ?: 0,
            )
        }
        val decision = ModelPareto.choose(
            models = profiles,
            budgetPer1k = Double.MAX_VALUE,
            maxLatencyMs = null,
            minQuality = 0.0,
        ) ?: return listOf(first) + rest
        val ordered = (listOf(decision.modelId) + decision.fallback).mapNotNull { id ->
            rest.firstOrNull { it.id == id }
        }
        return listOf(first) + ordered.ifEmpty { rest }
    }

    suspend fun send(task: AiTask, messages: List<AiMessage>): AiChatOutcome {
        val candidates = candidates(task)
        if (candidates.isEmpty()) return AiChatOutcome.NoModel(task)

        val promptTokens = messages.sumOf { estimate(it.content) }
        val usedBefore = ledger.used()
        if (budget.dailyTokens <= 0 || usedBefore >= budget.dailyTokens) {
            return AiChatOutcome.Paused(usedBefore, budget.dailyTokens)
        }
        if (usedBefore + promptTokens > budget.dailyTokens) {
            return AiChatOutcome.Paused(usedBefore, budget.dailyTokens)
        }
        if (budget.perCallTokens <= 0 || promptTokens > budget.perCallTokens) {
            return AiChatOutcome.TooLarge(promptTokens, budget.perCallTokens)
        }

        val attempts = mutableListOf<AiAttempt>()
        for (model in candidates) {
            val result = chat(model, messages)
            val reply = result.getOrNull()
            if (reply != null) {
                val replyTokens = estimate(reply)
                ledger.add(promptTokens + replyTokens)
                return AiChatOutcome.Done(
                    reply = reply,
                    model = model,
                    attempts = attempts.toList(),
                    promptTokens = promptTokens,
                    replyTokens = replyTokens,
                    budgetUsed = ledger.used(),
                    budgetDaily = budget.dailyTokens
                )
            }
            val error = result.exceptionOrNull()?.message?.takeIf { it.isNotBlank() }
                ?: "call failed"
            attempts += AiAttempt(model.id, model.displayName, error)
        }
        return AiChatOutcome.Failed(attempts)
    }
}
