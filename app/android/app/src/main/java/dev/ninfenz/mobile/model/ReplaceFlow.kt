package dev.ninfenz.mobile.model

import dev.ninfenz.mobile.core.CoreResponse

/**
 * 替换结果的三分类：合并成功 / 需要人裁决 / 真失败。
 *
 * 抽成纯函数的原因：这三条的区分是「不替用户做决定」的落点——
 * 把冲突当成失败，用户只看到一句错误；把失败当成冲突，用户被问一个不该问的问题。
 * 写在 suspend 的 action 里就没法单独钉住。
 */
sealed interface ReplaceOutcome {
    data class Merged(val plan: kotlinx.serialization.json.JsonObject) : ReplaceOutcome
    data class NeedsDecision(val pending: PendingReplace) : ReplaceOutcome
    data class Failed(val error: dev.ninfenz.mobile.core.CoreError?) : ReplaceOutcome
}

object ReplaceFlow {

    fun classify(candidate: ModuleCandidate, response: CoreResponse): ReplaceOutcome {
        val obj = response.resultObject()
        if (response.ok) {
            return if (obj != null) ReplaceOutcome.Merged(obj) else ReplaceOutcome.Failed(response.error)
        }
        // exit 1 + nf-plan-replace-conflict/1：两边都改过，必须问人；其余一律当失败。
        val pending = PendingReplace.parse(candidate, obj)
        if (pending != null) return ReplaceOutcome.NeedsDecision(pending)
        return ReplaceOutcome.Failed(response.error)
    }
}
