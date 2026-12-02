package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

private class QuickFakeBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    override suspend fun call(op: String, payload: JsonObject): CoreResponse = when (op) {
        "draft-create" -> CoreResponse.ok(buildJsonObject {
            put("schema", "nf-draft/1")
            put("id", "d_01")
            put("title", "t")
            put("lang", "zh")
            put("blocks", buildJsonArray {
                add(buildJsonObject { put("id", "b_01"); put("type", "paragraph"); put("text", "x") })
            })
            put("digest", "0".repeat(64))
        })
        "quick-assemble" -> CoreResponse.ok(buildJsonObject { put("markdown", "# x") })
        else -> CoreResponse.failure("NF-E-003", "unknown", "fix")
    }
}

class QuickSessionTest {
    @Test
    fun runReachesDone() = runBlocking {
        val dir = Files.createTempDirectory("nf-quick").toFile()
        val session = QuickSession(DraftStore(dir, QuickFakeBridge()))
        val state = session.run("t", "x")
        assertTrue(state is QuickState.Done)
        assertEquals("# x", (state as QuickState.Done).markdown)
    }
}
