package dev.ninfenz.mobile.performance

import dev.ninfenz.mobile.data.HtmlImporter
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 病理输入下的上限（ReDoS / 卡死风险）：分享进来的 HTML 来自任意 App 或网页，不能假设它规整。
 *
 * 判据只给"不许卡死"的宽上限（2s）；真实手感在设备上，但爆炸性回溯在 JVM 上就能暴露。
 */
class HtmlImporterPathologicalTest {

    /** 只判"不卡死"：这类输入本来就没有正文，产出空串是合理结果。 */
    private fun budget(label: String, html: String, limitMs: Long = 2_000) {
        val started = System.nanoTime()
        HtmlImporter.toMarkdown(html)
        val elapsed = (System.nanoTime() - started) / 1_000_000
        assertTrue("$label 耗时 ${elapsed}ms（上限 ${limitMs}ms）", elapsed < limitMs)
    }

    @Test
    fun normalPageStillKeepsFormatting() {
        // 快路径只对病理输入生效：正常页面仍要走格式保留那条路
        val md = HtmlImporter.toMarkdown("<h1>标题</h1><p>正文 <b>粗</b> 与 <a href=\"https://e.com\">链接</a></p>")
        assertTrue("标题应保留为 Markdown：#$md", md.contains("# 标题"))
        assertTrue("应保留链接：$md", md.contains("https://e.com"))
    }

    @Test
    fun unclosedAnchors() = budget("未闭合 <a href", "<a href=\"x\">".repeat(5_000))

    @Test
    fun unclosedBold() = budget("未闭合 <b>", "<b>".repeat(20_000))

    @Test
    fun unclosedComments() = budget("未闭合注释", "<!--".repeat(10_000))

    @Test
    fun unclosedScript() = budget("未闭合 <script>", "<script>".repeat(10_000))

    @Test
    fun manyParagraphs() = budget("大量段落", "<p>段落</p>".repeat(20_000))

    @Test
    fun nestedTables() = budget("嵌套表格", "<table><tr><td>".repeat(2_000))
}
