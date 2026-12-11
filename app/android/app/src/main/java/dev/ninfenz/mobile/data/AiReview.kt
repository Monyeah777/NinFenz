package dev.ninfenz.mobile.data

/**
 * B7 V2：LLM 评审（可选增强）。
 *
 * 只把正文发一次 chat，要求返回「问题清单」纯文本；没有可用模型/预算时返回明确原因，
 * 不伪造评审结论。离线规则评审仍由 `quality-lite` 承担。
 */
object AiReview {
    fun messages(text: String, lang: String = "zh"): List<AiMessage> = listOf(
        AiMessage(
            "system",
            "You are a concise writing reviewer. List at most five issues about structure, " +
                "clarity and consistency. Reply in the user's language, plain text, no Markdown fences."
        ),
        AiMessage("user", "Language: $lang\nText:\n<<<\n$text\n>>>")
    )

    suspend fun review(router: AiRouter, text: String, lang: String = "zh"): Pair<String?, String?> {
        if (text.isBlank()) return Pair(null, "没有可评审的正文")
        return when (val outcome = router.send(AiTask.CHAT, messages(text, lang))) {
            is AiChatOutcome.Done -> Pair(outcome.reply.trim().takeIf { it.isNotEmpty() }, null)
            else -> Pair(null, outcome.failureText() ?: "评审失败")
        }
    }
}
