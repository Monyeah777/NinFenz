package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import java.io.File
import java.io.FileOutputStream
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.apache.pdfbox.pdmodel.PDDocument
import org.apache.pdfbox.pdmodel.PDPage
import org.apache.pdfbox.pdmodel.PDPageContentStream
import org.apache.pdfbox.pdmodel.font.PDType1Font
import org.apache.poi.xwpf.usermodel.XWPFDocument
import org.junit.Assert.assertTrue
import org.junit.Test

class IadeLocalFormatsTest {
    private class FakeBridge : CoreBridge {
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        override fun loadDiagnostic(): String? = null
        override suspend fun call(op: String, payload: JsonObject): CoreResponse =
            CoreResponse.failure("NF-E-003", "local format should not call core", "fix", 2)
    }

    @Test
    fun importsPdfHtmlCsvAndDocx() = runBlocking {
        val home = File.createTempFile("nf-formats-", "").apply { delete(); mkdirs() }
        val service = IadeService(home, FakeBridge())
        val pdf = File(home, "a.pdf")
        PDDocument().use { doc ->
            val page = PDPage(); doc.addPage(page)
            PDPageContentStream(doc, page).use { cs ->
                cs.beginText(); cs.setFont(PDType1Font.HELVETICA, 12f); cs.newLineAtOffset(72f, 700f)
                cs.showText("NF PDF 2026"); cs.endText()
            }
            doc.save(pdf)
        }
        val res = service.import(pdf)
        assertTrue(res.error?.message ?: "pdf failed", res.ok)
        val html = File(home, "a.html").apply { writeText("<h1>标题</h1><p>正文 2026</p>", Charsets.UTF_8) }
        assertTrue(service.import(html).ok)
        val csv = File(home, "a.csv").apply { writeText("name,value\nNF,120\n", Charsets.UTF_8) }
        assertTrue(service.import(csv).ok)
        val docx = File(home, "a.docx")
        XWPFDocument().use { doc ->
            doc.createParagraph().createRun().setText("DOCX 段落 2026")
            FileOutputStream(docx).use { doc.write(it) }
        }
        val docxRes = service.import(docx)
        assertTrue(docxRes.error?.message ?: "docx failed", docxRes.ok)
    }
}
