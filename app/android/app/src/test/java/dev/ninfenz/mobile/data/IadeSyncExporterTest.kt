package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertTrue
import org.junit.Test

class IadeSyncExporterTest {
    private class FakeBridge : CoreBridge {
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        override suspend fun call(op: String, payload: JsonObject): CoreResponse =
            CoreResponse.ok(buildJsonObject { put("schema", "nf-import/1"); put("text", "# T\n\n正文 120。") })
    }

    @Test
    fun exportsDocumentsAndAnnotations() = runBlocking {
        val filesDir = File.createTempFile("nf-sync-export-", "").apply { delete(); mkdirs() }
        val store = IadeSourceStore(filesDir, FakeBridge())
        val (doc, error) = store.import(File(filesDir, "a.md").apply { writeText("# T\n\n正文 120。", Charsets.UTF_8) })
        assertTrue(error ?: "import failed", doc != null)
        assertTrue(store.addAnnotation(doc!!.id, store.blocks(doc).first().first, "check"))
        val out = IadeSyncExporter(filesDir, store).export()
        assertTrue(out != null)
        val text = out!!.readText(Charsets.UTF_8)
        assertTrue(text.contains("nf-iade-sync/1"))
        assertTrue(text.contains("check"))
        val target = File(filesDir, "target").apply { mkdirs() }
        val targetStore = IadeSourceStore(target, FakeBridge())
        val (count, syncError) = IadeSyncImporter(targetStore).import(out)
        assertTrue(syncError ?: "import failed", count == 1)
        assertTrue(targetStore.annotations(doc.id).isNotEmpty())
        val bad = File(filesDir, "bad.json").apply {
            writeText("""{"schema":"nf-iade-sync/1","exported_at":"t","documents":[{"id":"../../escape","name":"x","text":"x","annotations":[]}]}""", Charsets.UTF_8)
        }
        val (_, badError) = IadeSyncImporter(targetStore).import(bad)
        assertTrue(badError != null)
    }
}
