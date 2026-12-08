package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import java.io.File
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class IadeSyncImporterTest {
    private class FakeBridge : CoreBridge {
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        override fun loadDiagnostic(): String? = null
        override suspend fun call(op: String, payload: JsonObject): CoreResponse =
            CoreResponse.failure("NF-E-003", "bundle should not call core", "fix", 2)
    }

    @Test
    fun importsAndroidBundleAndDeduplicatesAnnotations() = runBlocking {
        val home = File.createTempFile("nf-sync-", "").apply { delete(); mkdirs() }
        val id = "a".repeat(64)
        val body = """{"schema":"nf-iade-sync/1","exported_at":"t","documents":[{"id":"$id","name":"a.md","text":"# T\n\n正文 120。","annotations":[{"block_id":"b_aaaaaaaa-1","kind":"evidence","text":"check"}]}]}"""
        val file = File(home, "sync.json").apply { writeText(body, Charsets.UTF_8) }
        val service = IadeService(home, FakeBridge())
        val importer = IadeSyncImporter(service)
        assertTrue(importer.import(file).ok)
        assertEquals(1, service.sources().size)
        assertEquals(1, service.annotations(id).size)
        assertTrue(importer.import(file).ok)
        assertEquals(1, service.annotations(id).size)
        val roundtrip = File(home, "roundtrip.json")
        assertTrue(IadeBundleExporter(service).export(roundtrip).ok)
        assertTrue(roundtrip.readText(Charsets.UTF_8).contains("nf-iade-sync/1"))
        val bad = File(home, "bad.json").apply {
            writeText("""{"schema":"nf-iade-sync/1","exported_at":"t","documents":[{"id":"../../escape","name":"x","text":"x","annotations":[]}]}""", Charsets.UTF_8)
        }
        assertTrue(!importer.import(bad).ok)
    }
}
