package dev.ninfenz.mobile.performance

import dev.ninfenz.mobile.data.DocxImporter
import java.io.File
import java.nio.file.Files
import java.util.zip.ZipEntry
import java.util.zip.ZipOutputStream
import org.junit.Assert.assertTrue
import org.junit.Test

/** DOCX 是不可信文件（zip 内 XML），解析走多遍正则——探上限。 */
class DocxImporterPathologicalTest {

    private fun docx(xml: String): File {
        val file = File(Files.createTempDirectory("nf-docx").toFile(), "a.docx")
        ZipOutputStream(file.outputStream()).use { z ->
            z.putNextEntry(ZipEntry("word/document.xml"))
            z.write(xml.toByteArray())
            z.closeEntry()
        }
        return file
    }

    private fun budget(label: String, xml: String, limitMs: Long = 3_000) {
        val started = System.nanoTime()
        val text = runCatching { DocxImporter.extract(docx(xml)) }.getOrNull()
        val elapsed = (System.nanoTime() - started) / 1_000_000
        println("[$label] ${xml.length} 字符 → ${text?.length ?: -1} 字符 / ${elapsed}ms")
        assertTrue("$label 耗时 ${elapsed}ms（上限 ${limitMs}ms）", elapsed < limitMs)
    }

    private fun body(inner: String) =
        "<?xml version=\"1.0\"?><w:document xmlns:w=\"http://schemas.openxmlformats.org/wordprocessingml/2006/main\"><w:body>$inner</w:body></w:document>"

    @Test
    fun manyParagraphs() {
        val inner = (1..20_000).joinToString("") { "<w:p><w:r><w:t>第 $it 段</w:t></w:r></w:p>" }
        budget("两万段落", body(inner))
    }

    @Test
    fun unclosedParagraphs() {
        budget("未闭合段落", body("<w:p><w:r><w:t>x</w:t></w:r>".repeat(20_000)))
    }

    @Test
    fun manyHyperlinks() {
        // 注意：重复度极高的 XML 会先被 ImportPreflight 的压缩比闸拦下（这是对的），
        // 所以这里给每段不同的文字，确保真的走到解析路径。
        val inner = (1..10_000).joinToString("") {
            "<w:p><w:hyperlink r:id=\"rId$it\"><w:r><w:t>链接 $it</w:t></w:r></w:hyperlink></w:p>"
        }
        budget("一万超链接", body(inner))
    }

    @Test
    fun hugeNestedRuns() {
        val inner = "<w:p>" + "<w:r><w:rPr><w:b/></w:rPr><w:t>字</w:t></w:r>".repeat(50_000) + "</w:p>"
        budget("五万个 run", body(inner))
    }
}
