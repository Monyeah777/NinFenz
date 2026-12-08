package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import java.io.File
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class IadeServiceTest {
    private class FakeBridge : CoreBridge {
        var lastPayload: JsonObject? = null
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        override fun loadDiagnostic(): String? = null
        override suspend fun call(op: String, payload: JsonObject): CoreResponse = when (op) {
            "export" -> CoreResponse.ok(buildJsonObject { lastPayload = payload; put("schema", "nf-export-manifest/1") })
            "import" -> CoreResponse.ok(buildJsonObject {
                put("schema", "nf-import/1")
                put("text", "# 第三章\n\n2024 年市场规模为 120 亿元。\n\n这是第二段。")
                put("text_digest", "a".repeat(64))
            })
            else -> CoreResponse.failure("NF-E-003", "unexpected $op", "fix", 2)
        }
    }

    @Test
    fun importsCreatesBlocksAndAnnotations() = runBlocking {
        val home = File.createTempFile("nf-iade-", "").apply { delete(); mkdirs() }
        val file = File(home, "sample.md").apply { writeText("# 第三章\n\n2024 年市场规模为 120 亿元。", Charsets.UTF_8) }
        val service = IadeService(home, FakeBridge())
        val response = service.import(file)
        assertTrue(response.error?.message ?: "import failed", response.ok)
        assertEquals(1, service.sources().size)
        val doc = service.document(service.sources().single().id)!!
        val blocks = service.blocks(doc)
        assertTrue(blocks.size >= 2)
        assertTrue(service.outline(doc).isNotEmpty())
        assertTrue(service.outline(doc).first().level >= 1)
        assertTrue(service.updateBlock(blocks.first().id, "改过的块 999"))
        assertTrue(service.search("999").isNotEmpty())
        assertTrue(service.updateBlock(blocks.first().id, "改过的块 1000"))
        assertTrue(service.blockHistory(blocks.first().id).size >= 2)
        assertTrue(service.rebuildDocument(doc).ok)
        assertTrue(service.document(doc.id)!!.text.contains("1000"))
        val numeric = blocks.first { it.text.contains("120") }
        assertTrue(service.evidenceCandidates(numeric).isNotEmpty())
        assertTrue(service.addAnnotation(doc.id, blocks.first().id, "需补来源"))
        assertEquals(1, service.annotations(doc.id).size)
        assertTrue(service.deleteAnnotation(service.annotations(doc.id).single().id))
        assertEquals(0, service.annotations(doc.id).size)
        assertTrue(service.addAnnotation(doc.id, blocks.first().id, "需补来源"))
        assertTrue("搜索应命中数字", service.search("120").isNotEmpty())
        val again = service.import(file)
        assertTrue(again.ok)
        assertTrue("重复导入应去重", again.resultObject()?.get("deduplicated")?.toString() == "true")
        service.setLicense(doc.id, "cleared", "A", "CC-BY-4.0")
        assertEquals("cleared", service.sources().single().licenseStatus)
        assertEquals("CC-BY-4.0", service.sources().single().license)
        val export = service.exportBlock(doc, blocks.first(), home)
        assertTrue(export.ok)
        assertTrue(service.exportBlocks(doc, blocks.take(2), home).ok)
        val csv = service.exportAnnotations(doc, home)
        assertTrue(csv.ok)
        assertTrue(File(home, "iade-annotations-" + doc.id.take(8) + ".csv").readText(Charsets.UTF_8).contains("需补来源"))
        val textDigest = service.source(doc.id)!!.textDigest
        assertTrue(service.deleteDocument(doc))
        assertTrue(!File(home, "iade/objects/" + textDigest).isFile)
        assertTrue(service.sources().isEmpty())
        assertTrue(service.document(doc.id) == null)
        assertTrue(service.blocks(doc).isEmpty())
    }
}
