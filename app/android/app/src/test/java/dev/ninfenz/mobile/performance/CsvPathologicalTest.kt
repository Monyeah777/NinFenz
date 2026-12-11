package dev.ninfenz.mobile.performance

import dev.ninfenz.mobile.model.CsvTable
import org.junit.Assert.assertTrue
import org.junit.Test

/** CSV 是分享进来的不可信文件：畸形输入不许把导入拖死或吃爆内存。 */
class CsvPathologicalTest {

    private fun budget(label: String, csv: String, limitMs: Long = 3_000) {
        val started = System.nanoTime()
        val md = CsvTable.toMarkdown(csv)
        val elapsed = (System.nanoTime() - started) / 1_000_000
        assertTrue("$label 耗时 ${elapsed}ms（上限 ${limitMs}ms）", elapsed < limitMs)
        assertTrue("$label 不该抛异常", true)
        println("[$label] ${csv.length} 字符 → ${md.length} 字符 / ${elapsed}ms")
    }

    @Test
    fun veryWideRow() = budget("超宽单行", (1..200_000).joinToString(",") { "c$it" })

    @Test
    fun manyRows() = budget("十万行", "a,b,c\n" + (1..100_000).joinToString("\n") { "$it,x,y" })

    @Test
    fun unclosedQuotes() = budget("未闭合引号", "\"".repeat(200_000))

    @Test
    fun hugeField() = budget("超长单字段", "\"" + "x".repeat(5_000_000) + "\"")
}
