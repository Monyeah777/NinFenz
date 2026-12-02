package dev.ninfenz.mobile.performance

import dev.ninfenz.mobile.data.EpubExporter
import dev.ninfenz.mobile.data.HtmlExporter
import java.io.File
import java.nio.file.Files
import org.junit.Assert.assertTrue
import org.junit.Test

/**
 * 大文档导出的时间上限（JVM 预算烟测）。
 *
 * 为什么测这条：导出是用户点一下就要等的动作，且随文档线性增长。真机 60fps/内存仍需设备门禁，
 * 但"几千段落就把导出拖到好几秒"在 JVM 上就能看出来。
 */
class ExportLargeDocTest {

    private fun bigMarkdown(blocks: Int): String = buildString {
        for (i in 1..blocks) {
            append("## 小节 ").append(i).append('\n').append('\n')
            append("这是第 ").append(i).append(" 段正文，包含**粗体**与[链接](https://e.com/").append(i).append(")。")
            append('\n').append('\n')
        }
    }

    private fun tmp(): File = Files.createTempDirectory("nf-export-perf").toFile()

    @Test
    fun htmlExportOfFiveThousandBlocksUnderBudget() {
        val md = bigMarkdown(5_000)
        val started = System.nanoTime()
        val created = HtmlExporter.export(md, "大文档", tmp())
        val elapsed = (System.nanoTime() - started) / 1_000_000
        assertTrue("产物应为空：${created.file}", created.bytes > 0)
        assertTrue("HTML 导出 ${elapsed}ms（上限 3000ms），输入 ${md.length} 字符", elapsed < 3_000)
    }

    @Test
    fun epubExportOfTwoThousandBlocksUnderBudget() {
        val md = bigMarkdown(2_000)
        val started = System.nanoTime()
        val created = EpubExporter.export(md, "大文档", tmp())
        val elapsed = (System.nanoTime() - started) / 1_000_000
        assertTrue("产物应为空：${created.file}", created.bytes > 0)
        assertTrue("EPUB 导出 ${elapsed}ms（上限 5000ms），输入 ${md.length} 字符", elapsed < 5_000)
    }
}
