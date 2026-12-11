package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject

/**
 * A5 V1：跨块批量生成建议（只生成，不自动采纳；采纳仍逐条走 suggestion-apply）。
 *
 * 只处理 prose 块（paragraph/list/quote）且正文非空；某块失败就停下并带原因，
 * 已生成的建议保留——不把失败当成功，也不丢弃已完成部分。
 */
object BatchSuggest {
    data class Result(
        val suggestions: List<SuggestionDraft>,
        val failedBlockId: String?,
        val failure: String?
    ) {
        val done: Int get() = suggestions.size
        val stopped: Boolean get() = failedBlockId != null
    }

    private val prose = setOf("paragraph", "list", "quote")

    suspend fun run(
        router: AiRouter,
        blocks: List<JsonObject>,
        action: SuggestAction,
        lang: String = "zh",
        style: StyleProfile? = null,
        limit: Int = 20,
    ): Result {
        val total = mutableListOf<SuggestionDraft>()
        blocks.asSequence()
            .filter { it.type() in prose && it.text().isNotBlank() }
            .take(limit.coerceAtLeast(1))
            .forEach { block ->
                val blockId = block.blockId()
                val outcome = AiSuggestion.suggest(
                    router = router,
                    draftId = "",
                    blockId = blockId,
                    blockType = block.type(),
                    level = (block["level"] as? kotlinx.serialization.json.JsonPrimitive)
                        ?.content?.toIntOrNull(),
                    action = action,
                    full = block.text(),
                    selection = null,
                    style = style,
                    lang = lang,
                )
                when {
                    outcome.failure != null -> {
                        return Result(total, blockId, outcome.failure)
                    }
                    outcome.suggestion != null -> total += outcome.suggestion
                }
            }
        return Result(total, null, null)
    }
}
