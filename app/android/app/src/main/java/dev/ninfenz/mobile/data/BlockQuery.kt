package dev.ninfenz.mobile.data

import kotlinx.serialization.json.JsonObject

/** A12 V1 结构查询命中：块 id/类型/标题层级/文本（只读，不改正文）。 */
data class StructHit(
    val blockId: String,
    val type: String,
    val level: Int?,
    val text: String
)

/**
 * A12 V1 结构查询（离线、可解释）：
 *
 * `h1`…`h6` / `level:2` 按标题层级；`type:list`（可逗号分隔多种）按块类型；
 * `text:灯` 再按字面包含过滤。多个条件取交集；无法解析的条件返回空（不猜）。
 * 例：`type:heading level:2`、`h3`、`type:quote,list text:她`。
 */
object BlockQuery {

    private data class Spec(
        val types: Set<String> = emptySet(),
        val excludedTypes: Set<String> = emptySet(),
        val levels: Set<Int> = emptySet(),
        val minLevel: Int? = null,
        val maxLevel: Int? = null,
        val text: String? = null,
    )

    private val VALID_TYPES = setOf(
        "heading", "paragraph", "list", "quote", "code", "table",
        "image", "math", "diagram", "divider", "footnote",
    )

    fun match(blocks: List<JsonObject>, expr: String): List<StructHit> {
        val spec = parse(expr) ?: return emptyList()
        return blocks.mapNotNull { block ->
            val type = block.type()
            val level = if (type == "heading") block.level() else null
            val text = block.text()
            if (spec.types.isNotEmpty() && type !in spec.types) return@mapNotNull null
            if (type in spec.excludedTypes) return@mapNotNull null
            if (spec.levels.isNotEmpty() && (level == null || level !in spec.levels)) return@mapNotNull null
            if (spec.minLevel != null || spec.maxLevel != null) {
                if (level == null) return@mapNotNull null
                if (spec.minLevel != null && level < spec.minLevel) return@mapNotNull null
                if (spec.maxLevel != null && level > spec.maxLevel) return@mapNotNull null
            }
            if (!spec.text.isNullOrEmpty() && !text.contains(spec.text)) return@mapNotNull null
            StructHit(block.blockId(), type, level, text)
        }
    }

    private fun parse(raw: String): Spec? {
        val tokens = raw.trim().split(Regex("\\s+")).filter { it.isNotEmpty() }
        if (tokens.isEmpty()) return null
        var types = emptySet<String>()
        var excludedTypes = emptySet<String>()
        var levels = emptySet<Int>()
        var minLevel: Int? = null
        var maxLevel: Int? = null
        var text: String? = null
        for (token in tokens) {
            val lower = token.lowercase()
            when {
                lower.matches(Regex("h[1-6]")) -> levels = levels + lower.substring(1).toInt()
                lower.startsWith("level:") -> {
                    val n = lower.removePrefix("level:").toIntOrNull() ?: return null
                    if (n !in 1..6) return null
                    levels = levels + n
                }
                // DSL 比较：level>=2 / level<=3 / level>1 / level<6
                lower.startsWith("level>=") || lower.startsWith("level<=") ||
                    lower.startsWith("level>") || lower.startsWith("level<") -> {
                    val op = lower.removePrefix("level").takeWhile { !it.isDigit() }
                    val n = lower.removePrefix("level" + op).toIntOrNull() ?: return null
                    if (n !in 1..6) return null
                    when (op) {
                        ">=" -> minLevel = maxOf(minLevel ?: n, n)
                        "<=" -> maxLevel = minOf(maxLevel ?: n, n)
                        ">" -> minLevel = maxOf(minLevel ?: (n + 1), n + 1)
                        else -> maxLevel = minOf(maxLevel ?: (n - 1), n - 1)
                    }
                }
                lower.startsWith("not:type:") || lower.startsWith("-type:") -> {
                    val raw = if (lower.startsWith("not:type:")) {
                        lower.removePrefix("not:type:")
                    } else {
                        lower.removePrefix("-type:")
                    }
                    val list = raw.split(",").filter { it.isNotEmpty() }
                    if (list.isEmpty() || list.any { it !in VALID_TYPES }) return null
                    excludedTypes = excludedTypes + list
                }
                lower.startsWith("type:") -> {
                    val list = lower.removePrefix("type:").split(",").filter { it.isNotEmpty() }
                    if (list.isEmpty() || list.any { it !in VALID_TYPES }) return null
                    types = types + list
                }
                token.startsWith("text:") -> text = token.removePrefix("text:")
                else -> return null
            }
        }
        if (types.isEmpty() && levels.isEmpty() && minLevel == null && maxLevel == null &&
            excludedTypes.isEmpty() && text == null
        ) {
            return null
        }
        if (minLevel != null && maxLevel != null && minLevel > maxLevel) return Spec(types, excludedTypes, levels, 7, 6, text)
        return Spec(types, excludedTypes, levels, minLevel, maxLevel, text)
    }
}
