package dev.ninfenz.mobile.data

import java.security.MessageDigest
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.put

/** 行内建议动作（kind 与 nf-suggestion/1 的 enum 对齐）。 */
enum class SuggestAction(val kind: String, val labelRes: Int) {
    SUMMARIZE("summarize", dev.ninfenz.mobile.R.string.suggest_summarize),
    SHORTEN("shorten", dev.ninfenz.mobile.R.string.suggest_shorten),
    POLISH("polish", dev.ninfenz.mobile.R.string.suggest_polish),
    REWRITE("rewrite", dev.ninfenz.mobile.R.string.suggest_rewrite),
    EXPAND("expand", dev.ninfenz.mobile.R.string.suggest_expand),
    TRANSLATE("translate", dev.ninfenz.mobile.R.string.suggest_translate),
    CONTINUE("continue", dev.ninfenz.mobile.R.string.suggest_continue),
    TONE("tone", dev.ninfenz.mobile.R.string.suggest_tone);

    /** 离线规则能确定兑现的动作；其余必须走在线模型。 */
    val ruleSupported: Boolean
        get() = this == SUMMARIZE || this == SHORTEN || this == POLISH || this == REWRITE
}

/** 一条可预览的建议：diff 两栏 + 可直接交给 suggestion-apply 的 JSON。 */
data class SuggestionDraft(
    val json: JsonObject,
    val kind: String,
    val before: String,
    val after: String,
    val rationale: String,
    /** A5 选区模式：本次建议只改动的那段文字（含省略号等变换后文本）；整块模式为 null。 */
    val fragment: String? = null,
    /** A5 选区模式：生成时使用的区间，用于「只应用选区改动」。 */
    val selection: TextSelection? = null
)

sealed interface SuggestOutcome {
    data class Ready(val suggestion: SuggestionDraft) : SuggestOutcome
    data class Unavailable(val code: String, val message: String) : SuggestOutcome
}

interface SuggestionProvider {
    val id: String

    fun suggest(
        draft: JsonObject,
        block: JsonObject,
        action: SuggestAction,
        style: StyleProfile? = null,
        /** A5 选区：null = 整块；非 null 时只改这段并把结果回填整块。 */
        selection: TextSelection? = null
    ): SuggestOutcome
}

/**
 * 离线规则建议器：只做可由原文确定推出的变换（摘要/精简/润色/改写），
 * 其余动作明确返回 NF-AI-005，不造假建议。
 */
object RuleSuggestionProvider : SuggestionProvider {
    override val id = "rules-v1"

    override fun suggest(
        draft: JsonObject,
        block: JsonObject,
        action: SuggestAction,
        style: StyleProfile?,
        selection: TextSelection?
    ): SuggestOutcome {
        val full = block.textOrNull("text").orEmpty()
        if (full.isBlank()) {
            return SuggestOutcome.Unavailable("NF-AI-005", "空块没有可建议的内容")
        }
        val target = if (selection == null) {
            full
        } else {
            selection.sliceOf(full)
                ?: return SuggestOutcome.Unavailable("NF-AI-005", "选区不在该块范围内")
        }
        if (target.isBlank()) {
            return SuggestOutcome.Unavailable("NF-AI-005", "选区没有正文")
        }
        val afterTarget = when (action) {
            SuggestAction.SUMMARIZE -> firstSentence(target, 80)
            SuggestAction.SHORTEN -> firstSentence(target, 40)
            SuggestAction.POLISH -> polish(target)
            SuggestAction.REWRITE -> rewrite(target, style)
            SuggestAction.EXPAND, SuggestAction.TRANSLATE, SuggestAction.CONTINUE, SuggestAction.TONE ->
                return SuggestOutcome.Unavailable(
                    "NF-AI-005",
                    "离线规则不支持「${action.kind}」；配置在线模型后可用"
                )
        }
        val after = if (selection == null) {
            afterTarget
        } else {
            selection.replaceIn(full, afterTarget)
                ?: return SuggestOutcome.Unavailable("NF-AI-005", "选区不在该块范围内")
        }
        if (after == full) {
            return SuggestOutcome.Unavailable("NF-AI-005", "该动作没有可确定的改动")
        }
        val draftId = draft.textOrNull("id").orEmpty()
        val blockId = block.textOrNull("id").orEmpty()
        val baseRationale = when (action) {
            SuggestAction.SUMMARIZE -> "取首句作为摘要（规则）"
            SuggestAction.SHORTEN -> "截到首句前 40 字（规则）"
            SuggestAction.POLISH -> "规范空白与中文标点（规则）"
            else -> "按风格规则替换禁词/统一术语（规则）"
        }
        val rationale = if (selection == null) baseRationale else "仅选区（${selection.length} 字）：$baseRationale"
        val suggestion = buildJsonObject {
            put("schema", "nf-suggestion/1")
            put("id", "s_${digest12("$draftId|$blockId|${action.kind}|$after")}")
            put("kind", action.kind)
            put("target", buildJsonObject {
                put("draft_id", draftId)
                put("block_ids", kotlinx.serialization.json.JsonArray(listOf(JsonPrimitive(blockId))))
            })
            put("patch", buildJsonObject {
                put("op", "replace")
                put("block_id", blockId)
                put("block", buildJsonObject {
                    put("id", blockId)
                    put("type", block.textOrNull("type") ?: "paragraph")
                    put("text", after)
                    (block["level"] as? JsonPrimitive)?.contentOrNull?.toIntOrNull()?.let {
                        put("level", it)
                    }
                })
            })
            put("rationale", rationale)
            put("confidence", 70)
            put("source", buildJsonObject {
                put("model", "rules-v1")
                put("prompt_id", "rules-${action.kind}-v1")
            })
        }
        return SuggestOutcome.Ready(
            SuggestionDraft(
                json = suggestion,
                kind = action.kind,
                before = full,
                after = after,
                rationale = rationale,
                fragment = if (selection == null) null else afterTarget,
                selection = selection
            )
        )
    }

    private fun firstSentence(text: String, max: Int): String {
        val cut = text.indexOfFirst { it in "。！？!?" }
        val sentence = if (cut >= 0) text.substring(0, cut + 1) else text
        val trimmed = sentence.trim()
        return if (trimmed.length <= max) trimmed else trimmed.take(max) + "…"
    }

    private fun polish(text: String): String = text
        .replace(Regex("[ \\t]+"), " ")
        .replace(Regex(" *([，。！？；：]) *"), "$1")
        .replace(Regex("([，。！？；：])\\1+"), "$1")
        .trim()

    private fun rewrite(text: String, style: StyleProfile?): String {
        var out = text
        if (style != null) {
            for (banned in style.banned) {
                if (banned.isNotEmpty()) out = out.replace(banned, "")
            }
            for ((term, aliases) in style.glossary) {
                for (alias in aliases) {
                    if (alias.isNotEmpty()) out = out.replace(alias, term)
                }
            }
        }
        return polish(out)
    }

    private fun digest12(seed: String): String {
        val bytes = MessageDigest.getInstance("SHA-256").digest(seed.toByteArray(Charsets.UTF_8))
        return bytes.take(6).joinToString("") { "%02x".format(it) }
    }
}
