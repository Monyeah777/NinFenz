package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive

/** A7 整篇套用风格的结果：改了哪些、改了多少。 */
data class StyleApplyResult(
    val blocks: List<JsonObject>,
    val bannedRemoved: Int,
    val glossaryFixed: Int,
    val changedBlocks: Int
) {
    val total: Int get() = bannedRemoved + glossaryFixed
    val changed: Boolean get() = changedBlocks > 0
}

/**
 * A7「套用整篇」：按风格档案的**确定性规则**改正文——删禁词、术语别名统一到正名。
 *
 * 只作用于 heading/paragraph/list/quote；code/table/math/diagram/image 不动（避免改坏围栏与表格）。
 * 不做语义改写、不调用模型；改动前的草稿由调用方进撤销栈。
 */
object StyleApplier {
    private val editableTypes = setOf("heading", "paragraph", "list", "quote")

    fun apply(blocks: List<JsonObject>, profile: StyleProfile?): StyleApplyResult {
        if (profile == null || (profile.banned.isEmpty() && profile.glossary.isEmpty())) {
            return StyleApplyResult(blocks, 0, 0, 0)
        }
        var bannedRemoved = 0
        var glossaryFixed = 0
        var changedBlocks = 0
        val next = blocks.map { block ->
            if (block.type() !in editableTypes) return@map block
            val original = block.textOrNull("text") ?: return@map block
            var text = original
            val beforeBanned = text
            profile.banned.filter { it.isNotBlank() }.forEach { term ->
                val hits = count(text, term, ignoreCase = true)
                if (hits > 0) {
                    text = text.replace(term, "", ignoreCase = true)
                    bannedRemoved += hits
                }
            }
            if (text != beforeBanned) {
                // 删词后可能留下双空格或标点前空格；这里只做确定性的空白收敛。
                text = text
                    .replace(Regex("[ \\t]{2,}"), " ")
                    .replace(Regex(" +([，。！？；：,.!?;:])"), "$1")
                    .trimStart('，', '、', '；', ',', ';', ' ')
                    .trim()
            }
            profile.glossary.forEach { (term, aliases) ->
                aliases.filter { it.isNotBlank() && it != term }.forEach { alias ->
                    val hits = count(text, alias, ignoreCase = false)
                    if (hits > 0) {
                        text = text.replace(alias, term)
                        glossaryFixed += hits
                    }
                }
            }
            if (text == original) {
                block
            } else {
                changedBlocks++
                JsonObject(block.toMutableMap().apply { this["text"] = JsonPrimitive(text) })
            }
        }
        return StyleApplyResult(next, bannedRemoved, glossaryFixed, changedBlocks)
    }

    private fun count(text: String, term: String, ignoreCase: Boolean): Int {
        if (term.isEmpty()) return 0
        val regex = if (ignoreCase) {
            Regex(Regex.escape(term), RegexOption.IGNORE_CASE)
        } else {
            Regex(Regex.escape(term))
        }
        return regex.findAll(text).count()
    }
}
