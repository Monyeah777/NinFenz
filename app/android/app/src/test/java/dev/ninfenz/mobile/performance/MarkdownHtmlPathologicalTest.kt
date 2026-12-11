package dev.ninfenz.mobile.performance

import dev.ninfenz.mobile.data.HtmlExporter
import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertTrue
import org.junit.Test

/** markdown→HTML 也是多遍正则：畸形 Markdown 不许把导出拖死。 */
class MarkdownHtmlPathologicalTest {

    private fun budget(label: String, md: String, limitMs: Long = 3_000) {
        val dir = Files.createTempDirectory("nf-mdhtml").toFile()
        val started = System.nanoTime()
        HtmlExporter.export(md, "t", dir)
        val elapsed = (System.nanoTime() - started) / 1_000_000
        println("[$label] ${md.length} 字符 → ${elapsed}ms")
        assertTrue("$label 耗时 ${elapsed}ms（上限 ${limitMs}ms）", elapsed < limitMs)
    }

    @Test
    fun manyAsterisks() = budget("大量星号", "*".repeat(100_000))

    @Test
    fun manyBrackets() = budget("大量方括号", "[".repeat(100_000))

    @Test
    fun manyLinks() = budget("大量链接", (1..20_000).joinToString(" ") { "[a](https://e.com/$it)" })

    @Test
    fun unclosedImages() = budget("未闭合图片", "![".repeat(50_000))

    @Test
    fun manyBackticks() = budget("大量反引号", "`".repeat(100_000))
}
