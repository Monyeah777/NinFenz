package dev.ninfenz.mobile.data

/**
 * A8 V2：从样例归纳配方（启发式，理由可查）。
 *
 * 只归纳两件能解释的东西：体裁（看标题词/对白/列表）与输出预设（是否多标题→加 html）。
 * 引用仍来自已装 Pack（不凭空造 Pack）；归纳结果可再编辑。
 */
object RecipeInduction {
    data class Inferred(val form: String, val presets: List<String>, val reasons: List<String>)

    private val reportWords = listOf("摘要", "背景", "结论", "建议", "方法", "发现")
    private val articleWords = listOf("引子", "引言", "结尾", "前言", "后记")

    fun infer(sample: String): Inferred {
        val lines = sample.lines().map { it.trim() }.filter { it.isNotEmpty() }
        val headings = lines.filter { it.startsWith("#") || Regex("^第[一二三四五六七八九十0-9]+[章节]").containsMatchIn(it) }
        val bullets = lines.count { it.startsWith("- ") || it.startsWith("* ") || it.matches(Regex("""^\d+[.)]\s+.*""")) }
        val dialogue = lines.count { it.startsWith(">") } + Regex("[「“\"]").findAll(sample).count()
        val reasons = mutableListOf<String>()

        val form = when {
            headings.any { heading -> reportWords.any { heading.contains(it) } } -> {
                reasons += "标题里出现报告结构词（" + reportWords.first { word -> headings.any { it.contains(word) } } + "）"
                "report"
            }
            headings.any { heading -> articleWords.any { heading.contains(it) } } -> {
                reasons += "标题里出现文章结构词"
                "article"
            }
            dialogue >= 2 && headings.size >= 2 -> {
                reasons += "多标题且含对白/引用（$dialogue 处）"
                "novel"
            }
            bullets >= 3 -> {
                reasons += "列表项 ≥3（$bullets）"
                "tutorial"
            }
            else -> {
                reasons += "没有明显结构特征，按通用体裁"
                "other"
            }
        }
        val presets = mutableListOf("longform")
        if (headings.size >= 3) {
            presets += "html"
            reasons += "标题 ≥3（${headings.size}），加 html 预设"
        }
        if (bullets >= 3) reasons += "列表较多（$bullets），保留 longform"
        return Inferred(form, presets, reasons)
    }
}
