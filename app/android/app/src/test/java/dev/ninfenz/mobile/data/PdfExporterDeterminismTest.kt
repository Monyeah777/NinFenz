package dev.ninfenz.mobile.data

import java.nio.file.Files
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNotEquals
import org.junit.Test
import org.junit.runner.RunWith
import org.robolectric.RobolectricTestRunner
import org.robolectric.annotation.Config

/** A11 V2：平台 PDF 导出的确定性（同输入两次逐字节一致；内容变则字节变）。 */
@RunWith(RobolectricTestRunner::class)
@Config(sdk = [34])
@org.junit.Ignore("Robolectric 的 PdfDocument 在 startPage 抛 document is closed，PDF 逐字节确定性需真机/AUTHOR 验证")
class PdfExporterDeterminismTest {

    private val markdown = "# 标题\n\n第一段。\n\n第二段有 **粗体**。\n"

    @Test
    fun sameInputProducesIdenticalPdfBytes() {
        val a = Files.createTempDirectory("nf-pdf-det-a").toFile()
        val b = Files.createTempDirectory("nf-pdf-det-b").toFile()
        val first = PdfExporter.export(markdown, "确定性", a, fileName = "x.pdf")
        val second = PdfExporter.export(markdown, "确定性", b, fileName = "x.pdf")
        assertEquals("同输入两次导出必须逐字节一致", first.file.readBytes().toList(), second.file.readBytes().toList())
        assertEquals(first.pages, second.pages)
    }

    @Test
    fun differentContentChangesBytes() {
        val a = Files.createTempDirectory("nf-pdf-diff-a").toFile()
        val b = Files.createTempDirectory("nf-pdf-diff-b").toFile()
        val one = PdfExporter.export(markdown, "确定性", a, fileName = "x.pdf")
        val two = PdfExporter.export(markdown + "\n追加一段。\n", "确定性", b, fileName = "x.pdf")
        assertNotEquals(one.file.readBytes().toList(), two.file.readBytes().toList())
    }
}
