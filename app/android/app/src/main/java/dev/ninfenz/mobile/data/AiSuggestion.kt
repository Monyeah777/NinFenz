package dev.ninfenz.mobile.data

import java.security.MessageDigest
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put

/** A5 在线建议结果：成功给出建议，失败给出可展示的原因（由宿主决定是否回退离线规则）。 */
data class AiSuggestResult(val suggestion: SuggestionDraft?, val failure: String?)

/** 路由器失败结果的统一短因（建议/翻译共用；成功返回 null）。 */
internal fun AiChatOutcome.failureText(): String? = when (this) {
    is AiChatOutcome.Done -> null
    is AiChatOutcome.Paused -> "今日预算已用完"
    is AiChatOutcome.TooLarge -> "输入超过单次 token 上限"
    is AiChatOutcome.NoModel -> "没有可用模型"
    is AiChatOutcome.Failed -> "调用失败：" + attempts.joinToString("；") { it.label + " " + it.error }
}

/**
 * A5 在线建议 provider：把「动作 + 文段 + 风格」发给模型，要求只回 JSON `{after, rationale}`。
 *
 * 契约与离线规则 provider 保持一致：产物是 `nf-suggestion/1`，选区模式只改选区并把结果回填整块；
 * `source.model` 记录实际模型 id，供「这条建议来自哪个模型」追溯。解析失败/无改动都算失败，
 * 由宿主决定回退离线规则（不在这里偷偷换 provider）。
 */
object AiSuggestion {
    private val instructions = mapOf(
        SuggestAction.SUMMARIZE to "condense the text into one concise sentence",
        SuggestAction.SHORTEN to "shorten the text without losing meaning",
        SuggestAction.POLISH to "polish wording and punctuation, keep the meaning",
        SuggestAction.REWRITE to "rewrite the text following the style constraints",
        SuggestAction.EXPAND to "expand the text with more detail in the same voice",
        SuggestAction.TRANSLATE to "translate the text into the requested target language",
        SuggestAction.CONTINUE to "continue the text for one or two sentences in the same voice; " +
            "return the full original text with the continuation appended",
        SuggestAction.TONE to "rewrite the text in the requested tone (style tone when given, otherwise restrained)"
    )

    fun request(
        action: SuggestAction,
        target: String,
        lang: String = "zh",
        style: StyleProfile? = null
    ): List<AiMessage> {
        val constraints = buildList {
            if (style != null) {
                if (style.tone.isNotBlank()) add("tone=" + style.tone)
                if (style.person.isNotBlank()) add("person=" + style.person)
                if (style.maxSentence != null) add("max_sentence=" + style.maxSentence)
                if (style.banned.isNotEmpty()) add("banned=" + style.banned.joinToString("|"))
                if (style.glossary.isNotEmpty()) {
                    add(
                        "glossary=" + style.glossary.joinToString("|") { (term, aliases) ->
                            term + "=" + aliases.joinToString(",")
                        }
                    )
                }
            }
        }
        val user = buildString {
            append("Action: ")
            append(instructions[action] ?: action.kind)
            append("\nLanguage: ")
            append(lang)
            if (constraints.isNotEmpty()) {
                append("\nStyle: ")
                append(constraints.joinToString("; "))
            }
            append("\nText:\n<<<\n")
            append(target)
            append("\n>>>")
        }
        return listOf(
            AiMessage(
                "system",
                "You edit text. Reply with one JSON object only: " +
                    "{\"after\": string, \"rationale\": string}. No Markdown fences, no extra prose."
            ),
            AiMessage("user", user)
        )
    }

    /** 宽松解析：容忍 ```json 围栏与前后说明，只取第一个 `{` 到最后一个 `}`；缺 after 返回 null。 */
    fun parse(reply: String): Pair<String, String>? {
        val text = reply.trim()
        val start = text.indexOf('{')
        val end = text.lastIndexOf('}')
        if (start < 0 || end <= start) return null
        val obj = runCatching {
            Json.parseToJsonElement(text.substring(start, end + 1)).jsonObject
        }.getOrNull() ?: return null
        val after = obj["after"]?.jsonPrimitive?.contentOrNull?.takeIf { it.isNotBlank() }
            ?: return null
        val rationale = obj["rationale"]?.jsonPrimitive?.contentOrNull.orEmpty()
        return after to rationale
    }

    fun buildSuggestion(
        draftId: String,
        blockId: String,
        blockType: String,
        level: Int?,
        action: SuggestAction,
        full: String,
        afterTarget: String,
        selection: TextSelection?,
        modelId: String,
        rationale: String
    ): SuggestionDraft? {
        val after = if (selection == null) {
            afterTarget
        } else {
            selection.replaceIn(full, afterTarget) ?: return null
        }
        if (after == full) return null
        val suggestion = buildJsonObject {
            put("schema", "nf-suggestion/1")
            put("id", "s_" + digest12("$draftId|$blockId|${action.kind}|$after"))
            put("kind", action.kind)
            put("target", buildJsonObject {
                put("draft_id", draftId)
                put("block_ids", JsonArray(listOf(JsonPrimitive(blockId))))
            })
            put("patch", buildJsonObject {
                put("op", "replace")
                put("block_id", blockId)
                put("block", buildJsonObject {
                    put("id", blockId)
                    put("type", blockType)
                    put("text", after)
                    if (level != null) put("level", level)
                })
            })
            put("rationale", rationale.ifBlank { "在线模型：" + modelId })
            put("confidence", 60)
            put("source", buildJsonObject {
                put("model", modelId)
                put("prompt_id", "ai-" + action.kind + "-v1")
            })
        }
        return SuggestionDraft(
            json = suggestion,
            kind = action.kind,
            before = full,
            after = after,
            rationale = rationale.ifBlank { "在线模型：" + modelId },
            fragment = if (selection == null) null else afterTarget,
            selection = selection
        )
    }

    suspend fun suggest(
        router: AiRouter,
        draftId: String,
        blockId: String,
        blockType: String,
        level: Int?,
        action: SuggestAction,
        full: String,
        selection: TextSelection?,
        style: StyleProfile? = null,
        lang: String = "zh"
    ): AiSuggestResult {
        val target = if (selection == null) {
            full
        } else {
            selection.sliceOf(full) ?: return AiSuggestResult(null, "选区不在该块范围内")
        }
        if (target.isBlank()) return AiSuggestResult(null, "没有可建议的正文")
        val scan = PromptInjection.scan(target)
        if (scan.blocked) {
            return AiSuggestResult(null, "内容疑似指令注入，已阻止发送")
        }
        val outcome = router.send(AiTask.SUGGEST, request(action, scan.clean, lang, style))
        outcome.failureText()?.let { return AiSuggestResult(null, it) }
        val done = outcome as AiChatOutcome.Done
        val parsed = parse(done.reply) ?: return AiSuggestResult(null, "模型返回格式不合法")
        val suggestion = buildSuggestion(
            draftId = draftId,
            blockId = blockId,
            blockType = blockType,
            level = level,
            action = action,
            full = full,
            afterTarget = parsed.first,
            selection = selection,
            modelId = done.model.id,
            rationale = parsed.second
        ) ?: return AiSuggestResult(null, "模型没有给出实际改动")
        return AiSuggestResult(suggestion, null)
    }

    private fun digest12(seed: String): String {
        val bytes = MessageDigest.getInstance("SHA-256").digest(seed.toByteArray(Charsets.UTF_8))
        return bytes.take(6).joinToString("") { "%02x".format(it) }
    }
}
