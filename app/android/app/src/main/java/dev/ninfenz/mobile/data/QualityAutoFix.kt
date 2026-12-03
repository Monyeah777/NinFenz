package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * B7 一键修：只做两份**确定性、可撤销**的修复——
 * QL-004 术语不一致（按风格档案 glossary 把别名替换成标准词）、
 * QL-002 重复块（正文块规范化后相同则保留第一处）。
 * 禁词/长句/标题跳级不自动改（语义改动大），仍只提示。
 */
object QualityAutoFix {
    data class Result(
        val blocks: List<JsonObject>,
        val termFixes: Int,
        val duplicatesRemoved: Int
    ) {
        val changed: Int get() = termFixes + duplicatesRemoved
    }

    fun apply(blocks: List<JsonObject>, style: StyleProfile?): Result {
        var termFixes = 0
        val replaced = blocks.map { block ->
            val text = block.textOrNull("text") ?: return@map block
            var next = text
            style?.glossary?.forEach { (term, aliases) ->
                aliases.filter { it.isNotBlank() && it != term }
                    .sortedByDescending { it.length }
                    .forEach { alias ->
                        val count = Regex(Regex.escape(alias)).findAll(next).count()
                        if (count > 0) {
                            next = next.replace(alias, term)
                            termFixes += count
                        }
                    }
            }
            if (next == text) block else JsonObject(block.toMutableMap().apply { this["text"] = JsonPrimitive(next) })
        }
        val seen = mutableSetOf<String>()
        val deduped = mutableListOf<JsonObject>()
        var removed = 0
        replaced.forEach { block ->
            val type = block.textOrNull("type") ?: "paragraph"
            val text = block.textOrNull("text").orEmpty()
            if (type != "heading" && text.isNotBlank()) {
                val norm = normalize(text)
                if (norm.length >= 20) {
                    if (!seen.add(norm)) {
                        removed++
                        return@forEach
                    }
                }
            }
            deduped += block
        }
        return Result(deduped, termFixes, removed)
    }

    private fun normalize(text: String): String =
        text.trim().replace(Regex("""\s+"""), " ").lowercase()
}
