package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull

/** 一处匹配：块 id + 字符区间 + 周边片段（用于列表展示）。 */
data class FindMatch(
    val blockId: String,
    val start: Int,
    val end: Int,
    val snippet: String
)

/**
 * A12 查找/替换：纯函数，作用在块文本上。
 * 默认字面量 + 忽略大小写；正则模式自己做转义/异常兜底（坏正则 = 无匹配，不崩）。
 */
object FindReplace {
    const val MAX_MATCHES = 500

    fun pattern(
        query: String,
        regex: Boolean,
        ignoreCase: Boolean = true,
        wholeWord: Boolean = false
    ): Regex? {
        if (query.isEmpty()) return null
        val body = if (regex) query else Regex.escape(query)
        // 词边界用 Unicode 字母/数字/下划线判定：默认 \w 在 Java 里不含 CJK。
        val raw = if (wholeWord) {
            "(?<![\\p{L}\\p{N}_])(?:" + body + ")(?![\\p{L}\\p{N}_])"
        } else {
            body
        }
        return try {
            val options = if (ignoreCase) setOf(RegexOption.IGNORE_CASE) else emptySet()
            Regex(raw, options)
        } catch (t: Throwable) {
            null
        }
    }

    fun find(
        blocks: List<JsonObject>,
        query: String,
        regex: Boolean = false,
        ignoreCase: Boolean = true,
        wholeWord: Boolean = false
    ): List<FindMatch> {
        val re = pattern(query, regex, ignoreCase, wholeWord) ?: return emptyList()
        val out = mutableListOf<FindMatch>()
        for (block in blocks) {
            val text = block.textOrNull("text") ?: continue
            for (match in re.findAll(text)) {
                val start = match.range.first
                val end = match.range.last + 1
                val from = (start - 20).coerceAtLeast(0)
                val to = (end + 20).coerceAtMost(text.length)
                out += FindMatch(
                    blockId = block.blockId(),
                    start = start,
                    end = end,
                    snippet = text.substring(from, to).replace("\n", " ")
                )
                if (out.size >= MAX_MATCHES) return out
            }
        }
        return out
    }

    /** 全量替换；返回 (新块列表, 替换处数)。replacement 按字面量处理，不解释 $1。 */
    fun replaceAll(
        blocks: List<JsonObject>,
        query: String,
        replacement: String,
        regex: Boolean = false,
        ignoreCase: Boolean = true,
        wholeWord: Boolean = false
    ): Pair<List<JsonObject>, Int> {
        val re = pattern(query, regex, ignoreCase, wholeWord) ?: return blocks to 0
        var total = 0
        val next = blocks.map { block ->
            val text = block.textOrNull("text") ?: return@map block
            val count = re.findAll(text).count()
            if (count == 0) {
                block
            } else {
                total += count
                JsonObject(
                    block.toMutableMap().apply {
                        this["text"] = JsonPrimitive(re.replace(text) { replacement })
                    }
                )
            }
        }
        return next to total
    }

    /** 批量把标题层级统一为 level；返回 (新块列表, 改动块数)。 */
    fun setHeadingLevels(blocks: List<JsonObject>, level: Int): Pair<List<JsonObject>, Int> {
        val target = level.coerceIn(1, 6)
        var changed = 0
        val next = blocks.map { block ->
            if ((block.textOrNull("type") ?: "paragraph") != "heading") {
                block
            } else {
                val current = (block["level"] as? JsonPrimitive)?.contentOrNull?.toIntOrNull() ?: 2
                if (current == target) {
                    block
                } else {
                    changed++
                    JsonObject(block.toMutableMap().apply { this["level"] = JsonPrimitive(target) })
                }
            }
        }
        return next to changed
    }
}
