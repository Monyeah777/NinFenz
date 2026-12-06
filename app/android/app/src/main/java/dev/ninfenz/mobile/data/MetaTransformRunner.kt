package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import kotlinx.serialization.json.putJsonArray
import kotlinx.serialization.json.putJsonObject

/**
 * 6.2 Transform DSL 的 Android 消费面：只跑规则模式（术语替换/模板/句长），
 * 产出 nf-suggestion/1；应用仍由既有 suggestion-apply 落盘。
 *
 * 模型模式（只有 prompt_id）不在端上假装执行：调用方需先取到模型建议再走同一入口。
 */
object MetaTransformRunner {
    data class Result(
        val text: String,
        val ok: Boolean,
        val violations: List<String>,
        val changes: Int
    )

    private val sentence = Regex("[^。！？；!?;\\n]+[。！？；!?;]?")

    fun apply(spec: JsonObject, text: String): Result {
        var out = text
        var changes = 0
        (spec["replacements"] as? JsonObject)?.forEach { (old, value) ->
            val new = (value as? JsonPrimitive)?.takeIf { it.isString }?.content ?: return@forEach
            if (old.isNotEmpty() && old in out) {
                changes += out.windowed(old.length).count { it == old }
                out = out.replace(old, new)
            }
        }
        val template = (spec["template"] as? JsonPrimitive)?.takeIf { it.isString }?.content
        if (template != null) {
            val before = out
            out = template.replace("{{text}}", out).replace("{{ text }}", out)
            if (out != before) changes += 1
        }
        val limit = (spec["max_sentence_chars"] as? JsonPrimitive)?.content?.toIntOrNull()
        if (limit != null) {
            val before = out
            out = splitLong(out, limit)
            if (out != before) changes += 1
        }
        val violations = mutableListOf<String>()
        (spec["forbid"] as? JsonArray)?.forEach {
            val term = it.jsonPrimitive.content
            if (term.isNotEmpty() && term in out) violations.add("forbid:$term")
        }
        (spec["require"] as? JsonArray)?.forEach {
            val term = it.jsonPrimitive.content
            if (term.isNotEmpty() && term !in out) violations.add("require:$term")
        }
        if (limit != null) {
            sentence.findAll(out).forEach { match ->
                if (match.value.length > limit) violations.add("max_sentence_chars:${match.value.length}>$limit")
            }
        }
        return Result(out, violations.isEmpty(), violations, changes)
    }

    private fun splitLong(text: String, limit: Int): String {
        val out = StringBuilder()
        for (match in sentence.findAll(text)) {
            var rest = match.value
            while (rest.length > limit) {
                val cut = rest.take(limit).lastIndexOfAny(charArrayOf('，', '、', ',', ' '))
                val at = if (cut > 0) cut + 1 else limit
                out.append(rest.take(at))
                rest = rest.drop(at)
            }
            out.append(rest)
        }
        return out.toString()
    }

    /** 生成 nf-suggestion/1；调用方决定是否走 suggestion-apply。 */
    fun suggestion(
        spec: JsonObject,
        draftId: String,
        blockId: String,
        blockType: String,
        before: String
    ): JsonObject {
        val result = apply(spec, before)
        val kind = when ((spec["kind"] as? JsonPrimitive)?.content) {
            "rewrite" -> "rewrite"
            "expand" -> "expand"
            "shorten" -> "shorten"
            "polish" -> "polish"
            "tone" -> "tone"
            "translate" -> "translate"
            "summarize" -> "summarize"
            else -> "polish"
        }
        return buildJsonObject {
            put("schema", "nf-suggestion/1")
            put("id", "s_" + canonicalDigest(buildJsonObject {
                put("draft", draftId)
                put("block", blockId)
                put("after", result.text)
            }).take(20))
            put("kind", kind)
            putJsonObject("target") {
                put("draft_id", draftId)
                putJsonArray("block_ids") { add(JsonPrimitive(blockId)) }
            }
            putJsonObject("patch") {
                put("op", "replace")
                put("block_id", blockId)
                putJsonObject("block") {
                    put("id", blockId)
                    put("type", blockType)
                    put("text", result.text)
                }
            }
            put("rationale", "transform ${(spec["id"] as? JsonPrimitive)?.content ?: "-"}")
            put("confidence", if (result.ok) 90 else 50)
        }
    }
}
