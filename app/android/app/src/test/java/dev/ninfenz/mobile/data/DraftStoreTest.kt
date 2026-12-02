package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

private class FakeBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    override suspend fun call(op: String, payload: JsonObject): CoreResponse = when (op) {
        "draft-create" -> CoreResponse.ok(draft())
        "draft-block-op" -> CoreResponse.ok(draft())
        "quick-assemble" -> CoreResponse.ok(buildJsonObject { put("markdown", "# x") })
        else -> CoreResponse.failure("NF-E-003", "unknown", "fix")
    }

    private fun draft() = buildJsonObject {
        put("schema", "nf-draft/1")
        put("id", "d_01")
        put("project_id", "p_01")
        put("title", "t")
        put("lang", "zh")
        put("blocks", buildJsonArray {
            add(buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "x") })
        })
        put("digest", "0".repeat(64))
    }
}

class DraftStoreTest {
    @Test
    fun createSavesDraftAndIndex() = runBlocking {
        val dir = Files.createTempDirectory("nf-draft-store").toFile()
        val store = DraftStore(dir, FakeBridge())
        val d = store.create("t", "x")
        assertEquals("d_01", d["id"]?.jsonPrimitive?.content)
        assertTrue(store.draftFile("d_01").isFile)
        assertEquals("d_01", DraftIndex(dir).load()["p_01"]?.draftId)
    }

    @Test
    fun assembleReturnsMarkdown() = runBlocking {
        val dir = Files.createTempDirectory("nf-draft-store-2").toFile()
        val store = DraftStore(dir, FakeBridge())
        val d = store.create("t", "x")
        assertEquals("# x", store.assemble(d)["markdown"]?.jsonPrimitive?.content)
    }
}
