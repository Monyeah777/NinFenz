package dev.ninfenz.mobile.data

import dev.ninfenz.mobile.core.CoreBridge
import dev.ninfenz.mobile.core.CoreResponse
import java.nio.file.Files
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

private class SlotInputFakeBridge : CoreBridge {
    override val backendName = "fake"
    override fun abiVersion() = "nf-app-core/1"
    var captured: JsonObject? = null

    override suspend fun call(op: String, payload: JsonObject): CoreResponse {
        if (op != "quick-assemble") return CoreResponse.failure("NF-E-003", "unexpected $op", "fix")
        captured = payload
        return CoreResponse.ok(buildJsonObject { put("markdown", "# x") })
    }
}

class AssemblySlotInputTest {
    @Test
    fun assemblePreviewForwardsSlotValues() = runBlocking {
        val dir = Files.createTempDirectory("nf-slot-input").toFile()
        val bridge = SlotInputFakeBridge()
        val store = DraftStore(dir, bridge)
        store.save(buildJsonObject {
            put("schema", "nf-draft/1"); put("id", "d_slot"); put("title", "t"); put("lang", "zh")
            put("blocks", JsonArray(listOf(buildJsonObject {
                put("id", "b_01"); put("type", "paragraph"); put("text", "甲")
            })))
            put("digest", "0".repeat(64))
        })
        val session = DraftEditorSession(
            store, EditorRecoveryStore(dir), CoroutineScope(Dispatchers.Unconfined),
            debounceMs = 0, journalDispatcher = Dispatchers.Unconfined
        )
        assertTrue(session.open("d_slot"))
        val (markdown, error) = session.assemblePreview(mapOf("SLT-01" to "填槽值"))
        assertNull(error)
        assertEquals("# x", markdown)
        val inputs = bridge.captured!!["inputs"]!!.jsonObject
        assertEquals("填槽值", inputs["SLT-01"]!!.jsonPrimitive.content)
        // 空 map 不应传 inputs 字段
        session.assemblePreview(emptyMap())
        assertTrue(bridge.captured!!["inputs"] == null)
    }
}
