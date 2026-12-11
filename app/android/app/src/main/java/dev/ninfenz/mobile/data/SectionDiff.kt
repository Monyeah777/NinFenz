package dev.ninfenz.mobile.data

/** 单条 diff：op = same / add / remove，text 为若干行（`\n` 连接）。 */
data class DiffSegment(val op: String, val text: String)

/**
 * B3 节级重算的交付物：新 markdown + 目标节前后文 + 行级 diff +
 * 「目标节之外字节是否原样保留」的运行期复核（core 契约是保留，这里只是不盲信）。
 */
data class SectionRecompute(
    val markdown: String,
    val before: String?,
    val after: String?,
    val diff: List<DiffSegment>,
    val outsideUnchanged: Boolean,
    /** B3 V2：本次是否直接复用内容寻址缓存（未调 core）。 */
    val reused: Boolean = false
)

object SectionDiff {
    const val SAME = "same"
    const val ADD = "add"
    const val REMOVE = "remove"

    private const val MAX_CELLS = 2_000_000L

    /** 行级 LCS diff；段按 op 合并。行数过大时退化为整段替换（不阻塞 UI）。 */
    fun lineDiff(before: String, after: String): List<DiffSegment> {
        val a = before.split('\n')
        val b = after.split('\n')
        if (a.size.toLong() * b.size > MAX_CELLS) {
            return buildList {
                if (a.any { it.isNotEmpty() }) add(DiffSegment(REMOVE, before))
                if (b.any { it.isNotEmpty() }) add(DiffSegment(ADD, after))
            }
        }
        val dp = Array(a.size + 1) { IntArray(b.size + 1) }
        for (i in a.indices.reversed()) {
            for (j in b.indices.reversed()) {
                dp[i][j] = if (a[i] == b[j]) {
                    dp[i + 1][j + 1] + 1
                } else {
                    maxOf(dp[i + 1][j], dp[i][j + 1])
                }
            }
        }
        val raw = mutableListOf<DiffSegment>()
        var i = 0
        var j = 0
        while (i < a.size && j < b.size) {
            when {
                a[i] == b[j] -> {
                    raw += DiffSegment(SAME, a[i]); i++; j++
                }
                dp[i + 1][j] >= dp[i][j + 1] -> {
                    raw += DiffSegment(REMOVE, a[i]); i++
                }
                else -> {
                    raw += DiffSegment(ADD, b[j]); j++
                }
            }
        }
        while (i < a.size) { raw += DiffSegment(REMOVE, a[i]); i++ }
        while (j < b.size) { raw += DiffSegment(ADD, b[j]); j++ }
        return coalesce(raw)
    }

    private fun coalesce(raw: List<DiffSegment>): List<DiffSegment> {
        val out = mutableListOf<DiffSegment>()
        for (segment in raw) {
            val last = out.lastOrNull()
            if (last != null && last.op == segment.op) {
                out[out.size - 1] = DiffSegment(segment.op, last.text + "\n" + segment.text)
            } else {
                out += segment
            }
        }
        return out
    }
}

/**
 * Markdown 分节：与 core `ops/assemble/render.rs::heading_lines/section_span` 同口径
 * （fence-aware；标题行 = 1–6 个 `#` 后接空格或行尾；节止于下一个同级/更高级标题）。
 * `heading` 一律传**完整标题行**（如 `"## 开场"`），与 core 口径一致。
 */
object MarkdownSection {
    fun headingLines(markdown: String): List<Pair<Int, Int>> {
        val out = mutableListOf<Pair<Int, Int>>()
        var inFence = false
        var fenceChar = ' '
        var fenceCount = 0
        markdown.split('\n').forEachIndexed { index, line ->
            val t = line.trim()
            if (inFence) {
                val count = t.takeWhile { it == fenceChar }.length
                if (count >= fenceCount && count > 0 && t.drop(count).all { it == fenceChar }) {
                    inFence = false
                }
                return@forEachIndexed
            }
            if (t.startsWith("`") || t.startsWith("~")) {
                val ch = t[0]
                val n = t.takeWhile { it == ch }.length
                if (n >= 3) {
                    inFence = true
                    fenceChar = ch
                    fenceCount = n
                    return@forEachIndexed
                }
            }
            val level = t.takeWhile { it == '#' }.length
            if (level in 1..6 && (t.length == level || t.getOrNull(level) == ' ')) {
                out += index to level
            }
        }
        return out
    }

    /** [start, end) 行区间；找不到标题返回 null。 */
    fun span(markdown: String, heading: String, level: Int): Pair<Int, Int>? {
        val lines = markdown.split('\n')
        val heads = headingLines(markdown)
        val start = heads.firstOrNull { (index, lvl) ->
            lvl == level && lines.getOrNull(index)?.trimEnd() == heading.trimEnd()
        }?.first ?: return null
        val end = heads.firstOrNull { (index, lvl) -> index > start && lvl <= level }?.first ?: lines.size
        return start to end
    }

    fun slice(markdown: String, heading: String, level: Int): String? {
        val (start, end) = span(markdown, heading, level) ?: return null
        return markdown.split('\n').subList(start, end).joinToString("\n")
    }

    /** 目标节以外的字节是否逐字节一致（两侧都必须能定位到该节）。 */
    fun outsideEqual(before: String, after: String, heading: String, level: Int): Boolean {
        val sb = span(before, heading, level) ?: return false
        val sa = span(after, heading, level) ?: return false
        val lb = before.split('\n')
        val la = after.split('\n')
        return lb.subList(0, sb.first) == la.subList(0, sa.first) &&
            lb.subList(sb.second, lb.size) == la.subList(sa.second, la.size)
    }
}
