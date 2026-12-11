package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import dev.ninfenz.studio.core.J
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

class ProductionServiceTest {
    private class FakeBridge : CoreBridge {
        val calls = mutableListOf<String>()
        val payloads = mutableListOf<JsonObject>()
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        override fun loadDiagnostic(): String? = null

        override suspend fun call(op: String, payload: JsonObject): CoreResponse {
            calls += op
            payloads += payload
            return when (op) {
                "draft-create" -> CoreResponse.ok(buildJsonObject {
                    put("schema", "nf-draft/1")
                    put("title", "demo")
                })
                "quick-assemble" -> CoreResponse.ok(buildJsonObject {
                    put("markdown", "# demo\n\n正文")
                    put("spec", buildJsonObject { put("schema", "nf-md-spec/1") })
                    put("plan", buildJsonObject { put("schema", "nf-assembly-plan/2") })
                })
                "import" -> CoreResponse.ok(buildJsonObject {
                    put("schema", "nf-import/1")
                    put("text", "导入正文")
                })
                "export" -> CoreResponse.ok(buildJsonObject { put("schema", "nf-export-manifest/1") })
                else -> CoreResponse.failure("NF-E-003", "unexpected op", "fix", 2)
            }
        }
    }

    @Test
    fun buildCallsDraftThenQuickAssemble() = runBlocking {
        val bridge = FakeBridge()
        val service = ProductionService(bridge)
        val response = service.build("demo", "正文")
        assertTrue(response.ok)
        assertEquals(listOf("draft-create", "quick-assemble"), bridge.calls)
        assertEquals("# demo\n\n正文", service.markdownOf(response))
        assertEquals("nf-md-spec/1", service.specOf(response)?.get("schema")?.toString()?.trim('"'))
    }

    @Test
    fun exportCarriesFormatOutDirAndMarkdown() = runBlocking {
        val bridge = FakeBridge()
        val service = ProductionService(bridge)
        val response = service.export("demo", "# demo", File("out"), "docx")
        assertTrue(response.ok)
        assertEquals(listOf("export"), bridge.calls)
        val payload = bridge.payloads.single()
        assertEquals("docx", payload["format"].toString().trim('"'))
        assertEquals(File("out").absolutePath, J.optString(payload, "out_dir"))
        assertEquals("# demo", payload["markdown"].toString().trim('"'))
    }

    @Test
    fun exportsHtmlAndEpubLocallyWithoutCore() = runBlocking {
        val bridge = FakeBridge()
        val service = ProductionService(bridge)
        val dir = File.createTempFile("nf-export-", "").apply { delete(); mkdirs() }
        val html = service.export("demo", "# 标题\n\n正文", dir, "html")
        val epub = service.export("demo", "# 标题\n\n正文", dir, "epub")
        assertTrue(html.ok)
        assertTrue(epub.ok)
        assertTrue(File(dir, "demo.html").isFile)
        assertTrue(File(dir, "demo.epub").isFile)
        assertEquals(emptyList<String>(), bridge.calls)
    }

    @Test
    fun emptyTextFailsBeforeCore() = runBlocking {
        val bridge = FakeBridge()
        val service = ProductionService(bridge)
        val response = service.build("demo", "  ")
        assertTrue(!response.ok)
        assertEquals(emptyList<String>(), bridge.calls)
    }
}
