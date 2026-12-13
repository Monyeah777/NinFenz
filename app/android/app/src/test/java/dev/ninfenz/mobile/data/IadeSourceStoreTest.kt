package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class IadeSourceStoreTest {
    private class FakeBridge : CoreBridge {
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        override suspend fun call(op: String, payload: JsonObject): CoreResponse =
            CoreResponse.ok(buildJsonObject { put("schema", "nf-import/1"); put("text", "# T\n\n2024 年 120。\n\n第二段。") })
    }

    @Test
    fun importsDocumentAndSavesAnnotation() = runBlocking {
        val filesDir = File.createTempFile("nf-android-iade-", "").apply { delete(); mkdirs() }
        val file = File(filesDir, "s.md").apply { writeText("# T\n\n2024 年 120。", Charsets.UTF_8) }
        val store = IadeSourceStore(filesDir, FakeBridge())
        val (doc, error) = store.import(file)
        assertTrue(error ?: "import failed", doc != null)
        assertEquals(1, store.documents().size)
        assertTrue(store.blocks(doc!!).size >= 2)
        val pdf = File(filesDir, "a.pdf").apply { writeText("%PDF-1.4", Charsets.UTF_8) }
        val pdfStore = IadeSourceStore(filesDir, FakeBridge(), pdfExtractor = { "PDF 正文 2026" })
        val (pdfDoc, pdfError) = pdfStore.import(pdf)
        assertTrue(pdfError ?: "pdf failed", pdfDoc != null)
        assertTrue(pdfDoc!!.text.contains("PDF 正文"))
        assertTrue(store.addAnnotation(doc.id, store.blocks(doc).first().first, "check"))
        assertEquals(1, store.annotations(doc.id).size)
        val review = store.reviewJson(doc.id)!!
        assertTrue(review.contains("nf-iade-ccos-result/1"))
        assertTrue(review.contains("check"))

        val before = doc.text
        val applied = store.replaceText(doc.id, before + "\n\nADE 新段")
        assertTrue(applied != null)
        assertEquals(doc.id, applied!!.id)
        assertTrue(store.loadDocument(doc.id)!!.text.contains("ADE 新段"))
        store.replaceText(doc.id, before)
        assertEquals(before, store.loadDocument(doc.id)!!.text)

        assertTrue(store.addGraphEdge("b_1", "b_2"))
        assertTrue(!store.addGraphEdge("b_1", "b_2"))
        assertEquals(1, store.graphEdges().size)
        assertTrue(store.removeLastGraphEdge())
        assertEquals(0, store.graphEdges().size)
    }
}
