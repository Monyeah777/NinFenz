package dev.ninfenz.mobile.data

/** 一个模型的能力画像（B8 Pareto 路由输入；成本单位 = 每 1k token 的相对成本）。 */
data class ModelProfile(
    val id: String,
    val quality: Double,
    val costPer1k: Double,
    val latencyMs: Int
)

data class RouteDecision(
    val modelId: String,
    val reason: String,
    val fallback: List<String>
)

/**
 * B8 L5：成本-质量 Pareto 路由（规则版）。
 *
 * 在「预算内 + 延迟上限 + 质量下限」的候选里选质量最高者；没有候选时返回 null（调用方降级/暂停）。
 * 理由可解释：预算/延迟/质量三项各自是否满足。学习型 Pareto 自适应未做（见边界）。
 */
object ModelPareto {

    fun choose(
        models: List<ModelProfile>,
        budgetPer1k: Double,
        maxLatencyMs: Int? = null,
        minQuality: Double = 0.0
    ): RouteDecision? {
        if (models.isEmpty()) return null
        val candidates = models.filter { model ->
            model.costPer1k <= budgetPer1k &&
                (maxLatencyMs == null || model.latencyMs <= maxLatencyMs) &&
                model.quality >= minQuality
        }
        if (candidates.isEmpty()) return null
        val best = candidates.sortedWith(
            compareByDescending<ModelProfile> { it.quality }
                .thenBy { it.costPer1k }
                .thenBy { it.latencyMs }
                .thenBy { it.id }
        ).first()
        val reason = buildString {
            append("quality=")
            append(best.quality)
            append(" cost=")
            append(best.costPer1k)
            append(" latency=")
            append(best.latencyMs)
        }
        val fallback = candidates
            .filter { it.id != best.id }
            .sortedWith(compareByDescending<ModelProfile> { it.quality }.thenBy { it.costPer1k })
            .map { it.id }
        return RouteDecision(best.id, reason, fallback)
    }
}
