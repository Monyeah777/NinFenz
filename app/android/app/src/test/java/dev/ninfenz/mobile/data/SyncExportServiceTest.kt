package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import java.util.zip.ZipFile
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertTrue
import org.junit.Test

class SyncExportServiceTest {
    private class FakeBridge : CoreBridge {
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        override suspend fun call(op: String, payload: JsonObject): CoreResponse = when (op) {
            "canonical" -> CoreResponse.ok(buildJsonObject {
                val digest = Integer.toHexString(payload.toString().hashCode()).padStart(64, '0')
                put("digest", digest)
                put("canonical", payload.toString())
            })
            "sync-export" -> CoreResponse.ok(buildJsonObject {
                put("schema", "nf-sync-bundle/1")
                put("bundle_id", "sb_demo")
                put("project_id", "p_demo")
                put("base_digest", "")
                put("created_at", "2026-12-07T00:00:00Z")
                put("device_id", "dev_android")
                put("objects", payload["objects"] ?: JsonArray(emptyList()))
                put("tombstones", JsonArray(emptyList()))
            })
            else -> CoreResponse.failure("NF-E-003", "unexpected", "fix", 2)
        }
    }

    @Test
    fun exportsZipWithObjectsManifest() = runBlocking {
        val root = File.createTempFile("nf-sync-android-", "").apply { delete(); mkdirs() }
        val projects = File(root, "projects").apply { mkdirs() }
        val project = File(projects, "p_demo.nfproject.json")
        project.writeText("""{"schema":"nf-project/1","id":"p_demo","title":"Demo"}""", Charsets.UTF_8)
        val drafts = File(root, "drafts/d1").apply { mkdirs() }
        File(drafts, "draft.json").writeText("""{"schema":"nf-draft/1","id":"d1","blocks":[]}""", Charsets.UTF_8)
        File(root, "assets").mkdirs()
        File(root, "assets/note.txt").writeText("hello", Charsets.UTF_8)
        val out = File(root, "out")
        val (result, error) = SyncExportService(root, FakeBridge()).export(project, out)
        assertTrue(error ?: "export failed", result != null)
        val zip = result!!.file
        assertTrue(zip.isFile)
        assertTrue("导出后应写同步基线", File(root, "sync-base.json").isFile)
        ZipFile(zip).use { zf ->
            val names = zf.entries().asSequence().map { it.name }.toSet()
            assertTrue("sync.json" in names)
            assertTrue("manifest.json" in names)
            assertTrue(names.any { it.startsWith("objects/") })
        }
    }
}
