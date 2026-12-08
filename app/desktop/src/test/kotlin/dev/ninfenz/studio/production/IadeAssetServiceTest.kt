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

class IadeAssetServiceTest {
    private class FakeBridge : CoreBridge {
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        override fun loadDiagnostic(): String? = null
        override suspend fun call(op: String, payload: JsonObject): CoreResponse = when (op) {
            "import" -> CoreResponse.ok(buildJsonObject {
                put("schema", "nf-import/1")
                put("text", "# 资产\n\n2024 年数据 120。\n\n第二段。")
            })
            else -> CoreResponse.failure("NF-E-003", "unexpected", "fix", 2)
        }
    }

    @Test
    fun writesUnsignedAssetManifest() = runBlocking {
        val home = File.createTempFile("nf-iade-asset-", "").apply { delete(); mkdirs() }
        val src = File(home, "s.md").apply { writeText("# 资产\n\n2024 年数据 120。", Charsets.UTF_8) }
        val iade = IadeService(home, FakeBridge())
        assertTrue(iade.import(src).ok)
        val doc = iade.document(iade.sources().single().id)!!
        val blocks = iade.blocks(doc)
        val response = IadeAssetService(home, iade).create(doc, blocks.take(2), home)
        assertTrue(response.error?.message ?: "asset failed", response.ok)
        val id = response.resultObject()?.get("id")?.toString()?.trim('"') ?: ""
        assertTrue(File(home, "iade/assets/$id/manifest.json").isFile)
        assertTrue(File(home, "iade/assets/$id/content.md").isFile)
        val manifest = File(home, "iade/assets/$id/manifest.json")
        assertTrue(IadeAssetService(home, iade).verify(manifest).ok)
        File(home, "iade/assets/$id/content.md").writeText("tampered", Charsets.UTF_8)
        assertTrue(!IadeAssetService(home, iade).verify(manifest).ok)
    }
}
