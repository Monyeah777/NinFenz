package dev.ninfenz.mobile.data

/**
 * A10 在线翻译 provider：把单块正文翻成目标语言；失败返回可展示原因（宿主保留手填路径）。
 *
 * 只做「翻译 + 返回纯文本」，不解析 diff、不改草稿；接受/插入仍走既有双语对照。
 */
data class AiTranslateResult(val text: String?, val failure: String?)

object AiTranslate {
    fun request(
        text: String,
        lang: String,
        style: StyleProfile? = null,
        terms: List<String> = emptyList(),
    ): List<AiMessage> {
        val language = when (lang) {
            "ja" -> "Japanese"
            "ar" -> "Arabic"
            "he" -> "Hebrew"
            else -> "English"
        }
        val constraints = buildList {
            if (style != null) {
                if (style.tone.isNotBlank()) add("tone=" + style.tone)
                if (style.person.isNotBlank()) add("person=" + style.person)
                if (style.maxSentence != null) add("max_sentence=" + style.maxSentence)
                if (style.banned.isNotEmpty()) add("banned=" + style.banned.joinToString("|"))
            }
            val required = terms.map { it.trim() }.filter { it.isNotEmpty() }.distinct()
            if (required.isNotEmpty()) add("must_use_terms=" + required.joinToString("|"))
        }
        val system = buildString {
            append("You are a translator. Translate the user text into $language. ")
            append("Preserve Markdown structure, line breaks and inline code. ")
            if (constraints.isNotEmpty()) {
                append("Apply these constraints: ")
                append(constraints.joinToString("; "))
                append(". Terms in must_use_terms must appear verbatim in the translation. ")
            }
            append("Reply with the translation only, no notes.")
        }
        return listOf(AiMessage("system", system), AiMessage("user", text))
    }

    /** 去掉围栏/首尾空白后作为译文；空文本算失败，不返回空串。 */
    fun normalize(reply: String): String? {
        var text = reply.trim()
        if (text.startsWith("```")) {
            // 先切掉首行围栏标记（``` 或 ```en），再切尾部围栏；不能在切首行前 trim 掉换行。
            val newline = text.indexOf('\n')
            text = if (newline >= 0) text.substring(newline + 1) else ""
            if (text.endsWith("```")) text = text.dropLast(3)
            text = text.trim()
        }
        return text.takeIf { it.isNotBlank() }
    }

    suspend fun translate(
        router: AiRouter,
        text: String,
        lang: String,
        style: StyleProfile? = null,
        terms: List<String> = emptyList(),
    ): AiTranslateResult {
        if (text.isBlank()) return AiTranslateResult(null, "没有可翻译的正文")
        val scan = PromptInjection.scan(text)
        if (scan.blocked) {
            return AiTranslateResult(null, "内容疑似指令注入，已阻止发送")
        }
        val outcome = router.send(AiTask.TRANSLATE, request(scan.clean, lang, style, terms))
        outcome.failureText()?.let { return AiTranslateResult(null, it) }
        val done = outcome as AiChatOutcome.Done
        val translation = normalize(done.reply)
            ?: return AiTranslateResult(null, "模型返回空译文")
        return AiTranslateResult(translation, null)
    }
}
