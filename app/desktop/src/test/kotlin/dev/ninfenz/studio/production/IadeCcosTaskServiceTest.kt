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

class IadeCcosTaskServiceTest {
    private class FakeBridge : CoreBridge {
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        override fun loadDiagnostic(): String? = null
        override suspend fun call(op: String, payload: JsonObject): CoreResponse =
            CoreResponse.ok(buildJsonObject { put("schema", "nf-import/1"); put("text", "# T\n\n2024 年 120。") })
    }

    @Test
    fun writesTaskWithoutKeysOrAutoPublish() = runBlocking {
        val home = File.createTempFile("nf-ccos-", "").apply { delete(); mkdirs() }
        val src = File(home, "s.md").apply { writeText("# T\n\n2024 年 120。", Charsets.UTF_8) }
        val iade = IadeService(home, FakeBridge())
        assertTrue(iade.import(src).ok)
        val doc = iade.document(iade.sources().single().id)!!
        val blocks = iade.blocks(doc)
        val out = File(home, "ccos")
        val response = IadeCcosTaskService(iade, home).write(doc, blocks, out)
        assertTrue(response.error?.message ?: "task failed", response.ok)
        val text = File(out, "iade-ccos-task.json").readText(Charsets.UTF_8)
        assertTrue(text.contains("\"keys\": \"ccos-only\""))
        assertTrue(text.contains("\"auto_publish\": false"))
        assertTrue(text.contains("task_digest"))
        assertTrue(!text.contains("api_key") && !text.contains("secret"))
    }
}
