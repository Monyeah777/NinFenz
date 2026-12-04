package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/**
 * B7 一键修：确定性、可撤销的修复——禁词删除、术语统一（复用 [StyleApplier]）、
 * 长句拆分（风格档案有 maxSentence 时）、重复块去重（保留第一处）。
 * 所有改动都只依赖文本规则，不调模型；语义改写仍只提示。
 */
object QualityAutoFix {
    data class Result(
        val blocks: List<JsonObject>,
        val termFixes: Int,
        val duplicatesRemoved: Int,
        val bannedRemoved: Int = 0,
        val sentencesSplit: Int = 0
    ) {
        val changed: Int get() = termFixes + duplicatesRemoved + bannedRemoved + sentencesSplit
    }

    fun apply(blocks: List<JsonObject>, style: StyleProfile?): Result {
        val styled = StyleApplier.apply(blocks, style)
        val sentenceMax = style?.maxSentence
        var sentencesSplit = 0
        val split = if (sentenceMax != null && sentenceMax > 0) {
            styled.blocks.map { block ->
                val type = block.textOrNull("type") ?: "paragraph"
                if (type !in setOf("paragraph", "quote", "list")) return@map block
                val text = block.textOrNull("text") ?: return@map block
                val (next, count) = LongSentence.split(text, sentenceMax)
                if (count == 0) {
                    block
                } else {
                    sentencesSplit += count
                    JsonObject(block.toMutableMap().apply { this["text"] = JsonPrimitive(next) })
                }
            }
        } else {
            styled.blocks
        }
        val seen = mutableSetOf<String>()
        val deduped = mutableListOf<JsonObject>()
        var removed = 0
        split.forEach { block ->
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
        return Result(
            blocks = deduped,
            termFixes = styled.glossaryFixed,
            duplicatesRemoved = removed,
            bannedRemoved = styled.bannedRemoved,
            sentencesSplit = sentencesSplit
        )
    }

    private fun normalize(text: String): String =
        text.trim().replace(Regex("""\s+"""), " ").lowercase()
}
