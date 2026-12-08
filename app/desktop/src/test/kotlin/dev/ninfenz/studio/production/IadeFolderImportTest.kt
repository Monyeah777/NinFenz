package dev.ninfenz.studio.production

import dev.ninfenz.studio.core.CoreBridge
import dev.ninfenz.studio.core.CoreResponse
import java.io.File
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Test

class IadeFolderImportTest {
    private class FakeBridge : CoreBridge {
        override val backendName: String = "fake"
        override fun abiVersion(): String? = "nf-app-core/1"
        override fun loadDiagnostic(): String? = null
        override suspend fun call(op: String, payload: JsonObject): CoreResponse =
            CoreResponse.ok(buildJsonObject { put("schema", "nf-import/1"); put("text", "# 同文\n\n相同内容。") })
    }

    @Test
    fun importsFolderAndDeduplicates() = runBlocking {
        val home = File.createTempFile("nf-folder-", "").apply { delete(); mkdirs() }
        val dir = File(home, "sources").apply { mkdirs() }
        File(dir, "a.md").writeText("# A\n\n内容", Charsets.UTF_8)
        File(dir, "b.md").writeText("# B\n\n内容", Charsets.UTF_8)
        val service = IadeService(home, FakeBridge())
        val (count, errors) = service.importFolder(dir)
        assertEquals(2, count) // 按文件摘要去重，两个文件不同
        assertEquals(2, service.sources().size)
        assertEquals(0, errors.size)
    }
}
