package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.io.File
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test

class SyncImportServiceTest {
    private class FakeBridge : CoreBridge {
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        override suspend fun call(op: String, payload: JsonObject): CoreResponse = when (op) {
            "sync-merge" -> CoreResponse.ok(buildJsonObject {
                put("schema", "nf-sync-merge/1")
                put("project_id", "demo-project")
                put("ok", true)
                put("objects", payload["remote"] ?: JsonArray(emptyList()))
                put("conflicts", JsonArray(emptyList()))
            })
            else -> CoreResponse.failure("NF-E-003", "unexpected", "fix", 2)
        }
    }

    @Test
    fun importsAndroidExportFixture() = runBlocking {
        val fixture = File("../fixtures/sync/android-export-2026-12-07.zip")
        assumeTrue("fixture 不在场，跳过", fixture.isFile)
        val filesDir = File.createTempFile("nf-sync-import-", "").apply { delete(); mkdirs() }
        val (result, error) = SyncImportService(filesDir, FakeBridge()).import(fixture)
        assertTrue(error ?: "import failed", result != null)
        assertTrue(result!!.imported > 0)
        assertTrue(File(filesDir, "projects/demo-project.nfproject.json").isFile)
    }
}
