package dev.ninfenz.mobile.data

/**
 * A3 V1：章节模板（结构预设，不是内容模板）。
 *
 * 每个模板只给「章节标题序列 + 标题层级」；套用时追加为 heading 块，正文仍由作者写。
 * 名称/标题走字符串资源（由 UI 解析），data 层不硬编码文案。
 */
data class ChapterTemplate(
    val id: String,
    val labelRes: Int,
    val level: Int,
    val titleRes: List<Int>,
)

object ChapterTemplates {
    val ALL: List<ChapterTemplate> = listOf(
        ChapterTemplate(
            id = "report",
            labelRes = dev.ninfenz.mobile.R.string.chapter_template_report,
            level = 1,
            titleRes = listOf(
                dev.ninfenz.mobile.R.string.chapter_report_summary,
                dev.ninfenz.mobile.R.string.chapter_report_background,
                dev.ninfenz.mobile.R.string.chapter_report_findings,
                dev.ninfenz.mobile.R.string.chapter_report_actions,
            )
        ),
        ChapterTemplate(
            id = "article",
            labelRes = dev.ninfenz.mobile.R.string.chapter_template_article,
            level = 1,
            titleRes = listOf(
                dev.ninfenz.mobile.R.string.chapter_article_hook,
                dev.ninfenz.mobile.R.string.chapter_article_body,
                dev.ninfenz.mobile.R.string.chapter_article_close,
            )
        ),
        ChapterTemplate(
            id = "novel",
            labelRes = dev.ninfenz.mobile.R.string.chapter_template_novel,
            level = 1,
            titleRes = listOf(
                dev.ninfenz.mobile.R.string.chapter_novel_setup,
                dev.ninfenz.mobile.R.string.chapter_novel_turn,
                dev.ninfenz.mobile.R.string.chapter_novel_climax,
                dev.ninfenz.mobile.R.string.chapter_novel_end,
            )
        ),
        ChapterTemplate(
            id = "course",
            labelRes = dev.ninfenz.mobile.R.string.chapter_template_course,
            level = 1,
            titleRes = listOf(
                dev.ninfenz.mobile.R.string.chapter_course_goal,
                dev.ninfenz.mobile.R.string.chapter_course_content,
                dev.ninfenz.mobile.R.string.chapter_course_practice,
                dev.ninfenz.mobile.R.string.chapter_course_summary,
            )
        ),
        ChapterTemplate(
            id = "general",
            labelRes = dev.ninfenz.mobile.R.string.chapter_template_general,
            level = 1,
            titleRes = listOf(
                dev.ninfenz.mobile.R.string.chapter_general_open,
                dev.ninfenz.mobile.R.string.chapter_general_body,
                dev.ninfenz.mobile.R.string.chapter_general_close,
            )
        ),
    )

    fun byId(id: String): ChapterTemplate? = ALL.firstOrNull { it.id == id }
}
