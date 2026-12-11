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
    internal class FakeBridge : CoreBridge {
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
        assertTrue("导入后应写同步基线", File(filesDir, "sync-base.json").isFile)
    }
    private class ConflictBridge : CoreBridge {
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        override suspend fun call(op: String, payload: JsonObject): CoreResponse = when (op) {
            "sync-merge" -> CoreResponse.ok(buildJsonObject {
                put("schema", "nf-sync-merge/1")
                put("project_id", "demo-project")
                put("ok", false)
                put("objects", payload["remote"] ?: JsonArray(emptyList()))
                put("conflicts", JsonArray(listOf(buildJsonObject {
                    put("object_kind", "project")
                    put("object_id", "demo-project")
                    put("blocks", JsonArray(listOf(buildJsonObject {
                        put("block_id", "b1")
                        put("base", "base")
                        put("local", "local")
                        put("remote", "remote")
                    })))
                })))
            })
            "sync-apply" -> CoreResponse.ok(buildJsonObject {
                put("schema", "nf-sync-apply/1")
                put("ok", true)
                put("objects", payload["remote"] ?: JsonArray(emptyList()))
                put("conflicts", JsonArray(emptyList()))
            })
            else -> CoreResponse.failure("NF-E-003", "unexpected", "fix", 2)
        }
    }

    @Test
    fun conflictRequiresExplicitResolution() = runBlocking {
        val fixture = File("../fixtures/sync/android-export-2026-12-07.zip")
        assumeTrue("fixture 不在场，跳过", fixture.isFile)
        val filesDir = File.createTempFile("nf-sync-conflict-", "").apply { delete(); mkdirs() }
        val service = SyncImportService(filesDir, ConflictBridge())
        val (noChoice, _) = service.import(fixture)
        assertTrue(noChoice!!.conflicts == 1)
        assertTrue(noChoice!!.conflictItems.single().blocks.single().base == "base")
        assertTrue(noChoice!!.conflictItems.single().blocks.single().local == "local")
        assertTrue(noChoice!!.conflictItems.single().blocks.single().remote == "remote")
        assertTrue(!File(filesDir, "projects/demo-project.nfproject.json").exists())
        val (remote, error) = service.import(fixture, choices = mapOf("project:demo-project" to "remote"))
        assertTrue(error ?: "per-object resolution failed", remote != null)
        assertTrue(remote!!.imported > 0)
        assertTrue(File(filesDir, "projects/demo-project.nfproject.json").isFile)
    }

}

class SyncImportEditTest {
    @Test
    fun editsLocalDraftBlockText() {
        val filesDir = File.createTempFile("nf-sync-edit-", "").apply { delete(); mkdirs() }
        val draft = File(filesDir, "drafts/d1/draft.json")
        draft.parentFile?.mkdirs()
        draft.writeText(
            """{"schema":"nf-draft/1","id":"d1","blocks":[{"id":"b1","type":"paragraph","text":"L"}]}""",
            Charsets.UTF_8
        )
        val service = SyncImportService(filesDir, SyncImportServiceTest.FakeBridge())
        val (ok, error) = service.editLocalDraftBlock("d1", "b1", "MERGED")
        assertTrue(error ?: "edit failed", ok)
        assertTrue(draft.readText(Charsets.UTF_8).contains("MERGED"))
    }
}
