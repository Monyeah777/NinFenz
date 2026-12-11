package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import java.io.File
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertTrue
import org.junit.Test

class IadeCheckServiceTest {
    private class FakeBridge : CoreBridge {
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        override fun loadDiagnostic(): String? = null
        override suspend fun call(op: String, payload: JsonObject): CoreResponse =
            CoreResponse.ok(buildJsonObject { put("schema", "nf-import/1"); put("text", "# T\n\n2024 年 120。\n\n普通段。") })
    }

    @Test
    fun blocksUntilLicenseAndEvidenceAreReady() = runBlocking {
        val home = File.createTempFile("nf-check-", "").apply { delete(); mkdirs() }
        val src = File(home, "s.md").apply { writeText("# T\n\n2024 年 120。", Charsets.UTF_8) }
        val iade = IadeService(home, FakeBridge())
        assertTrue(iade.import(src).ok)
        val doc = iade.document(iade.sources().single().id)!!
        val blocks = iade.blocks(doc)
        val checks = IadeCheckService(iade)
        assertTrue(checks.check(doc, blocks).resultObject()?.get("ready")?.toString() == "false")
        iade.addAnnotation(doc.id, blocks.first { it.text.contains("120") }.id, "来源待补")
        iade.setLicense(doc.id, "cleared", "A")
        val ready = checks.check(doc, blocks)
        assertTrue(ready.error?.message ?: "check failed", ready.ok)
        assertTrue(ready.resultObject()?.get("ready")?.toString() == "true")
    }
}
