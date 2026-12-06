package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * A2 V2：增量重起稿——按章节标题对齐新旧素材，只重建变化段。
 *
 * 规则（确定性）：
 * - 按 `#` 标题切节（无标题则整篇一节）；
 * - 新旧同名节且块文本完全一致 → 复用旧块（保留块 id）；
 * - 变化/新增节 → 按空行拆段重建；旧节不再出现 → 删除；
 * - 不做语义 diff、不调模型。
 */
object IncrementalDraft {
    data class Section(val title: String?, val text: String)
    data class Result(
        val blocks: List<JsonObject>,
        val reused: Int,
        val regenerated: Int,
        val removed: Int,
    )

    fun parseSections(text: String): List<Section> {
        val lines = text.replace("\r\n", "\n").lines()
        val out = mutableListOf<Section>()
        var title: String? = null
        val body = mutableListOf<String>()
        fun flush() {
            val clean = body.joinToString("\n").trim()
            if (title != null || clean.isNotEmpty()) out += Section(title, clean)
            body.clear()
        }
        lines.forEach { line ->
            val trimmed = line.trim()
            if (trimmed.startsWith("#")) {
                flush()
                title = trimmed.trimStart('#').trim()
            } else {
                body += line
            }
        }
        flush()
        return out.filter { it.title != null || it.text.isNotEmpty() }
    }

    fun rebuild(previous: List<JsonObject>, newText: String): Result {
        val oldSections = groupBySection(previous)
        val newSections = parseSections(newText)
        val blocks = mutableListOf<JsonObject>()
        var nextId = (previous.mapNotNull { idNumber(it.blockId()) }.maxOrNull() ?: 0) + 1
        var reused = 0
        var regenerated = 0
        val seenTitles = mutableSetOf<String?>()

        fun freshBlocks(section: Section) {
            if (section.title != null) {
                blocks += buildJsonObject {
                    put("id", "b_" + (nextId++).toString().padStart(2, '0'))
                    put("type", "heading")
                    put("level", 1)
                    put("text", section.title)
                }
            }
            section.text.split(Regex("""\n\s*\n"""))
                .map { it.trim() }
                .filter { it.isNotEmpty() }
                .forEach { paragraph ->
                    blocks += buildJsonObject {
                        put("id", "b_" + (nextId++).toString().padStart(2, '0'))
                        put("type", "paragraph")
                        put("text", paragraph)
                    }
                }
        }

        newSections.forEach { section ->
            seenTitles += section.title
            val previousBlocks = oldSections[section.title]
            if (previousBlocks != null && sameBody(previousBlocks, section.text)) {
                blocks += previousBlocks
                reused++
            } else {
                freshBlocks(section)
                regenerated++
            }
        }
        val removed = oldSections.keys.count { it !in seenTitles }
        return Result(blocks, reused, regenerated, removed)
    }

    private fun groupBySection(blocks: List<JsonObject>): Map<String?, List<JsonObject>> {
        val map = linkedMapOf<String?, MutableList<JsonObject>>()
        var current: String? = null
        blocks.forEach { block ->
            if (block.type() == "heading") {
                current = block.text().trim().ifBlank { null }
                map.getOrPut(current) { mutableListOf() } += block
            } else {
                map.getOrPut(current) { mutableListOf() } += block
            }
        }
        return map
    }

    private fun sameBody(blocks: List<JsonObject>, text: String): Boolean {
        val old = blocks.filter { it.type() != "heading" }.map { it.text().trim() }
        val fresh = text.split(Regex("""\n\s*\n""")).map { it.trim() }.filter { it.isNotEmpty() }
        return old == fresh
    }

    private fun idNumber(id: String): Int? =
        Regex("""^b_(\d+)$""").find(id)?.groupValues?.get(1)?.toIntOrNull()
}
